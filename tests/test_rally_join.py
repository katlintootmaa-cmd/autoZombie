import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from autozombie import rally_join as rj
from autozombie.agent import Agent
from autozombie.hunter import HuntVision
from autozombie.pacing import PacingDeadline
from autozombie.rally_runner import RallyRunner

FIXTURES = Path(__file__).parent / "fixtures" / "rally"
CONFIG = {"allowed_targets": ["golden_zombie", "zombie_boss"], "join_only_squads_at_base_or_max_march_seconds": 10}


def fixture(name):
    return Image.open(FIXTURES / f"{name}.png").convert("RGB")


class RallyListTests(unittest.TestCase):
    def test_zombie_boss_with_free_slot(self):
        result = rj.read_rally_list(fixture("list_zombie_boss_free"))
        self.assertTrue(result.is_rally_screen)
        self.assertEqual(len(result.cards), 1)
        self.assertIsNotNone(result.cards[0].free_slot)
        self.assertTrue(320 <= result.cards[0].free_slot[0] <= 420)  # always the fourth slot
        self.assertEqual(rj.pick_card(result, CONFIG), result.cards[0])

    def test_other_boss_is_not_a_target(self):
        result = rj.read_rally_list(fixture("list_doom_elite"))
        self.assertTrue(result.is_rally_screen)
        self.assertEqual(result.cards, ())
        self.assertIsNone(rj.pick_card(result, CONFIG))

    def test_zombie_boss_in_third_row_at_bottom_of_rally_list(self):
        image = fixture("list_doom_elite")
        doom_row = image.crop((15, 174, 696, 503))
        boss_row = fixture("list_zombie_boss_free").crop((15, 174, 696, 462))
        image.paste(doom_row, (15, 503))
        image.paste(boss_row, (15, 832))

        result = rj.read_rally_list(image)

        self.assertEqual(len(result.row_positions), 3)
        self.assertEqual(rj.pick_card(result, CONFIG), rj.RallyCard("zombie_boss", 1092, (371, 1023)))

    def test_empty_list_and_refresh_button(self):
        self.assertIsNone(rj.read_rally_list(fixture("list_empty")).refresh)
        self.assertIsNotNone(rj.read_rally_list(fixture("list_empty_refresh")).refresh)

    def test_zombie_boss_not_allowed_by_config(self):
        result = rj.read_rally_list(fixture("list_zombie_boss_free"))
        self.assertIsNone(rj.pick_card(result, {**CONFIG, "allowed_targets": ["golden_zombie"]}))

    def test_other_screen_is_not_rally_list(self):
        self.assertFalse(rj.read_rally_list(fixture("squad_idle_1m28")).is_rally_screen)
        self.assertFalse(rj.read_rally_list(Image.new("RGB", (100, 100))).is_rally_screen)


class RallyRunnerTests(unittest.TestCase):
    def test_rally_that_disappears_during_join_delay_is_not_clicked(self):
        runner = RallyRunner.__new__(RallyRunner)
        runner.config, runner.step = CONFIG, 7
        runner.game, runner.log, runner.pacing = Mock(), Mock(), Mock()
        before, after = fixture("list_zombie_boss_free"), fixture("list_empty")

        def shot():
            if runner.pacing.before_rally_join.called:
                return after
            return before

        runner.shot = shot
        with tempfile.TemporaryDirectory() as folder:
            runner.log_dir = Path(folder)
            self.assertFalse(runner.try_join())
        runner.pacing.before_rally_join.assert_called_once_with()
        runner.game.click.assert_not_called()

    def test_skip_saves_the_examined_rally_list(self):
        runner = RallyRunner.__new__(RallyRunner)
        runner.config, runner.step = CONFIG, 7
        runner.game, runner.log = Mock(), Mock()
        image = fixture("list_doom_elite")
        runner.shot = Mock(return_value=image)

        with tempfile.TemporaryDirectory() as folder:
            runner.log_dir = Path(folder)
            self.assertFalse(runner.try_join())
            args, details = runner.log.call_args
            self.assertEqual(args, ("skip",))
            self.assertEqual(details["detected_cards"], [])
            with Image.open(runner.log_dir / details["screenshot"]) as saved:
                self.assertEqual(saved.tobytes(), image.tobytes())
        runner.game.click.assert_not_called()


class RallyMapRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.agent = Agent.__new__(Agent)
        self.agent.vision = HuntVision()
        self.agent.game, self.agent.log, self.agent.pacing = Mock(), Mock(), Mock()
        self.agent.next_rally_back, self.agent.rally_back_attempts = None, 0
        self.agent.last_rally_back_screen = None
        self.agent.step = 12
        self.unknown = Image.new("RGB", (720, 1280))
        self.world = self.unknown.copy()
        self.world.paste(Image.fromarray(self.agent.vision.map_search), (10, 950))
        now = patch("autozombie.agent.time.monotonic")
        self.clock = now.start()
        self.addCleanup(now.stop)

    def observe(self, at, image, **state):
        self.clock.return_value = at
        return self.agent.wait_for_rally_map(image, **state)

    def test_waits_through_transient_unknown_screen(self):
        self.assertTrue(self.observe(0, self.unknown))
        self.assertFalse(self.observe(2, self.world))
        self.agent.game.escape.assert_not_called()

    def test_resumes_on_first_recognized_map_after_back(self):
        self.assertTrue(self.observe(0, self.unknown))
        self.assertTrue(self.observe(3, self.unknown))
        self.assertFalse(self.observe(4, self.world))
        self.agent.game.escape.assert_called_once_with()
        self.assertEqual(self.agent.log.call_args.args, ("rally_map_recovered",))

    def test_rally_loop_resumes_joining_after_back(self):
        agent = self.agent
        agent.mode, agent.rallies, agent.hunting = "rallies", True, False
        agent.deadline, agent.cooldown_until = float("inf"), 0.0
        agent.max_attacks, agent.attacks, agent.max_joins, agent.joins = 0, 0, 1, 0
        agent.back_to_map = Mock()
        with Image.open(rj.ASSETS / "rally_alert.png") as alert:
            agent.alert = np.asarray(alert.convert("L"))
        self.world.paste(fixture("alert_new").crop((600, 740, 720, 880)), (600, 740))

        def shot(at, image):
            self.clock.return_value = at
            return image

        squad = fixture("squad_idle_1m28")
        frames = iter(((0, squad), (1, self.world)))
        agent.shot = lambda: shot(*next(frames))

        def join():
            agent.joins += 1
            agent.last_rally_slot = None
            return True

        agent.try_join = Mock(side_effect=join)
        with patch("autozombie.agent.time.sleep"):
            agent.run()
        agent.game.escape.assert_called_once_with()
        agent.game.click.assert_called_once()
        agent.try_join.assert_called_once_with()

    def test_persistent_squad_selection_can_be_dismissed_over_clear_terrain(self):
        squad = fixture("squad_idle_1m28")
        squad.paste((50, 138, 108), (340, 325, 390, 375))
        self.assertTrue(self.observe(0, squad, squad_selection_open=True))
        self.assertTrue(self.observe(2, squad, squad_selection_open=True))
        self.agent.game.click.assert_not_called()
        self.assertTrue(self.observe(3, squad, squad_selection_open=True))
        self.agent.game.escape.assert_called_once_with()
        self.agent.game.click.assert_called_once_with(365, 350)
        self.assertFalse(self.observe(4, self.world))

    def test_persistent_squad_selection_without_clear_terrain_uses_back(self):
        squad = fixture("squad_idle_1m28")
        for at in (0, 3):
            self.assertTrue(self.observe(at, squad, squad_selection_open=True))
        self.assertEqual(self.agent.game.escape.call_count, 2)
        self.agent.game.click.assert_not_called()

    def test_player_profile_closes_even_if_the_map_search_icon_is_visible(self):
        profile = self.world.copy()
        for name, point in (("player_profile_title", (28, 0)), ("player_profile_close", (663, 0))):
            with Image.open(rj.ASSETS / f"{name}.png") as template:
                profile.paste(template, point)
        self.assertTrue(self.observe(0, profile))
        self.agent.game.click.assert_called_once_with(685, 21)
        self.agent.game.escape.assert_not_called()
        self.assertFalse(self.observe(1, self.world))

    def test_tile_menu_closes_even_if_the_map_search_icon_is_visible(self):
        tile_menu = self.world.copy()
        tile_menu.paste(Image.fromarray(self.agent.vision.tile_menu), (280, 600))
        self.assertTrue(self.observe(0, tile_menu))
        self.agent.game.escape.assert_called_once_with()
        self.agent.game.click.assert_not_called()
        self.assertFalse(self.observe(1, self.world))

    def test_saves_blocked_screen_once_and_waits_for_manual_return(self):
        with tempfile.TemporaryDirectory() as folder:
            self.agent.log_dir = Path(folder)
            for at in (0, 3, 6, 9, 12, 15, 30):
                self.assertTrue(self.observe(at, self.unknown))
            self.assertTrue((Path(folder) / "0012_rally_map_blocked.png").is_file())
        self.assertEqual(self.agent.game.escape.call_count, 3)
        events = [entry.args[0] for entry in self.agent.log.call_args_list]
        self.assertEqual(events.count("rally_map_waiting"), 1)
        self.assertFalse(self.observe(31, self.world))

    def test_session_deadline_blocks_back(self):
        self.assertTrue(self.observe(0, self.unknown))
        self.agent.pacing.before_observation.side_effect = PacingDeadline("Session time limit reached.")
        with self.assertRaises(PacingDeadline):
            self.observe(3, self.unknown)
        self.agent.game.escape.assert_not_called()


