from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

import numpy as np
from PIL import Image

from autozombie.agent import Agent
from autozombie.dig import BOXES, DigWorkflow
from autozombie.rally_join import SIZE


class DigWorkflowTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        random = np.random.default_rng(42)
        for name in BOXES:
            data = random.integers(30, 230, size=(24, 24), dtype=np.uint8)
            Image.fromarray(data).save(self.directory / f"{name}.png")
        self.workflow = DigWorkflow(self.directory)
        self.agent = Mock()
        self.agent.vision.is_map.return_value = True

    def frame(self, *markers):
        image = Image.new("RGB", SIZE, (15, 70, 50))
        for name, (x, y) in markers:
            with Image.open(self.directory / f"{name}.png") as template:
                image.paste(template, (x - 12, y - 12))
        return image

    def test_sent_march_is_tracked_and_matching_reward_is_claimed(self):
        alert = self.frame(("alert", (330, 1080)))
        chat = self.frame(("alliance_chat", (230, 120)), ("chat_link", (270, 680)))
        site = self.frame(("site", (350, 620)))
        help_panel = self.frame(("help", (350, 740)))
        popup = Image.open(Path(__file__).parent / "fixtures" / "rally" / "squad_idle_1m28.png")
        self.addCleanup(popup.close)
        self.agent.config = {"join_only_squads_at_base_or_max_march_seconds": 10}
        self.agent.vision.outgoing_marches.return_value = {}
        self.agent.vision.confirms_new_march.return_value = True
        reward = self.frame(("reward", (350, 480)))
        frames = iter((chat, site, help_panel, popup, site, reward))

        def wait_for(predicate, seconds):
            image = next(frames)
            return image, predicate(image)

        self.agent.wait_for.side_effect = wait_for
        self.assertTrue(self.workflow.step(self.agent, alert))
        self.assertEqual(self.workflow.site, (350, 620))
        with patch("autozombie.dig.time.sleep"):
            self.assertTrue(self.workflow.step(self.agent, site))
        self.assertEqual(self.agent.game.click.call_count, 5)
        self.assertEqual(self.agent.game.click.call_args_list[:4],
                         [call(330, 1080), call(270, 680), call(350, 620), call(350, 740)])
        unrelated = self.frame(("claim", (530, 920)))
        with patch("autozombie.dig.time.sleep"):
            self.assertTrue(self.workflow.step(self.agent, unrelated))
        self.assertEqual(self.agent.game.click.call_count, 5)
        self.assertTrue(self.workflow.step(self.agent, self.frame(("claim", (360, 610)))))
        self.agent.game.click.assert_called_with(360, 610)
        self.assertIsNone(self.workflow.site)
        self.assertEqual(self.agent.log.call_args.args[0], "dig_claimed")

    def test_incomplete_calibration_leaves_rallies_available(self):
        (self.directory / "claim.png").unlink()
        workflow = DigWorkflow(self.directory)
        self.assertFalse(workflow.step(self.agent, self.frame(("alert", (330, 1080)))))
        self.agent.game.click.assert_not_called()

    def test_active_dig_precedes_rally_detection(self):
        agent = Agent.__new__(Agent)
        agent.mode, agent.rallies, agent.hunting = "rallies", True, False
        agent.deadline, agent.cooldown_until = float("inf"), 0.0
        agent.max_attacks, agent.attacks, agent.max_joins, agent.joins = 0, 0, 1, 0
        agent.log, agent.pacing, agent.shot = Mock(), Mock(), Mock()
        agent.dig = Mock(missing=())

        def dig_step(owner, image):
            owner.joins += 1
            return True

        agent.dig.step.side_effect = dig_step
        with patch("autozombie.agent.find_alert") as rally_alert:
            agent.run()
        agent.dig.step.assert_called_once_with(agent, agent.shot.return_value)
        rally_alert.assert_not_called()
