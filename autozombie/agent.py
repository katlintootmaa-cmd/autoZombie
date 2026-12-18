"""Session agent with selectable mode: Golden Zombie hunt, rally joining, or both.

Rally alerts (red badge) take priority in "both" mode; while no new rally exists,
the agent hunts Golden Zombies with the squad that just finished (returning) or
one at base. Recovers from unknown screens in rally modes. Stops on user
input or session limits, and handles stamina without making purchases.
"""

import json
import time
from pathlib import Path
from threading import Event
from typing import Callable

import numpy as np
from PIL import Image

from .device import DeviceError
from .dig import DigWorkflow
from .game_input import UserInterrupt
from .hunt_diagnostics import HuntDiagnostics
from .hunt_metrics import HuntMetrics
from .pacing import PacingDeadline, PacingInterrupted
from .player_style import PlayerStyle
from .search import HuntConfig, make_directional_plan, make_search_plan
from .target_memory import TargetMemory
from .zoom import ZoomError
from .hunter import (map_golden_targets, map_march_line_toward, STAMINA_WINDOW_CLOSE, TELEPORT_PANEL_CLOSE, HuntVision,
                     choose_attack_squad)
from .rally_join import CLOCK_BOX, dispatch_dismiss_point, dispatch_open, march_at_most, march_point, read_march_digits, read_rally_list
from .rally_runner import BACK_BUTTON, ROOT, RallyRunner, find_alert, has_new_badge

MODES = ("goldies", "rallies", "both")


class SafetyStop(RuntimeError):
    pass


PAN_STEP = (420, 640)        # one map search step at the user's zoom
ZOOM_IN_MAX_NOTCHES = 12     # Ctrl+wheel steps allowed to leave the overview map before stopping
DIRECTIONS = ((1, 0), (0, 1), (-1, 0), (0, -1))   # clockwise; used to turn after returning to base
HUNT_SLOTS = frozenset(range(1, 5))
PRIORITY_SQUAD_COUNT = 2
RETURN_GRACE_SECONDS = 45
MARCH_CONFIRM_SECONDS = 6.0
RETURN_NEIGHBOR_COUNT = 8  # the first ring of the search spiral
RALLY_BACK_DELAY = 3.0
RALLY_BACK_LIMIT = 3


def next_direction(current):
    """The next cardinal direction clockwise (a random start when none was chosen)."""
    if current not in DIRECTIONS:
        return None
    return DIRECTIONS[(DIRECTIONS.index(current) + 1) % len(DIRECTIONS)]


