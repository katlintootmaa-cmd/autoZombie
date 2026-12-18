"""Golden Zombie map hunt: perception helpers and one guarded attack attempt.

Overview icons are matched by shape and checked for the golden colour, so red
zombie skulls and orange resource crates are not taken as targets.
"""

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .paths import ROOT
from .rally_join import ASSETS, dispatch_open, squad_bar


WORKFLOW = ROOT / "assets" / "workflow"
OVERVIEW_BASE_BUTTON = (644, 1218)
ZOMBIE_AFTER_ZOOM = (355, 628)   # the clicked overview icon lands here after the game zooms in
STAMINA_WINDOW_CLOSE = (665, 143)
TELEPORT_PANEL_CLOSE = (657, 1157)  # X of the "Free Teleport" panel, far from the confirm (✓) button
MIN_DASHES, MIN_LINE_LENGTH = 14, 50   # measured: march line 26 dashes / 92 px; clutter at most 9 / 34 px


def march_line_toward(rgb: np.ndarray, point: tuple[int, int], max_dash: int = 5) -> bool:
    """True when a dotted march line (any player) runs toward the icon on the overview map."""
    x, y = point
    x0, y0, x1, y1 = max(0, x - 140), max(0, y - 140), min(rgb.shape[1], x + 140), min(rgb.shape[0], y + 140)
    hsv = cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2HSV)
    h, s, v = (hsv[..., i].astype(int) for i in range(3))
    bright = (((s > 90) & (v > 170)) & ~((h >= 80) & (h <= 100))) | ((s < 50) & (v > 215))
    count, _, stats, centres = cv2.connectedComponentsWithStats(bright.astype(np.uint8), 8)
    dashes = [i for i in range(1, count) if stats[i][4] <= max_dash * max_dash // 2 + 4 and max(stats[i][2], stats[i][3]) <= max_dash]
    if not dashes:
        return False
    dx = centres[dashes, 0] + x0 - x
    dy = centres[dashes, 1] + y0 - y
    radius = np.hypot(dx, dy)
    inside = (radius > 28) & (radius < 140)
    dx, dy = dx[inside], dy[inside]
    # Deterministic ray test: a march line toward the icon is a long run of evenly spaced
    # dashes along one direction from the icon centre.
    for angle in np.deg2rad(np.arange(0, 360, 2)):
        cos, sin = np.cos(angle), np.sin(angle)
        along = cos * dx + sin * dy
        on_ray = np.sort(along[(along > 0) & (np.abs(-sin * dx + cos * dy) <= 5)])
        if len(on_ray) < MIN_DASHES:
            continue
        for run in np.split(on_ray, np.where(np.diff(on_ray) > 12)[0] + 1):
            if len(run) >= MIN_DASHES and run[-1] - run[0] >= MIN_LINE_LENGTH:
                return True
    return False


ZOMBIE_PLATE = np.asarray(Image.open(ASSETS / "zombie_plate_10.png").convert("L"))
ZOMBIE_FACES = tuple(np.asarray(Image.open(ASSETS / f"zombie_face_{index}.png").convert("RGB"))
                     for index in range(1, 8))
GOLD_MINE = np.asarray(Image.open(ASSETS / "gold_mine_map.png").convert("RGB"))
# The level badge can stay the same size while the units on the map get larger.
MAP_SPRITE_SCALES = (1.0, 1.25, 1.5, 1.75, 2.0, 2.3)

# HUD areas on the zoomed-in world map where no target may be picked (x0, y0, x1, y1).
MAP_HUD = ((0, 0, 720, 300), (0, 230, 260, 520), (0, 940, 270, 1280), (0, 1050, 720, 1280), (600, 0, 720, 1280),
           (0, 0, 110, 1280))


def map_golden_candidates(rgb: np.ndarray) -> list[tuple[tuple[int, int], int]]:
    """Golden zombies on the zoomed-in world map (the zoom the user plays at).

    Each zombie has a grey level plate with dark digits below it and orange chests / gold
    coins right above the plate. Returns click points sorted by distance to the screen
    centre, where the camera rests after the previous kill.
    """
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, s, v = (hsv[..., i].astype(int) for i in range(3))
    plate = ((s < 40) & (v > 115)).astype(np.uint8)
    orange = (h >= 10) & (h <= 27) & (s > 140) & (v > 170)
    # Coins and chest sparkles touching the plate merge with it; a 3 x 3 opening cuts those
    # thin joins. Both masks are used so plates found before are still found. Player base
    # plates ("35") reach ~0.53 after the opening, so its plates need a closer "10" match.
    opened = cv2.morphologyEx(plate, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    boxes = []
    for mask, min_match in ((plate, 0.45), (opened, 0.60)):
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        boxes.extend((*(int(value) for value in stats[i]), min_match) for i in range(1, count))
    found = []
    used_badges = []
    for x, y, w, hh, area, min_match in boxes:
        if not (10 <= w <= 90 and 6 <= hh <= 40 and area >= 0.4 * w * hh):   # 10 px: widest normal zoom
            continue
        cx = x + w // 2
        if any(a <= cx <= c and b <= y <= d for a, b, c, d in MAP_HUD):
            continue
        if any(abs(cx - bx) <= 30 and abs(y - by) <= 30 for bx, by in used_badges):
            continue
        digits = (v[y:y + hh, x:x + w] < 45).mean()
        if not 0.06 <= digits <= 0.5:
            continue
        # Level badge must read like the hunted zombie level ("10"); player bases show "35".
        badge = cv2.resize(gray[y:y + hh, x:x + w], (ZOMBIE_PLATE.shape[1], ZOMBIE_PLATE.shape[0]))
        badge_score = float(cv2.matchTemplate(badge, ZOMBIE_PLATE, cv2.TM_CCOEFF_NORMED)[0, 0])
        if badge_score < min_match:
            continue
        reach = int(1.6 * w) + 10
        scale = golden_zombie_sprite_scale(rgb, orange, (cx, y), w, reach)
        if scale is None:
            continue
        point = (cx, y - int(reach * scale) // 2)
        # Larger search windows require a clear badge match to rule out nearby map objects.
        if scale > 1.0 and (badge_score < 0.60 or any(a <= cx <= c and b <= point[1] <= d for a, b, c, d in MAP_HUD)):
            continue
        found.append((point, w))
        used_badges.append((cx, y))
    return sorted(found, key=lambda item: (item[0][0] - 360) ** 2 + (item[0][1] - 640) ** 2)


def golden_zombie_sprite_scale(rgb: np.ndarray, orange: np.ndarray, badge: tuple[int, int],
                              plate_width: int, reach: int) -> float | None:
    x, badge_y = badge
    bottom = badge_y - reach // 2 + plate_width
    samples = []
    for scale in MAP_SPRITE_SCALES:
        radius = round(plate_width * scale)
        top = bottom - round((round(1.3 * plate_width) + plate_width) * scale)
        if top < 0 or x - radius < 0 or x + radius > rgb.shape[1]:
            break
        reach_y = round(reach * scale)
        reach_x = reach_y // 2 + 10
        above = orange[max(0, badge_y - reach_y):badge_y, max(0, x - reach_x):x + reach_x]
        if above.mean() <= 0.05:
            continue
        sprite = cv2.resize(rgb[top:bottom, x - radius:x + radius], (64, 74), interpolation=cv2.INTER_AREA)
        _, mine_score, _, (mine_x, mine_y) = cv2.minMaxLoc(cv2.matchTemplate(sprite, GOLD_MINE, cv2.TM_CCOEFF_NORMED))
        mine_center = mine_x + GOLD_MINE.shape[1] // 2
        if (mine_score >= 0.78 and abs(mine_center - sprite.shape[1] // 2) <= 9
                and mine_y + GOLD_MINE.shape[0] >= sprite.shape[0] - 9):
            return None
        samples.append((scale, sprite))
    for scale, sprite in samples:
        threshold = 0.62 if scale == 1.0 else 0.69
        if any(cv2.matchTemplate(sprite, face, cv2.TM_CCOEFF_NORMED).max() >= threshold for face in ZOMBIE_FACES):
            return scale
    return None


def map_golden_targets(rgb: np.ndarray) -> list[tuple[int, int]]:
    return [point for point, _ in map_golden_candidates(rgb)]


def map_zoom_width(rgb: np.ndarray) -> float | None:
    """Size of recognised zombie level plates, independent of desktop window size."""
    widths = [width for _, width in map_golden_candidates(rgb)]
    return float(np.median(widths)) if widths else None


def map_march_line_toward(rgb: np.ndarray, point: tuple[int, int]) -> bool:
    """On the zoomed-in map a march is a chain of white/green "v" chevrons that ends at its
    target. Dense chevrons merge into one long thin shape, so thin pixels (stroke <= ~8 px)
    are traced along rays from the zombie. True when a continuous chain points at it.
    Conservative on purpose: a zombie with any march heading to it is never attacked."""
    x, y = point
    x0, y0, x1, y1 = max(0, x - 180), max(0, y - 180), min(rgb.shape[1], x + 180), min(rgb.shape[0], y + 180)
    hsv = cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2HSV)
    h, s, v = (hsv[..., i].astype(int) for i in range(3))
    # white/grey, green or blue chevrons (user rule: any of these colours excludes the zombie)
    white = (s < 60) & (v > 165)
    green = (h >= 33) & (h <= 52) & (s > 80) & (v > 165)
    blue = (h >= 92) & (h <= 118) & (s > 80) & (v > 165)
    mask = (white | green | blue).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    thickness = cv2.distanceTransform(mask, cv2.DIST_L2, 3)
    widest = np.zeros(count)
    np.maximum.at(widest, labels.ravel(), thickness.ravel())
    thin = (widest <= 4.5) & (stats[:, 4] >= 3)          # strokes, not plates / rocks / roads
    thin[0] = False
    chain = cv2.dilate(thin[labels].astype(np.uint8), np.ones((9, 9), np.uint8))
    px, py = x - x0, y - y0
    radii = np.arange(20, 176, 4)
    for angle in np.deg2rad(np.arange(0, 360, 3)):
        xs = np.round(px + np.cos(angle) * radii).astype(int)
        ys = np.round(py + np.sin(angle) * radii).astype(int)
        inside = (xs >= 0) & (ys >= 0) & (xs < chain.shape[1]) & (ys < chain.shape[0])
        hits = np.zeros(len(radii), bool)
        hits[inside] = chain[ys[inside], xs[inside]] > 0
        # Runs of hits that tolerate gaps up to 20 px (sparse chevrons are ~25 px apart).
        idx = np.flatnonzero(hits)
        best = 0
        if len(idx):
            for run in np.split(idx, np.where(np.diff(idx) > 5)[0] + 1):
                if radii[run[0]] <= 160 and len(run) >= 4:
                    best = max(best, run[-1] - run[0] + 1)
        if best * 4 >= 64:                                 # >= 64 px of chain in one direction
            return True
    return False


def _rgb(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("RGB"))


def _template(path: Path, mode: str = "L") -> np.ndarray:
    return np.asarray(Image.open(path).convert(mode))


def _score(gray: np.ndarray, template: np.ndarray, box) -> tuple[float, tuple[int, int]]:
    x0, y0, x1, y1 = box
    result = cv2.matchTemplate(gray[y0:y1, x0:x1], template, cv2.TM_CCOEFF_NORMED)
    _, value, _, loc = cv2.minMaxLoc(result)
    return float(value), (x0 + loc[0] + template.shape[1] // 2, y0 + loc[1] + template.shape[0] // 2)


class HuntVision:
    def __init__(self):
        self.overview_base = _template(ASSETS / "overview_base.png")
        self.golden = cv2.cvtColor(_template(WORKFLOW / "overview_goldie.png", "RGB"), cv2.COLOR_RGB2BGR)
        self.map_search = _template(WORKFLOW / "map_search.png")
        self.target_title = _template(WORKFLOW / "target_title.png")
        self.queue_title = _template(WORKFLOW / "queue_title.png")
        self.returning_title = _template(WORKFLOW / "returning_title.png")
        self.outgoing_title = _template(ROOT / "assets" / "templates" / "successful_march.png")[60:75, 74:107]
        self.march_portraits = tuple(_template(ASSETS / f"march_portrait_{slot}.png", "RGB")
                                     for slot in range(1, 5))
        self.target_level = _template(ASSETS / "target_lv10.png")
        self.home_indicator = _template(ASSETS / "home_indicator.png")
        self.chooser_title = _template(ASSETS / "choose_target_title.png")
        self.chooser_zombie = _template(ASSETS / "choose_lv10_zombie.png")
        self.attack = _template(WORKFLOW / "attack_button.png")
        self.stamina = _template(WORKFLOW / "stamina_title.png")
        self.get_stamina = _template(WORKFLOW / "get_stamina_button.png")
        self.tile_menu = _template(ASSETS / "tile_teleport.png")
        self.player_profile_title = _template(ASSETS / "player_profile_title.png")
        self.player_profile_close = _template(ASSETS / "player_profile_close.png")
        self.teleport_panel = _template(ASSETS / "teleport_panel.png")
        self.help = _template(ASSETS / "help_button.png")
        self.easy_win_label = _template(ASSETS / "easy_win.png")
        self.window_title = _template(ASSETS / "stamina_window_title.png")
        self.claim = _template(ASSETS / "stamina_claim.png")
        self.use = _template(ASSETS / "stamina_use.png")
        self.row10 = _template(ASSETS / "stamina_row10.png")
        self.row50 = _template(ASSETS / "stamina_row50.png")

    def easy_win(self, image: Image.Image) -> bool:
        """The dispatch popup predicts an easy win (Golden Zombie vs our squad)."""
        return _score(np.asarray(image.convert("L")), self.easy_win_label, (200, 820, 520, 960))[0] >= 0.85

    def get_stamina_point(self, image: Image.Image) -> tuple[int, int] | None:
        value, point = _score(np.asarray(image.convert("L")), self.get_stamina, (100, 600, 620, 1200))
        return point if value >= 0.9 else None

    def stamina_window_open(self, image: Image.Image) -> bool:
        return _score(np.asarray(image.convert("L")), self.window_title, (150, 90, 570, 200))[0] >= 0.9

    def stamina_action(self, image: Image.Image) -> tuple[str, tuple[int, int]] | None:
        """Allowed refill in the order the user plays: free 75 claim, then 10-stamina items,
        then 50-stamina items. The 100-stamina diamond purchase (Buy) is never chosen.
        """
        if not self.stamina_window_open(image):
            return None
        gray = np.asarray(image.convert("L"))
        value, point = _score(gray, self.claim, (480, 340, 680, 440))
        if value >= 0.9:
            return "claim_free_75", point
        for name, label, box, label_box in (("use_10", self.row10, (480, 590, 680, 690), (150, 580, 340, 630)),
                                            ("use_50", self.row50, (480, 715, 680, 815), (150, 705, 340, 755))):
            label_ok = _score(gray, label, label_box)[0] >= 0.9
            value, point = _score(gray, self.use, box)
            if label_ok and value >= 0.9:
                # The user presses the blue "xN" button left of Use: it uses N items at once
                # (fills stamina). "Use" alone adds only one item.
                quick = (point[0] - 185, point[1])
                patch = cv2.cvtColor(_rgb(image)[quick[1] - 15:quick[1] + 15, quick[0] - 50:quick[0] + 50],
                                     cv2.COLOR_RGB2HSV)
                blue = ((patch[..., 0] >= 95) & (patch[..., 0] <= 110) & (patch[..., 1] > 150)).mean()
                return (name + "_multi", quick) if blue > 0.5 else (name, point)
        return None

    def help_point(self, image: Image.Image) -> tuple[int, int] | None:
        """Alliance help (handshake) button: one press helps all listed commanders."""
        value, point = _score(np.asarray(image.convert("L")), self.help, (400, 700, 720, 1100))
        return point if value >= 0.85 else None

    def teleport_mode(self, image: Image.Image) -> bool:
        gray = np.asarray(image.convert("L"))
        return _score(gray, self.teleport_panel, (100, 1080, 520, 1260))[0] >= 0.85

    def tile_menu_open(self, image: Image.Image) -> bool:
        gray = np.asarray(image.convert("L"))
        return _score(gray, self.tile_menu, (100, 400, 620, 900))[0] >= 0.85

    def player_profile_close_point(self, image: Image.Image) -> tuple[int, int] | None:
        gray = np.asarray(image.convert("L"))
        if _score(gray, self.player_profile_title, (12, 0, 315, 56))[0] < 0.9:
            return None
        score, point = _score(gray, self.player_profile_close, (645, 0, 720, 57))
        return point if score >= 0.9 else None

    def is_overview(self, image: Image.Image) -> bool:
        gray = np.asarray(image.convert("L"))
        return _score(gray, self.overview_base, (540, 1100, 720, 1280))[0] >= 0.85

    def is_map(self, image: Image.Image) -> bool:
        gray = np.asarray(image.convert("L"))
        return _score(gray, self.map_search, (0, 900, 140, 1080))[0] >= 0.85

    def returning_squads(self, image: Image.Image) -> dict[int, tuple[int, int]]:
        """Read the Returning label and identify the leader in each visible march row."""
        gray = np.asarray(image.convert("L"))
        queue = self._queue_position(gray)
        if queue is None:
            return {}
        shift, header_y = queue
        rgb = _rgb(image)
        squads = {}
        for offset in range(0, 4 * 79, 79):
            score, (_, y) = _score(gray, self.returning_title,
                                   (72 + shift, header_y + 29 + offset, 192 + shift, header_y + 62 + offset))
            if score < 0.9:
                continue
            slot = self._queue_slot(rgb[y + 3:y + 43, 23 + shift:67 + shift])
            if slot is not None:
                squads[slot] = (45 + shift, y + 23)
        return squads

    def outgoing_marches(self, image: Image.Image) -> dict[int, np.ndarray]:
        """Read visible Go# destinations using the exact portrait of each squad."""
        gray = np.asarray(image.convert("L"))
        queue = self._queue_position(gray)
        if queue is None:
            return {}
        shift, header_y = queue
        rgb = _rgb(image)
        marches = {}
        ambiguous_slots = set()
        for offset in range(0, 4 * 79, 79):
            y = header_y + 48 + offset
            score, _ = _score(gray, self.outgoing_title, (77 + shift, y - 11, 121 + shift, y + 9))
            if score < 0.80:
                continue
            slot = self._queue_slot(rgb[y + 3:y + 43, 23 + shift:67 + shift])
            # Keep the bright destination glyphs. The live countdown is on the next line.
            destination = gray[y - 11:y + 8, 107 + shift:211 + shift] >= 205
            if slot is not None and np.count_nonzero(destination) >= 100:
                if slot in marches:
                    del marches[slot]
                    ambiguous_slots.add(slot)
                elif slot not in ambiguous_slots:
                    marches[slot] = destination
        return marches

    def confirms_new_march(self, image: Image.Image, slot: int, before: np.ndarray | None) -> bool:
        after = self.outgoing_marches(image).get(slot)
        if after is None:
            return False
        # A changed destination gains and loses glyph pixels. A dimmed queue may only lose them.
        return before is None or (np.count_nonzero(after & ~before) >= 20
                                  and np.count_nonzero(before & ~after) >= 20)

    def _queue_position(self, gray: np.ndarray) -> tuple[int, int] | None:
        score, (header_x, header_y) = _score(gray, self.queue_title, (0, 210, 260, 300))
        shift = header_x - 105
        return (shift, header_y) if score >= 0.9 and shift >= -23 else None

    def _queue_slot(self, portrait: np.ndarray) -> int | None:
        scores = [float(cv2.matchTemplate(portrait, reference, cv2.TM_CCOEFF_NORMED)[0, 0])
                  for reference in self.march_portraits]
        best, second = sorted(range(4), key=scores.__getitem__, reverse=True)[:2]
        return best + 1 if scores[best] >= 0.8 and scores[best] - scores[second] >= 0.12 else None

    def golden_icons(self, image: Image.Image) -> list[tuple[int, int]]:
        bgr = cv2.cvtColor(_rgb(image), cv2.COLOR_RGB2BGR)
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        result = cv2.matchTemplate(bgr[90:1180], self.golden, cv2.TM_CCOEFF_NORMED)
        hits = []
        # 0.67: yellow trucks/crates score <= 0.64, golden skulls >= 0.69 (measured)
        for y, x in sorted(zip(*np.where(result > 0.67)), key=lambda p: -result[p]):
            y += 90
            patch = hsv[y + 5:y + 30, x + 5:x + 35]
            orange = ((patch[..., 0] >= 12) & (patch[..., 0] <= 24) & (patch[..., 1] > 120) & (patch[..., 2] > 170)).mean()
            red = (((patch[..., 0] <= 7) | (patch[..., 0] >= 170)) & (patch[..., 1] > 120)).mean()
            if orange > 0.35 and red < 0.1 and all(abs(x + 20 - a) > 25 or abs(y + 21 - b) > 25 for a, b in hits):
                hits.append((int(x) + 20, int(y) + 21))
        # Prefer icons nearest the screen centre (shortest march).
        return sorted(hits, key=lambda p: (p[0] - 360) ** 2 + (p[1] - 640) ** 2)

    def free_golden_icons(self, image: Image.Image) -> tuple[list[tuple[int, int]], int]:
        """Golden icons without a march line heading to them, and how many were skipped."""
        rgb = _rgb(image)
        icons = self.golden_icons(image)
        free = [p for p in icons if not march_line_toward(rgb, p)]
        return free, len(icons) - len(free)

    def home_point(self, image: Image.Image) -> tuple[int, int] | None:
        """House arrow with the distance to the base (world map, not the city "BASE" button)."""
        value, point = _score(np.asarray(image.convert("L")), self.home_indicator, (0, 60, 720, 1180))
        return point if value >= 0.85 else None

    def chooser_open(self, image: Image.Image) -> bool:
        """"Choose a target" list: a tile holds several things (e.g. a player base and a zombie)."""
        return _score(np.asarray(image.convert("L")), self.chooser_title, (100, 300, 620, 900))[0] >= 0.85

    def chooser_zombie_point(self, image: Image.Image) -> tuple[int, int] | None:
        """Row "Lv.10 Invading Zombies" in the chooser. Player rows are never returned."""
        if not self.chooser_open(image):
            return None
        value, point = _score(np.asarray(image.convert("L")), self.chooser_zombie, (100, 300, 680, 1100))
        return point if value >= 0.9 else None

    def target_open(self, image: Image.Image) -> bool:
        """An "Invading Zombies" target info popup is open (any level)."""
        gray = np.asarray(image.convert("L"))
        return _score(gray, self.target_title, (100, 200, 620, 450))[0] >= 0.9

    def target_level_ok(self, image: Image.Image) -> bool:
        """The popup title row reads "Lv.10" – the Golden Zombie level the user hunts."""
        gray = np.asarray(image.convert("L"))
        value, (cx, cy) = _score(gray, self.target_title, (100, 200, 620, 450))
        if value < 0.9:
            return False
        x, y = cx - self.target_title.shape[1] // 2, cy - self.target_title.shape[0] // 2
        box = gray[max(0, y - 60):y, max(0, x - 10):x + 120]
        return box.size > 0 and float(cv2.matchTemplate(box, self.target_level, cv2.TM_CCOEFF_NORMED).max()) >= 0.85

    def target_attack_point(self, image: Image.Image) -> tuple[int, int] | None:
        """Attack button of a Lv.10 Invading Zombies (Golden Zombie) popup; None for anything else."""
        if not self.target_level_ok(image):
            return None
        gray = np.asarray(image.convert("L"))
        value, point = _score(gray, self.attack, (200, 800, 520, 1100))
        return point if value >= 0.9 else None

    def stamina_blocked(self, image: Image.Image) -> bool:
        gray = np.asarray(image.convert("L"))
        return (_score(gray, self.stamina, (90, 70, 620, 240))[0] >= 0.9
                or _score(gray, self.get_stamina, (100, 600, 620, 1200))[0] >= 0.9)


def choose_attack_squad(image: Image.Image, last_used: dict[int, float] | None = None,
                        fill_unused: bool = False, *, preferred_slot: int | None = None,
                        eligible_slots: frozenset[int] | None = None) -> tuple[str, dict | None]:
    """'march' with the selected squad, 'select' another squad, or 'wait'.

    Keep a selected returning squad moving directly to the next nearby target.
    Eligible slots reflect the current hunt priority. Usage history breaks ties.
    """
    if not dispatch_open(image):
        return "wait", None
    squads = squad_bar(image)
    preferred = [s for s in squads if s["state"] == "returning"] + [s for s in squads if s["state"] == "idle"]
    if eligible_slots is not None:
        preferred = [s for s in preferred if s["slot"] in eligible_slots]
    if not preferred:
        return "wait", None
    selected = [s for s in squads if s["selected"]]
    if len(selected) != 1:
        return "wait", None
    if preferred_slot is not None:
        chosen = next((s for s in preferred if s["slot"] == preferred_slot and s["state"] == "returning"), None)
        if chosen is None:
            return "wait", None
        return ("march" if chosen["selected"] else "select"), chosen
    history = last_used or {}
    unused = [s for s in preferred if s["state"] == "idle" and s["slot"] not in history]
    returning = [s for s in preferred if s["state"] == "returning"]
    pool = returning or (unused if fill_unused and unused else preferred)
    chosen = next((s for s in pool if s["slot"] == selected[0]["slot"]), None)
    if chosen is not None:
        return "march", chosen
    chosen = min(pool, key=lambda s: (history.get(s["slot"], float("-inf")), s["slot"]))
    return "select", chosen