class DispatchTests(unittest.TestCase):
    def decide(self, name):
        return rj.decide_dispatch(fixture(name), CONFIG)

    def test_dispatch_popup_detection(self):
        self.assertTrue(rj.dispatch_open(fixture("squad_idle_1m28")))
        self.assertFalse(rj.dispatch_open(fixture("list_zombie_boss_free")))

    def test_reads_march_clock(self):
        self.assertEqual(rj.read_march_digits(fixture("squad_idle_1m28")), list("000128"))
        self.assertEqual(rj.read_march_digits(fixture("squad_returning_10s")), list("000010"))

    def test_returning_squad_within_ten_seconds_joins(self):
        decision = self.decide("squad_returning_10s")
        self.assertEqual(decision.action, "march")
        self.assertIsNotNone(decision.point)

    def test_squad_at_base_joins_even_with_long_march(self):
        self.assertEqual(self.decide("squad_idle_1m28").action, "march")
        self.assertEqual(self.decide("squad_idle2_2m01").action, "march")

    def test_returning_squad_too_far_switches_to_squad_at_base(self):
        decision = self.decide("squad_returning_36s")
        self.assertEqual(decision.action, "select_squad")
        selected = [s for s in decision.squads if s["selected"]]
        self.assertEqual(selected[0]["state"], "returning")
        target = next(s for s in decision.squads if s["point"] == decision.point)
        self.assertEqual(target["state"], "idle")

    def test_no_squad_at_base_and_too_far_skips(self):
        stricter = {**CONFIG, "join_only_squads_at_base_or_max_march_seconds": 5}
        image = fixture("squad_returning_10s")
        decision = rj.decide_dispatch(image, stricter)
        self.assertNotEqual(decision.action, "march")

    def test_unreadable_screen_skips(self):
        self.assertEqual(rj.decide_dispatch(Image.new("RGB", (720, 1280), "gray"), CONFIG).action, "skip")
        self.assertEqual(rj.decide_dispatch(Image.new("RGB", (1280, 720)), CONFIG).action, "skip")