class Agent(RallyRunner):
    search_direction = None
    march_attempts = 0
    hunt_diagnostics: HuntDiagnostics | None = None
    hunt_metrics: HuntMetrics | None = None
    dig: DigWorkflow | None = None

    def __init__(self, serial: str, mode: str, minutes: float | None = None, max_joins: int | None = None,
                 max_attacks: int | None = None, log_dir: Path | None = None, max_refills: int | None = 5,
                 pacing_config: Path | None = None, *, background: bool = False,
                 stop_event: Event | None = None, on_log: Callable[[str], None] | None = None):
        if mode not in MODES:
            raise ValueError(f"Mode must be one of: {', '.join(MODES)}.")
        if max_refills is not None and (type(max_refills) is not int or max_refills < 0):
            raise ValueError("The stamina refill limit must be a nonnegative integer or None.")
        if max_attacks is not None and (type(max_attacks) is not int or not 0 <= max_attacks <= 100):
            raise ValueError("The attack limit must be 0–100 or None (unlimited).")
        self.rallies = mode in ("rallies", "both")
        super().__init__(serial, minutes, max_joins, log_dir, pacing_config=pacing_config,
                         background=background, rallies=self.rallies, stop_event=stop_event, on_log=on_log)
        self.mode = mode
        if self.rallies:
            self.dig = DigWorkflow()
        if mode in ("goldies", "both"):
            self.hunt_diagnostics = HuntDiagnostics(self.log_dir)
            self.hunt_metrics = HuntMetrics(self.log)
        self.max_attacks, self.attacks = max_attacks, 0
        self.march_attempts = 0
        self.squad_last_used = {}
        self.pending_returns: dict[int, float] = {}
        self.searched_on_return: set[int] = set()
        self.pending_target_frame = None
        self.return_home = False
        self.hunting =mode in ("goldies", "both") and (max_attacks is None or max_attacks > 0)
        self.next_hunt = 0.0
        self.next_rally_back = None
        self.rally_back_attempts = 0
        self.last_rally_back_screen = None
        self.chain = False
        self.max_refills, self.refills = max_refills, 0
        self.hunt_config = HuntConfig.load(ROOT / "configs/hunt.json")
        self.player_style = PlayerStyle.load(ROOT / "configs/player_style.json")
        self.max_march = self.hunt_config.max_march_seconds
        self.target_memory = TargetMemory(lifetime=self.max_march + 120,
                                         state_path=ROOT / "runs" / "target-memory.npz")
        (self.log_dir / "hunt.json").write_text(json.dumps(self.hunt_config.settings(), indent=2), encoding="utf-8")
        (self.log_dir / "player_style.json").write_text(json.dumps(self.player_style.settings(), indent=2), encoding="utf-8")

    # ------------------------------------------------------------ safety
    def shot(self, tag: str = "", keep: bool = False) -> Image.Image:
        image = super().shot(tag, keep)
        observed_at = time.monotonic()
        vision = getattr(self, "vision", None)
        if vision is not None and vision.teleport_mode(image):
            # Base relocation must never happen. Cancel (Esc, then the panel's X) and stop the agent.
            image.save(self.log_dir / f"{self.step:04d}_TELEPORT_MODE.png")
            self.game.escape()
            time.sleep(0.8)
            check = self._capture_frame()
            if vision.teleport_mode(check):
                self.game.click(*TELEPORT_PANEL_CLOSE)
                time.sleep(0.8)
                check = self._capture_frame()
            check.save(self.log_dir / f"{self.step:04d}_after_teleport_cancel.png")
            raise SafetyStop("The base teleport screen opened. The agent canceled it and is stopping."
                             + ("" if not vision.teleport_mode(check) else " Cancellation failed. Check the game!"))
        if self.hunt_metrics is not None and self.hunt_metrics.watching and vision is not None:
            self.hunt_metrics.observe_returning(vision.returning_squads(image), observed_at=observed_at)
        return image

    def settle(self, timeout: float = 2.0) -> Image.Image:
        """Wait until two consecutive frames are nearly identical (camera stopped moving)."""
        end = time.time() + timeout
        previous = np.asarray(self.shot().convert("L"), dtype=np.int16)
        while True:
            image = self.shot()
            current = np.asarray(image.convert("L"), dtype=np.int16)
            if np.abs(current - previous).mean() < 2.0 or time.time() >= end:
                return image
            previous = current

    # ------------------------------------------------------------ hunt

    def popup_open(self, image: Image.Image) -> bool:
        return bool(dispatch_open(image) or self.vision.target_open(image) or self.vision.stamina_blocked(image)
                    or self.vision.chooser_open(image)
                    or self.vision.stamina_window_open(image)
                    or self.vision.tile_menu_open(image) or read_rally_list(image).is_rally_screen)

    def close_popup(self, image: Image.Image):
        """Escape only when a popup is known to be open (Esc on the bare map opens the quit dialog)."""
        if self.vision.stamina_window_open(image):
            self.game.click(*STAMINA_WINDOW_CLOSE)
            time.sleep(0.6)
            image = self.shot()
        if (dispatch_open(image) or self.vision.target_open(image) or self.vision.stamina_blocked(image)
                or self.vision.chooser_open(image)
                or self.vision.tile_menu_open(image)):
            self.game.escape()
            time.sleep(0.6)

    def hunt_once(self):
        """Launch two squads, then look for replacements near their return routes."""
        image = self.shot()
        if self.vision.is_overview(image):
            self.zoom_to_map()
            self.next_hunt = time.time() + 0.15
            return
        if self.popup_open(image):
            self.close_popup(image)
            self.next_hunt = time.time() + 0.15
            return
        if not self.vision.is_map(image):
            self.next_hunt = time.time() + 0.5
            return
        now = time.monotonic()
        self.pending_returns = {slot: deadline for slot, deadline in self.pending_returns.items() if deadline > now}
        if self.follow_returning_squad(image):
            return
        priority = self.priority_squads()
        waiting = priority.intersection(self.pending_returns)
        hold_camera = len(priority) == PRIORITY_SQUAD_COUNT and bool(waiting)
        if len(priority) < PRIORITY_SQUAD_COUNT:
            eligible = HUNT_SLOTS - priority
        elif waiting == priority and priority <= self.searched_on_return:
            # Spare squads may take a target already visible while the pair is out.
            eligible = HUNT_SLOTS.difference(self.pending_returns)
        else:
            eligible = priority - waiting
        if eligible and self.hunt_on_map(eligible_slots=eligible):
            return
        if hold_camera:
            self.next_hunt = time.time() + 0.15
            return
        if self.return_home:
            if not self.march_attempts:
                self.go_home_and_turn()
                self.next_hunt = time.time() + 0.15
                return
            self.return_home = False
            old = self.search_direction
            self.search_direction = next_direction(old)
            self.log("hunt_turn", previous=old, direction=self.search_direction,
                     reason="This map view has been checked. Searching nearby in another direction.")
        direction = self.search_direction
        plan = make_directional_plan(self.hunt_config, direction=direction)
        if plan.steps:
            self.search_direction = plan.steps[0]
            self.pan(*self.search_direction)
            self.log("hunt_pan", direction=self.search_direction, reason="No free zombie visible; searching forward on the same map.")
        self.next_hunt = time.time() + 0.15

    def priority_squads(self) -> frozenset[int]:
        return frozenset(tuple(self.squad_last_used)[:PRIORITY_SQUAD_COUNT])

    def follow_returning_squad(self, image: Image.Image) -> bool:
        """Recenter on the returning squad and inspect its neighborhood."""
        if not self.pending_returns:
            return False
        priority = self.priority_squads()
        returning = self.vision.returning_squads(image)
        for slot in sorted(returning, key=lambda slot: slot not in priority):
            if slot not in self.pending_returns:
                continue
            if slot not in priority and not priority.isdisjoint(self.pending_returns):
                continue
            self.game.click(*returning[slot])
            del self.pending_returns[slot]
            self.return_home = False
            self.search_direction = None
            self.log("hunt_follow_returning", slot=slot,
                     reason=f"Squad {slot} is returning. Looking for a new Golden Zombie nearby.")
            local = self.settle(2.0)
            if not self.on_return_map(local, slot):
                self.next_hunt = time.time() + 0.15
                return True
            self.hunt_return_neighborhood(slot, include_neighbors=slot in priority)
            self.searched_on_return.add(slot)
            self.next_hunt = max(self.next_hunt, time.time() + 0.15)
            return True
        return False

    def hunt_return_neighborhood(self, slot: int, *, include_neighbors: bool):
        """Check the center and at most one ring of overlapping views."""
        x, y = 0, 0
        self.log("hunt_local_view", slot=slot, offset=(x, y))
        if self.hunt_on_map(preferred_slot=slot) or not include_neighbors:
            return
        for dx, dy in make_search_plan(self.hunt_config).steps[:RETURN_NEIGHBOR_COUNT]:
            if not self.can_hunt() or not self.on_return_map(self.shot(), slot):
                return
            self.pan(dx, dy, scale=0.5)
            x, y = x + dx, y + dy
            self.log("hunt_local_view", slot=slot, offset=(x, y))
            if self.hunt_on_map(preferred_slot=slot):
                return

    def on_return_map(self, image: Image.Image, slot: int) -> bool:
        return (self.vision.is_map(image) and not self.vision.is_overview(image)
                and not self.popup_open(image) and slot in self.vision.returning_squads(image))

    def go_home_and_turn(self):
        """The search went too far: jump back to the base (house arrow) and search a new direction."""
        self.return_home = False
        point = self.vision.home_point(self.shot())
        if point is not None:
            self.game.click(*point)
            self.settle(2.0)
        old = self.search_direction
        self.search_direction = next_direction(old)
        self.log("hunt_home", direction=self.search_direction, previous=old,
                 reason=("The zombie was too far away. Returning to base and searching in another direction."
                         if point is not None else
                         "The zombie was too far away. The base is already on screen. Searching in another direction."))

    def zoom_to_map(self):
        """User-approved zoom: from the overview map, zoom in one notch at a time
        until the normal world map is visible. Stops when that does not happen."""
        for notch in range(1, ZOOM_IN_MAX_NOTCHES + 1):
            self.game.zoom(1)
            image = self.settle(1.0)
            if not self.vision.is_overview(image):
                self.log("zoom_in", reason=f"Switched from the overview map to the world map after {notch} zoom steps.")
                return
        raise SafetyStop(f"The overview map is still visible after {ZOOM_IN_MAX_NOTCHES} zoom steps. Open the world map manually.")

    def pan(self, dx: int, dy: int, *, scale: float = 1.0):
        """Move the view by one search step (finger moves opposite to the view)."""
        sx, sy = round(dx * PAN_STEP[0] * scale), round(dy * PAN_STEP[1] * scale)
        self.game.drag(360 + sx // 2, 640 + sy // 2, 360 - sx // 2, 640 - sy // 2)
        self.settle(1.0)


    def open_target(self, timeout: float):
        """Wait for the Lv.10 target popup; pick the zombie row if the game asks "Choose a target"."""
        image, attack = self.wait_for(lambda im: self.vision.target_attack_point(im) or self.vision.chooser_open(im), timeout)
        if self.vision.chooser_open(image):
            row = self.vision.chooser_zombie_point(image)
            if row is None:
                self.log("hunt_skip_target", reason="The chooser has no “Lv.10 Invading Zombies” row. Closing it.")
                self.close_popup(image)
                return image, None
            self.game.click(*row)
            image, attack = self.wait_for(self.vision.target_attack_point, timeout)
            return image, attack
        return image, (attack if isinstance(attack, tuple) else None)


    def record_pending_skip(self, reason: str, **details):
        if self.hunt_diagnostics is not None and self.pending_target_frame is not None:
            image, point = self.pending_target_frame
            self.hunt_diagnostics.record(reason, image, point, frame=self.step, **details)

    def reserve_target(self, image: Image.Image, point: tuple[int, int]) -> bool:
        """Check a fresh map frame before opening a target once."""
        fresh = self.shot()
        rgb = np.asarray(fresh)
        nearby = [p for p in map_golden_targets(rgb) if (p[0] - point[0]) ** 2 + (p[1] - point[1]) ** 2 < 12 ** 2]
        reason = None
        evidence, evidence_point = fresh, point
        if not self.vision.is_map(fresh) or self.vision.is_overview(fresh) or self.popup_open(fresh):
            reason = "unexpected_view"
            evidence = image
        elif len(nearby) != 1:
            reason = "target_unconfirmed"
        elif map_march_line_toward(np.asarray(image), point):
            reason = "march_line"
            evidence = image
        elif map_march_line_toward(rgb, nearby[0]):
            reason = "march_line"
            evidence_point = nearby[0]
        elif not self.target_memory.available(fresh, nearby):
            reason = "reserved_or_uncertain_location"
            evidence_point = nearby[0]
        if reason is not None:
            if self.hunt_diagnostics is not None:
                self.hunt_diagnostics.record(reason, evidence, evidence_point, frame=self.step,
                                             stage="verification", nearby_candidates=len(nearby))
            self.log("hunt_skip_target", reason="Skipping the target because it is occupied or could not be confirmed in a fresh screenshot.",
                     skip_reason=reason)
            return False
        # Opening an information window is not an attack. Keep this observation
        # for the reservation made immediately before March, not before selection.
        self.pending_target_frame = (fresh, nearby[0])
        return True


    def hunt_on_map(self, *, preferred_slot: int | None = None, eligible_slots: frozenset[int] = HUNT_SLOTS) -> bool:
        """Try visible targets in order. Return False only when this view is exhausted."""
        image = self.shot()
        checked = []
        while True:
            if not self.vision.is_map(image) or self.vision.is_overview(image) or self.popup_open(image):
                return True
            if preferred_slot is not None and preferred_slot not in self.vision.returning_squads(image):
                return True
            if preferred_slot is None and self.follow_returning_squad(image):
                return True
            rgb = np.asarray(image)
            found = [p for p in map_golden_targets(rgb)
                     if all((p[0] - x) ** 2 + (p[1] - y) ** 2 > 18 ** 2 for x, y in checked)]
            without_march = [p for p in found if not map_march_line_toward(rgb, p)]
            targets = self.target_memory.available(image, without_march)
            if self.hunt_diagnostics is not None:
                for point in found:
                    if point not in without_march:
                        self.hunt_diagnostics.record("march_line", image, point, frame=self.step, stage="scan")
                    elif point not in targets:
                        self.hunt_diagnostics.record("reserved_or_uncertain_location", image, point,
                                                     frame=self.step, stage="scan")
            if not targets:
                self.log("hunt_view_checked", checked=len(checked), march_line_count=len(found) - len(without_march),
                         reservation_count=len(without_march) - len(targets))
                return False
            point = targets[0]
            checked.append(point)
            if not self.reserve_target(image, point):
                image = self.shot()
                continue
            self.game.click(*self.pending_target_frame[1])
            image, attack = self.open_target(1.5)
            if attack:
                if self.attack_target(attack, preferred_slot=preferred_slot, eligible_slots=eligible_slots):
                    return True
            else:
                self.record_pending_skip("target_panel_unconfirmed", stage="target_panel")
                if self.vision.target_open(image):
                    self.log("hunt_skip_target", reason="The Invading Zombies target is not Lv.10 (Golden Zombie). Looking for another target.")
                if self.vision.tile_menu_open(image) or self.popup_open(image):
                    self.close_popup(image)
                self.pending_target_frame = None
            image = self.settle(1.0)

    def attack_target(self, attack: tuple[int, int], *, preferred_slot: int | None = None,
                      eligible_slots: frozenset[int] = HUNT_SLOTS) -> bool:
        """Return False for a rejected target, or True to yield after March or when blocked."""
        if self.pending_target_frame is None:
            self.close_popup(self.shot())
            self.next_hunt = time.time() + 0.15
            return True  # the previous target attempt was already consumed
        self.game.click(*attack)
        image, opened = self.wait_for(lambda im: dispatch_open(im) or self.vision.stamina_blocked(im)
                                      or self.vision.stamina_window_open(im), 2.5)
        if self.vision.stamina_window_open(image) or (self.vision.stamina_blocked(image) and not dispatch_open(image)):
            image = self.refill_stamina(image)
            if image is None:
                self.pending_target_frame = None
                return True
            opened = True
        if not opened:
            self.record_pending_skip("dispatch_unconfirmed", stage="dispatch")
            self.log("hunt_skip", reason="Squad selection did not open. All squads may be out.")
            self.close_popup(image)
            self.pending_target_frame = None
            self.next_hunt = time.time() + 0.5
            return True
        if self.vision.get_stamina_point(image) is not None:
            image = self.refill_stamina(image)
            if image is None:
                self.pending_target_frame = None
                return True
        for attempt in range(2):
            action, squad = choose_attack_squad(image, last_used=self.squad_last_used,
                                               fill_unused=self.player_style.fill_unused_squads,
                                               preferred_slot=preferred_slot, eligible_slots=eligible_slots)
            if action == "select" and attempt == 0:
                self.game.click(*squad["point"])
                time.sleep(0.3)
                image = self.shot()
                continue
            if action == "march":
                point = march_point(image)
                if point is None:
                    break
                if not self.vision.easy_win(image):
                    self.record_pending_skip("easy_win_unconfirmed", stage="dispatch", slot=squad["slot"])
                    image.save(self.log_dir / f"{self.step:04d}_not_easy.png")
                    self.log("hunt_skip", reason="The squad window did not show “Easy Win”. Skipping this target.")
                    self.close_popup(image)
                    self.pending_target_frame = None
                    return False
                digits = read_march_digits(image)
                nearby_limit = self.attack_march_limit(squad["state"])
                if not march_at_most(digits, nearby_limit):
                    clock = "".join(d or "?" for d in digits) if digits else None
                    too_far = digits is not None and not march_at_most([d or "0" for d in digits], nearby_limit)
                    self.record_pending_skip("march_too_far" if too_far else "march_time_unreadable",
                                             stage="dispatch", slot=squad["slot"], clock=clock,
                                             limit_seconds=nearby_limit, detail_image=image.crop(CLOCK_BOX))
                    image.save(self.log_dir / f"{self.step:04d}_too_far.png")
                    priority = self.priority_squads()
                    hold_camera = len(priority) == PRIORITY_SQUAD_COUNT and not priority.isdisjoint(self.pending_returns)
                    self.return_home |= too_far and preferred_slot is None and not hold_camera
                    display_clock = f"{clock[:2]}:{clock[2:4]}:{clock[4:]}" if clock else "unreadable"
                    self.log("hunt_skip", reason=f"March time {display_clock} exceeds "
                             f"{nearby_limit} s or could not be read. Checking other targets in this view.")
                    self.close_popup(image)
                    self.pending_target_frame = None
                    return False
                pending = self.pending_target_frame
                if pending is None:
                    self.close_popup(image)
                    self.next_hunt = time.time() + 0.25
                    return True
                if not self.target_memory.available(*pending):
                    self.record_pending_skip("reserved_or_uncertain_location", stage="dispatch", slot=squad["slot"])
                    self.pending_target_frame = None
                    self.close_popup(image)
                    return False
                slot = squad["slot"]
                previous_destination = self.vision.outgoing_marches(pending[0]).get(slot)
                self.target_memory.reserve(*pending, slot=slot)
                self.pending_target_frame = None
                self.march_attempts += 1
                self.game.click(*point)
                after, confirmed = self.wait_for(
                    lambda im: self.vision.stamina_window_open(im) or (
                        self.vision.confirms_new_march(im, slot, previous_destination) and not dispatch_open(im)
                    ),
                    MARCH_CONFIRM_SECONDS,
                )
                confirmed_at = time.monotonic()
                if self.vision.stamina_window_open(after):
                    if self.refill_stamina(after) is None:
                        return True
                    self.next_hunt = time.time() + 0.5   # re-open the target with fresh stamina
                    return True
                after.save(self.log_dir / f"{self.step:04d}_attack.png")
                if not confirmed:
                    if self.hunt_diagnostics is not None:
                        self.hunt_diagnostics.record("march_unconfirmed", *pending, frame=self.step,
                                                     stage="dispatch", slot=slot)
                    self.log("hunt_skip", reason="Could not confirm a new outgoing march for the same squad.",
                             slot=slot, march_attempts=self.march_attempts)
                    self.close_popup(after)
                    self.next_hunt = time.time() + 0.5
                    return True
                self.attacks += 1
                self.return_home = False
                self.search_direction = None
                sent_at = confirmed_at
                self.squad_last_used[slot] = sent_at
                if self.hunt_metrics is not None:
                    self.hunt_metrics.confirm_march(slot, confirmed_at=confirmed_at)
                # After an unseen return, release the slot for ordinary hunting.
                travel = sum(int(digit or "9") * unit for digit, unit in zip(digits, (36000, 3600, 600, 60, 10, 1)))
                self.pending_returns[slot] = sent_at + 2 * min(travel, nearby_limit) + RETURN_GRACE_SECONDS
                self.chain = True
                self.log("attacked", reason=f"Golden Zombie attack with squad {slot} ({squad['state']}).",
                         slot=slot, confirmed_attacks=self.attacks, march_attempts=self.march_attempts)
                self.next_hunt = time.time() + 0.15
                return True
            break
        self.record_pending_skip("eligible_squad_unconfirmed", stage="dispatch", slot=preferred_slot)
        self.log("hunt_wait", reason="Waiting for an idle or returning squad.")
        self.close_popup(self.shot())
        self.pending_target_frame = None
        self.next_hunt = time.time() + 0.5
        return True

    def attack_march_limit(self, squad_state: str) -> int:
        return self.max_march

    def can_refill(self) -> bool:
        return self.max_refills is None or self.refills < self.max_refills

    def refill_stamina(self, image: Image.Image) -> Image.Image | None:
        """One allowed refill (free claim or a 10/50 item), verified, then back to the dispatch popup."""
        if not self.can_refill():
            self.stop_hunting(image, f"Stamina refill limit reached ({self.max_refills}). Hunt stopped.")
            return None
        point = self.vision.get_stamina_point(image)
        if point is not None:
            self.game.click(*point)
        image, opened = self.wait_for(self.vision.stamina_window_open, 2.5)
        if not opened:
            self.stop_hunting(image, "Could not identify the stamina window. Hunt stopped without making a purchase.")
            return None
        image, choice = self.wait_for(self.vision.stamina_action, 1.5)   # toasts can cover a row briefly
        if choice is None:
            image.save(self.log_dir / f"{self.step:04d}_no_refill.png")
            self.game.click(*STAMINA_WINDOW_CLOSE)
            self.stop_hunting(self.shot(), "No free stamina or 10/50-stamina items. Hunt stopped without spending diamonds.")
            return None
        action, point = choice

        def bar(im):
            return np.asarray(im.convert("L"))[262:300, 100:660].astype(np.int16)
        before = bar(image)
        self.game.click(*point)
        after, changed = self.wait_for(lambda im: np.abs(bar(im) - before).mean() > 3, 4.0)
        after.save(self.log_dir / f"{self.step:04d}_refill_{action}.png")
        self.refills += 1
        if not changed:
            self.game.click(*STAMINA_WINDOW_CLOSE)
            self.stop_hunting(self.shot(), f"Could not confirm the stamina refill ({action}). Hunt stopped without retrying.")
            return None
        limit = self.max_refills if self.max_refills is not None else "piiramatu"
        self.log("stamina_refill", reason=f"{action} added stamina ({self.refills}/{limit}).")
        self.game.click(*STAMINA_WINDOW_CLOSE)
        image, back = self.wait_for(dispatch_open, 2.5)
        return image if back else None

    def stop_hunting(self, image: Image.Image, reason: str):
        image.save(self.log_dir / f"{self.step:04d}_stamina.png")
        self.log("hunt_stop", reason=reason)
        self.close_popup(image)
        self.hunting = False

    # ------------------------------------------------------------ main loop
    def can_hunt(self) -> bool:
        return self.hunting and (self.max_attacks is None or self.march_attempts < self.max_attacks)

    def wait_for_rally_map(self, image: Image.Image, *, rally_list_open: bool = False,
                           squad_selection_open: bool = False, target_chooser_open: bool = False) -> bool:
        """Close menus and verify the world map before allowing rally actions again."""
        close_point = self.vision.player_profile_close_point(image)
        if close_point is not None:
            screen = "player_profile"
        elif squad_selection_open:
            screen = "squad_selection"
        elif rally_list_open:
            screen, close_point = "rally_list", BACK_BUTTON
        elif target_chooser_open:
            screen = "choose_target"
        elif self.vision.tile_menu_open(image):
            screen = "tile_menu"
        elif self.vision.is_map(image):
            if self.rally_back_attempts:
                self.log("rally_map_recovered", reason="World map recognized. Resuming rallies.",
                         attempts=self.rally_back_attempts)
            self.next_rally_back = None
            self.rally_back_attempts = 0
            self.last_rally_back_screen = None
            return False
        else:
            screen = "unknown"

        now = time.monotonic()
        if self.next_rally_back is None:
            self.next_rally_back = now + (RALLY_BACK_DELAY if screen == "unknown" else 0)
        if now >= self.next_rally_back:
            if self.rally_back_attempts < RALLY_BACK_LIMIT:
                if screen == "squad_selection" and self.last_rally_back_screen == screen:
                    close_point = dispatch_dismiss_point(image)
                self.pacing.before_observation()
                if close_point is None:
                    self.game.escape()
                else:
                    self.game.click(*close_point)
                self.rally_back_attempts += 1
                self.last_rally_back_screen = screen
                self.next_rally_back = time.monotonic() + RALLY_BACK_DELAY
                self.log("rally_map_back", reason="Tried to close the current screen to return to the map.",
                         screen=screen, attempt=self.rally_back_attempts,
                         action="back" if close_point is None else "tap", point=close_point)
            else:
                screenshot = f"{self.step:04d}_rally_map_blocked.png"
                image.save(self.log_dir / screenshot)
                self.log("rally_map_waiting", reason="Back did not restore the world map. Waiting for the map.",
                         screenshot=screenshot)
                self.next_rally_back = float("inf")
        return True

    def run(self):
        attack_limit = 'no March command limit' if self.max_attacks is None else f'up to {self.max_attacks} March commands'
        self.log("start", reason=f"Mode {self.mode}. {self.describe_join_limit().capitalize()}. {attack_limit.capitalize()}.")
        if self.dig is not None and self.dig.missing:
            self.log("dig_unavailable", reason="Dig recognition needs calibration images.", missing=self.dig.missing)
        try:
            while time.time() < self.deadline:
                rallies_open = self.rallies and self.can_join()
                hunting_open = self.can_hunt()
                if not rallies_open and not hunting_open:
                    break
                self.pacing.before_cycle()
                image = self.shot()
                if rallies_open and self.dig is not None and self.dig.step(self, image):
                    continue
                rally_list_open = read_rally_list(image).is_rally_screen
                squad_selection_open = dispatch_open(image)
                target_chooser_open = not (rally_list_open or squad_selection_open) and self.vision.chooser_open(image)
                if not rallies_open and (rally_list_open or squad_selection_open):
                    self.back_to_map()
                    continue
                if not rallies_open and target_chooser_open:
                    self.close_popup(image)
                    continue
                if not (rally_list_open or squad_selection_open or target_chooser_open) and self.vision.is_overview(image):
                    self.zoom_to_map()
                    continue
                if rallies_open and self.wait_for_rally_map(
                        image, rally_list_open=rally_list_open, squad_selection_open=squad_selection_open,
                        target_chooser_open=target_chooser_open):
                    time.sleep(0.25)
                    continue
                if rallies_open and time.time() >= self.cooldown_until:
                    point = find_alert(image, self.alert)
                    if point is not None and has_new_badge(image, point):
                        self.game.click(*point)
                        joined = self.try_join()
                        if self.last_rally_slot is not None:
                            self.pending_returns.pop(self.last_rally_slot, None)
                            if self.hunt_metrics is not None:
                                self.hunt_metrics.rally_march(self.last_rally_slot)
                        self.cooldown_until = time.time() + (1.5 if joined else 4.0)
                        if not self.can_join():
                            self.back_to_map()
                        continue
                if hunting_open and time.time() >= self.next_hunt:
                    self.hunt_once()
                    continue
                if self.rallies and self.help_allies(image):
                    continue
                time.sleep(0.15)
            self.log("stop", reason=f"Session ended with {self.joins} rally joins, {self.attacks} confirmed attacks from "
                     f"{self.march_attempts} March commands and {self.helps} alliance help presses.",
                     confirmed_attacks=self.attacks, march_attempts=self.march_attempts)
        except (UserInterrupt, SafetyStop, PacingInterrupted, PacingDeadline, ZoomError) as exc:
            self.log("stop", reason=str(exc))
        except DeviceError as exc:
            self.log("stop", reason=f"ADB error: {exc}")
        except KeyboardInterrupt:
            self.log("stop", reason="Session stopped with Ctrl+C.")
        finally:
            if self.hunt_metrics is not None:
                self.hunt_metrics.finish()
