"""Rally join perception and rule check.

Reads the Alliance Wars rally list and the squad dispatch popup from a 720 x 1280
screenshot. Decisions follow the user's rules (configs/rally.json): only allowed
boss types, and only a squad that is at base or whose march takes at most
`join_only_squads_at_base_or_max_march_seconds`. Anything unreadable means "do not join".
This module never sends input.
"""

from dataclasses import dataclass, field
from functools import lru_cache
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .paths import ROOT


ASSETS = ROOT / "assets" / "rally"
SIZE = (720, 1280)
CLOCK_BOX = (250, 982, 470, 1022)
SLOT_X0, SLOT_STEP, SLOT_Y = 77, 148.6, (1118, 1201)
DIGIT_SIZE = (10, 16)
FOURTH_SLOT_X = (320, 420)
LIST_Y = (168, 1121)
ICONS = ("idle", "returning", "outgoing")


def _gray(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("L"))


@lru_cache(maxsize=128)
def _asset(path: Path, mode: str = "L", as_float: bool = False) -> np.ndarray:
    """Keep immutable templates in memory; restart after editing template files."""
    with Image.open(path) as image:
        array = np.array(image.convert(mode), dtype=np.float32 if as_float else np.uint8)
    array.setflags(write=False)
    return array


def _load(name: str) -> np.ndarray:
    return _asset(ASSETS / name)


@lru_cache(maxsize=2)
def _templates(kind: str) -> tuple:
    mode = "RGB" if kind == "squad" else "L"
    return tuple((path.stem.split("_")[1], _asset(path, mode, True))
                 for path in sorted(ASSETS.glob(f"{kind}_*.png")))