class MarchLimitTests(unittest.TestCase):
    def test_limit_logic(self):
        self.assertTrue(rj.march_within(list("000009"), 10))
        self.assertTrue(rj.march_within(list("000010"), 10))
        self.assertFalse(rj.march_within(list("000011"), 10))
        self.assertFalse(rj.march_within(list("000100"), 10))
        self.assertFalse(rj.march_within(list("010000"), 10))

    def test_three_minute_limit(self):
        self.assertTrue(rj.march_at_most(list("000128"), 180))
        self.assertTrue(rj.march_at_most(list("000259"), 180))
        self.assertTrue(rj.march_at_most(list("000300"), 180))
        self.assertFalse(rj.march_at_most(list("000301"), 180))
        self.assertFalse(rj.march_at_most(list("000640"), 180))
        self.assertFalse(rj.march_at_most(list("010000"), 180))
        self.assertTrue(rj.march_at_most(["0", "0", "0", "2", None, None], 180))   # 2:xx is always fine
        self.assertFalse(rj.march_at_most(["0", "0", "0", "3", None, "0"], 180))   # 3:?0 might be 3:50
        self.assertFalse(rj.march_at_most(["0", "0", None, "1", "0", "0"], 180))

    def test_unknown_digits_are_safe(self):
        self.assertTrue(rj.march_within(["0", "0", "0", "0", "0", None], 10))   # 0X is always ≤ 9
        self.assertFalse(rj.march_within(["0", "0", "0", "0", "1", None], 10))  # 1X might be 15
        self.assertFalse(rj.march_within(["0", "0", None, "0", "0", "5"], 10))
        self.assertFalse(rj.march_within(None, 10))


class ConfigTests(unittest.TestCase):
    def test_project_config_is_valid(self):
        self.assertEqual(rj.load_config()["join_only_squads_at_base_or_max_march_seconds"], 10)

    def test_invalid_config_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rally.json"
            for bad in ({"allowed_targets": ["zombie_boss"]},
                        {"allowed_targets": ["zombie_boss"], "join_only_squads_at_base_or_max_march_seconds": 600},
                        {"allowed_targets": ["player_base"], "join_only_squads_at_base_or_max_march_seconds": 10}):
                path.write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(ValueError):
                    rj.load_config(path)



class AlertTests(unittest.TestCase):
    def test_badge_means_new_rally(self):
        import numpy as np
        from autozombie.rally_runner import find_alert, has_new_badge
        template = np.asarray(Image.open(rj.ASSETS / "rally_alert.png").convert("L"))
        new, seen = fixture("alert_new"), fixture("alert_seen")
        self.assertTrue(has_new_badge(new, find_alert(new, template)))
        self.assertFalse(has_new_badge(seen, find_alert(seen, template)))
        self.assertIsNone(find_alert(fixture("list_empty"), template))

    def test_bright_glow_without_number_is_not_new(self):
        """The pulsing red glow around a seen alert must not open the rally list."""
        import numpy as np
        from autozombie.rally_runner import find_alert, has_new_badge
        template = np.asarray(Image.open(rj.ASSETS / "rally_alert.png").convert("L"))
        seen = fixture("alert_seen")
        point = find_alert(seen, template)
        pixels = np.asarray(seen).copy()
        x, y = point
        pixels[y - 29:y - 5, x + 7:x + 31] = (235, 40, 45)   # glow at full strength, no digit
        self.assertFalse(has_new_badge(Image.fromarray(pixels), point))

    def test_rally_runner_presses_help_on_map(self):
        from unittest.mock import Mock
        runner = RallyRunner.__new__(RallyRunner)
        runner.vision, runner.game, runner.log = Mock(), Mock(), Mock()
        runner.vision.is_map.return_value = True
        runner.vision.help_point.return_value = (600, 900)
        image = fixture("alert_seen")
        self.assertTrue(runner.help_allies(image))
        runner.game.click.assert_called_once_with(600, 900)
        self.assertFalse(runner.help_allies(image))      # not twice within a second
        runner.vision.is_map.return_value = False
        runner.next_help = 0.0
        self.assertFalse(runner.help_allies(image))      # never outside the map
        self.assertEqual(runner.game.click.call_count, 1)


if __name__ == "__main__":
    unittest.main()
