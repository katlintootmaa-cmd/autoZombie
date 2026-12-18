"""Join an alliance excavation from its chat link and collect its map reward."""

from hashlib import sha256
from pathlib import Path
import time

from PIL import Image

from .paths import ROOT
from .rally_join import SIZE, _asset, _best, _gray, decide_dispatch, dispatch_open, squad_bar


ASSETS = ROOT / "assets" / "dig"
BOXES = {
    "alert": (0, 850, 720, 1190),
    "alliance_chat": (0, 0, 720, 265),
    "chat_link": (20, 200, 700, 1140),
    "site": (160, 280, 560, 940),
    "help": (160, 360, 560, 1000),
    "claim": (160, 280, 560, 1000),
    "reward": (60, 170, 660, 1120),
}
SITE_RADIUS = 150
SITE_GRACE_SECONDS = 8.0
RETRY_SECONDS = 15.0


class DigWorkflow:
    def __init__(self, directory: Path = ASSETS):
        self.templates = {}
        self.missing = tuple(name for name in BOXES if not (directory / f"{name}.png").is_file())
        if not self.missing:
            for name, (left, top, right, bottom) in BOXES.items():
                template = _asset(directory / f"{name}.png")
                height, width = template.shape
                if width > right - left or height > bottom - top or template.std() < 5:
                    raise ValueError(f"Invalid dig template: {name}.png")
                self.templates[name] = template
        self.site = None
        self.site_seen_at = 0.0
        self.next_alert = 0.0
        self.sent_links: set[bytes] = set()

    def point(self, image: Image.Image, name: str, *, near_site: bool = False) -> tuple[int, int] | None:
        if image.size != SIZE or name not in self.templates:
            return None
        left, top, right, bottom = BOXES[name]
        template = self.templates[name]
        if near_site:
            x, y = self.site
            left, right = max(left, x - SITE_RADIUS), min(right, x + SITE_RADIUS)
            top, bottom = max(top, y - SITE_RADIUS), min(bottom, y + SITE_RADIUS)
        if right - left < template.shape[1] or bottom - top < template.shape[0]:
            return None
        score, point = _best(_gray(image), template, (left, top, right, bottom))
        return point if score >= 0.90 else None

    def step(self, agent, image: Image.Image) -> bool:
        if self.site is not None:
            return self.watch_reward(agent, image)
        if not self.templates or time.monotonic() < self.next_alert:
            return False
        alert = self.point(image, "alert")
        if alert is None or not agent.vision.is_map(image) or dispatch_open(image):
            return False
        try:
            self.join(agent, alert)
        finally:
            self.next_alert = time.monotonic() + RETRY_SECONDS
        return True

    def join(self, agent, alert: tuple[int, int]):
        agent.game.click(*alert)
        chat, link = agent.wait_for(
            lambda image: self.point(image, "alliance_chat") and self.point(image, "chat_link"), 3.0)
        if not link:
            agent.log("dig_skip", reason="An alliance Dig Up Treasure link was not recognized.")
            return
        x, y = link
        # Include the coordinate text to the right of, and beneath, the static link prefix.
        card = chat.crop((x, max(0, y - 18), min(chat.width, x + 290), y + 48))
        link_id = sha256(card.convert("L").tobytes()).digest()
        if link_id in self.sent_links:
            return
        # Follow the link on the card. The game supplies the original warzone and coordinates.
        agent.game.click(*link)
        _, site = agent.wait_for(lambda image: self.point(image, "site"), 4.0)
        if site is None:
            agent.log("dig_skip", reason="The linked excavation site was not recognized.")
            return
        self.site = site
        march_sent = False
        try:
            agent.game.click(*site)
            _, help_point = agent.wait_for(lambda image: self.point(image, "help", near_site=True), 2.5)
            if help_point is None:
                agent.log("dig_skip", reason="The excavation's help control was not recognized.")
                return
            agent.game.click(*help_point)
            image, opened = agent.wait_for(dispatch_open, 3.0)
            if not opened:
                agent.log("dig_skip", reason="Dig squad selection did not open.")
                return
            decision = decide_dispatch(image, agent.config)
            if decision.action == "select_squad":
                agent.game.click(*decision.point)
                selected_slot = next(s["slot"] for s in decision.squads if s["point"] == decision.point)
                image, selected = agent.wait_for(
                    lambda im: dispatch_open(im) and any(
                        squad["selected"] and squad["slot"] == selected_slot
                        for squad in squad_bar(im)
                    ), 2.0)
                if not selected:
                    agent.log("dig_skip", reason="The requested dig squad was not selected.")
                    return
                decision = decide_dispatch(image, agent.config)
            if decision.action != "march":
                agent.log("dig_skip", reason=decision.reason)
                return
            slot = next(s["slot"] for s in decision.squads if s["selected"])
            previous = agent.vision.outgoing_marches(image).get(slot)
            self.sent_links.add(link_id)
            agent.game.click(*decision.point)
            march_sent = True
            _, confirmed = agent.wait_for(
                lambda im: not dispatch_open(im) and agent.vision.confirms_new_march(im, slot, previous), 6.0)
            if confirmed:
                agent.log("dig_joined", reason="A new dig march was confirmed. Watching this site for its reward.",
                          squad=slot)
                return
            agent.log("dig_march_unconfirmed", reason="Could not verify the dig march. Watching the site for its reward.",
                      squad=slot)
        finally:
            if march_sent:
                self.site_seen_at = time.monotonic()
            else:
                self.site = None

    def watch_reward(self, agent, image: Image.Image) -> bool:
        if dispatch_open(image):
            return False
        claim = self.point(image, "claim", near_site=True) if agent.vision.is_map(image) else None
        if claim is not None:
            self.site = None
            agent.game.click(*claim)
            _, confirmed = agent.wait_for(lambda im: self.point(im, "reward"), 3.0)
            if confirmed:
                agent.log("dig_claimed", reason="The excavation reward was confirmed.")
            else:
                agent.log("dig_claim_unconfirmed", reason="The claim was sent, but the reward was not confirmed.")
            return True
        site = self.point(image, "site", near_site=True)
        now = time.monotonic()
        if site is not None:
            self.site_seen_at = now
        if now - self.site_seen_at <= SITE_GRACE_SECONDS:
            time.sleep(0.20)
            return True
        self.site = None
        agent.log("dig_site_lost", reason="The excavation and its reward are no longer visible. Resuming rallies.")
        return False