def _best(gray: np.ndarray, template: np.ndarray, box) -> tuple[float, tuple[int, int]]:
    x0, y0, x1, y1 = box
    result = cv2.matchTemplate(gray[y0:y1, x0:x1], template, cv2.TM_CCOEFF_NORMED)
    _, value, _, loc = cv2.minMaxLoc(result)
    return float(value), (x0 + loc[0] + template.shape[1] // 2, y0 + loc[1] + template.shape[0] // 2)


def _all(gray: np.ndarray, template: np.ndarray, box, threshold: float) -> list[tuple[int, int, float]]:
    x0, y0, x1, y1 = box
    result = cv2.matchTemplate(gray[y0:y1, x0:x1], template, cv2.TM_CCOEFF_NORMED)
    hits = []
    for y, x in sorted(zip(*np.where(result >= threshold)), key=lambda p: -result[p]):
        if all(abs(x - a) > 20 or abs(y - b) > 20 for a, b, _ in hits):
            hits.append((int(x), int(y), float(result[y, x])))
    return [(x0 + x + template.shape[1] // 2, y0 + y + template.shape[0] // 2, v) for x, y, v in hits]


def load_config(path: Path | None = None) -> dict:
    config = json.loads((path or ROOT / "configs" / "rally.json").read_text(encoding="utf-8"))
    limit = config.get("join_only_squads_at_base_or_max_march_seconds")
    if not isinstance(limit, int) or not 0 <= limit < 60:
        raise ValueError("configs/rally.json is missing a valid march time limit.")
    if not set(config.get("allowed_targets", [])) <= {"golden_zombie", "zombie_boss"}:
        raise ValueError("configs/rally.json specifies an unknown rally target.")
    return config


# ---------------------------------------------------------------- rally list

@dataclass(frozen=True)
class RallyCard:
    boss: str
    boss_y: int
    free_slot: tuple[int, int] | None


@dataclass(frozen=True)
class RallyList:
    is_rally_screen: bool
    refresh: tuple[int, int] | None
    cards: tuple[RallyCard, ...] = ()
    row_positions: tuple[int, ...] = ()


def read_rally_list(image: Image.Image) -> RallyList:
    if image.size != SIZE:
        return RallyList(False, None)
    gray = _gray(image)
    title, _ = _best(gray, _load("alliance_wars_title.png"), (0, 0, 300, 60))
    if title < 0.85:
        return RallyList(False, None)
    value, point = _best(gray, _load("refresh_button.png"), (200, 1150, 520, 1280))
    refresh = point if value >= 0.85 else None
    plus = _load("free_slot.png")
    cards = []
    for _, y, _ in sorted(_all(gray, _load("zombie_boss.png"), (420, LIST_Y[0], 720, LIST_Y[1]), 0.8),
                          key=lambda hit: hit[1]):
        # User rule: always join through the fourth (rightmost) slot. Slots fill left to
        # right, so it stays free longest and a shifted list cannot turn it into an avatar.
        top, bottom = max(LIST_Y[0], y - 120), y - 20
        slots = (_all(gray, plus, (FOURTH_SLOT_X[0], top, FOURTH_SLOT_X[1], bottom), 0.8)
                 if bottom - top >= plus.shape[0] else [])
        free = tuple(slots[0][:2]) if slots else None
        cards.append(RallyCard("zombie_boss", y, free))
    # Attack labels are shared by all rally types and stay fixed within each card.
    rows = _all(gray, _load("rally_row_attack.png"), (505, LIST_Y[0], 638, LIST_Y[1]), 0.87)
    return RallyList(True, refresh, tuple(cards), tuple(sorted(y for _, y, _ in rows)))


def pick_card(rally_list: RallyList, config: dict) -> RallyCard | None:
    for card in rally_list.cards:
        if card.boss in config["allowed_targets"] and card.free_slot is not None:
            return card
    return None


# ---------------------------------------------------------------- squad popup

def squad_bar(image: Image.Image) -> list[dict]:
    """State (idle/returning/outgoing/unknown) and selection for squads 1-4."""
    rgb = np.asarray(image.convert("RGB"))
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    templates = _templates("squad")
    squads = []
    for slot in range(4):
        x0 = round(SLOT_X0 + SLOT_STEP * slot)
        icon = rgb[1121:1145, x0 + 2:x0 + 28].astype(np.float32)
        errors = {}
        for name, template in templates:
            error = float(np.sqrt(np.mean((icon - template) ** 2)))
            errors[name] = min(error, errors.get(name, error))
        ranked = sorted(errors.items(), key=lambda item: item[1])
        state = ranked[0][0]
        if ranked[0][1] > 45 or (len(ranked) > 1 and ranked[1][1] - ranked[0][1] < 10):
            state = "unknown"
        # The selected card has a golden frame on its top and bottom edge.
        ring = np.concatenate([hsv[SLOT_Y[0]:SLOT_Y[0] + 4, x0 + 4:x0 + 118].reshape(-1, 3),
                               hsv[SLOT_Y[1] - 4:SLOT_Y[1], x0 + 4:x0 + 118].reshape(-1, 3)])
        golden = float(((ring[:, 0] >= 15) & (ring[:, 0] <= 35) & (ring[:, 1] > 120) & (ring[:, 2] > 180)).mean())
        squads.append({"slot": slot + 1, "state": state, "selected": golden > 0.4, "golden": round(golden, 2),
                       "point": (x0 + 61, (SLOT_Y[0] + SLOT_Y[1]) // 2)})
    return squads


def glyphs(image: Image.Image) -> list[np.ndarray] | None:
    x0, y0, x1, y1 = CLOCK_BOX
    gray = _gray(image)[y0:y1, x0:x1]
    mask = (gray > 225).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    parts = sorted((tuple(int(v) for v in stats[i]) for i in range(1, count)
                    if stats[i][4] >= 4 and stats[i][3] < 30), key=lambda s: s[0])
    groups = []
    for x, y, w, h, _ in parts:
        if groups and x < groups[-1][1] - 1:   # colon dots share the same columns
            g = groups[-1]
            groups[-1] = [g[0], max(g[1], x + w), min(g[2], y), max(g[3], y + h)]
        else:
            groups.append([x, x + w, y, y + h])
    if len(groups) != 8 or any(groups[i][1] - groups[i][0] > 7 for i in (2, 5)):
        return None
    return [cv2.resize(mask[g[2]:g[3], g[0]:g[1]] * 255, DIGIT_SIZE, interpolation=cv2.INTER_AREA)
            for i, g in enumerate(groups) if i not in (2, 5)]


def read_march_digits(image: Image.Image) -> list[str | None] | None:
    """Six HHMMSS digits; None for an unrecognised digit, None overall if the clock is unreadable."""
    if image.size != SIZE:
        return None
    found = glyphs(image)
    if found is None:
        return None
    templates = _templates("digit")
    digits = []
    for glyph in found:
        ranked = sorted((float(np.sqrt(np.mean((glyph.astype(np.float32) - t) ** 2))), d)
                        for d, t in templates)
        # If the closest digit is too different or too close to another match, leave it unreadable.
        clear = ranked[0][0] < 70 and (len(ranked) == 1 or ranked[1][0] - ranked[0][0] >= 20)
        digits.append(ranked[0][1] if clear else None)
    return digits


def march_at_most(digits: list[str | None] | None, limit: int) -> bool:
    """True only when the HH:MM:SS clock is certainly at most `limit` seconds (limit < 1 h)."""
    if digits is None or len(digits) != 6 or not 0 <= limit < 3600:
        return False
    if digits[0] != "0" or digits[1] != "0" or digits[2] is None or digits[3] is None:
        return False
    minutes = int(digits[2]) * 10 + int(digits[3])
    if minutes * 60 + 59 <= limit:
        return True
    if minutes * 60 > limit or digits[4] is None:
        return False
    tens = int(digits[4])
    if minutes * 60 + tens * 10 + 9 <= limit:
        return True
    if digits[5] is None:
        return False
    return minutes * 60 + tens * 10 + int(digits[5]) <= limit


def march_within(digits: list[str | None] | None, limit: int) -> bool:
    """True only when the clock is certainly at most `limit` seconds (limit < 60)."""
    if digits is None or len(digits) != 6 or any(d is None for d in digits[:5]):
        return False
    if digits[:4] != ["0", "0", "0", "0"]:
        return False
    tens, ones = int(digits[4]), digits[5]
    if tens * 10 + 9 <= limit:
        return True          # the ones digit cannot push it over the limit
    if ones is None:
        return False
    return tens * 10 + int(ones) <= limit


@dataclass(frozen=True)
class JoinDecision:
    action: str               # "march", "select_squad", "skip"
    reason: str
    point: tuple[int, int] | None = None
    squads: list = field(default_factory=list)
    march_digits: list | None = None


def march_point(image: Image.Image) -> tuple[int, int] | None:
    if image.size != SIZE:
        return None
    template = _asset(ROOT / "assets" / "workflow" / "march_button.png")
    value, point = _best(_gray(image), template, (100, 600, 620, 1200))
    return point if value >= 0.9 else None


def dispatch_open(image: Image.Image) -> bool:
    """True when the squad dispatch popup (March button) is on screen."""
    if image.size != SIZE:
        return False
    template = _asset(ROOT / "assets" / "workflow" / "march_button.png")
    return _best(_gray(image), template, (100, 600, 620, 1200))[0] >= 0.9


def dispatch_dismiss_point(image: Image.Image) -> tuple[int, int] | None:
    """Find clear terrain above a recognized squad selection popup."""
    rgb = np.asarray(image.convert("RGB"))
    for y in (350, 250, 450):
        for x in (365, 275, 455, 185, 545):
            patch = rgb[y - 16:y + 16, x - 16:x + 16]
            if patch.std(axis=(0, 1)).max() > 5:
                continue
            hue, saturation, value = cv2.cvtColor(patch, cv2.COLOR_RGB2HSV).transpose(2, 0, 1)
            terrain = (35 <= hue) & (hue <= 91) & (saturation >= 80) & (90 <= value) & (value <= 185)
            if terrain.all():
                return x, y
    return None


def decide_dispatch(image: Image.Image, config: dict | None = None) -> JoinDecision:
    config = config or load_config()
    limit = config["join_only_squads_at_base_or_max_march_seconds"]
    if image.size != SIZE:
        return JoinDecision("skip", "Only 720 × 1280 screenshots are supported.")
    gray = _gray(image)
    march_template = _asset(ROOT / "assets" / "workflow" / "march_button.png")
    march_score, march_point = _best(gray, march_template, (100, 600, 620, 1200))
    if march_score < 0.9:
        return JoinDecision("skip", "The March button was not found. Open the squad selection screen.")
    squads = squad_bar(image)
    selected = [s for s in squads if s["selected"]]
    digits = read_march_digits(image)
    if len(selected) != 1:
        return JoinDecision("skip", "Could not identify the selected squad with confidence.",
                            squads=squads, march_digits=digits)
    chosen = selected[0]
    if chosen["state"] == "idle":
        return JoinDecision("march", f"Squad {chosen['slot']} is at base.", march_point, squads, digits)
    if chosen["state"] == "returning" and march_within(digits, limit):
        return JoinDecision("march", f"Squad {chosen['slot']} is returning and its march time is at most {limit} s.",
                            march_point, squads, digits)
    idle = [s for s in squads if s["state"] == "idle"]
    if idle:
        return JoinDecision("select_squad", f"Squad {chosen['slot']} is ineligible. Select squad "
                            f"{idle[0]['slot']}, which is at base.", idle[0]["point"], squads, digits)
    return JoinDecision("skip", f"No squad is at base or within the {limit} s march limit.",
                        squads=squads, march_digits=digits)
