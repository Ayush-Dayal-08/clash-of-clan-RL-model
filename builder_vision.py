"""
builder_vision.py — Vision Scanner for Clash of Clans Builder & Upgrade Menus
==============================================================================
Provides high-speed, zero-dependency OpenCV/NumPy extraction for:
1. Active Village Detection (Home Village vs. Builder Base).
2. Automated Boat Travel & Village Switching (Alert -> Boat Click -> Cloud Wait).
3. Active Builder Status: reads ongoing upgrades, remaining times, and apprentice/goblin badges.
4. Available Upgrades List: scrolls the Builder Menu, extracting building names, costs, and upgrade times.
"""

import os
import json
import re
import time
import math
import cv2
import numpy as np
import string
from PIL import ImageFont, Image, ImageDraw
from typing import Dict, List, Tuple, Optional, Any
from rapidfuzz import process, fuzz

from anomaly_detector import get_bluestacks_rect, find_bluestacks_window
from resource_tracker import capture_screen_rect, _structural_tiebreak, _DIGIT_BITSTRINGS, DIGIT_TEMPLATES
from input_sender import send_click
from human_mouse import drag_with_curve

# Directory for templates
TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")

# Master Dictionaries of Clash of Clans Buildings by Village (Updated Late 2026 / TH17 Era)
HOME_VILLAGE_BUILDINGS = [
    # Core Defenses & Merged Towers
    "Town Hall", "Clan Castle", "Inferno Artillery", "Eagle Artillery", "Scattershot", "Monolith",
    "Spell Tower", "Multi-Archer Tower", "Ricochet Cannon", "Multi-Gear Tower", "Firespitter",
    "Inferno Tower", "X-Bow", "Air Defense", "Wizard Tower", "Hidden Tesla",
    "Bomb Tower", "Mortar", "Cannon", "Archer Tower", "Air Sweeper", "Giga Tesla",
    "Giga Inferno",
    # Resources & Army Buildings
    "Gold Mine", "Elixir Collector", "Dark Elixir Drill",
    "Gold Storage", "Elixir Storage", "Dark Elixir Storage",
    "Builder's Hut", "Army Camp", "Barracks", "Dark Barracks",
    "Laboratory", "Spell Factory", "Dark Spell Factory", "Workshop",
    "Pet House", "Blacksmith", "Hero Hall", "Helper Hut",
    # Heroes
    "Barbarian King", "Archer Queen", "Grand Warden", "Royal Champion", "Minion Prince",
    # Traps & Walls
    "Wall", "Giga Bomb", "Bomb", "Giant Bomb", "Spring Trap", "Air Bomb", "Seeking Air Mine", "Skeleton Trap", "Tornado Trap"
]

BUILDER_BASE_BUILDINGS = [
    # Builder Base Defenses & Core
    "Builder Hall", "Crusher", "Multi Mortar", "Roaster", "Giant Cannon",
    "Mega Tesla", "Lava Launcher", "Double Cannon", "Firecrackers", "Guard Post",
    "Air Bombs", "Hidden Tesla", "Archer Tower", "Cannon", "O.T.T.O's Outpost", "B.O.B Control", "X-Bow",
    # Builder Base Resources & Army
    "Gem Mine", "Clock Tower", "Healing Hut", "Star Laboratory", "Battle Machine", "Battle Copter",
    "Builder Barracks", "Reinforcement Camp", "Army Camp", "Gold Mine", "Elixir Collector",
    "Gold Storage", "Elixir Storage",
    # Traps & Walls
    "Wall", "Push Trap", "Mega Mine", "Mine", "Spring Trap"
]

COC_BUILDINGS = list(dict.fromkeys(HOME_VILLAGE_BUILDINGS + BUILDER_BASE_BUILDINGS))

HOME_VILLAGE_TROOPS = [
    # Elixir Troops
    "Barbarian", "Archer", "Giant", "Goblin", "Wall Breaker", "Balloon", "Wizard",
    "Healer", "Dragon", "P.E.K.K.A", "Baby Dragon", "Miner", "Electro Dragon",
    "Yeti", "Dragon Rider", "Electro Titan", "Root Rider", "Thrower", "Meteor Golem",
    # Dark Elixir Troops
    "Minion", "Hog Rider", "Valkyrie", "Golem", "Witch", "Lava Hound", "Bowler", "Ice Golem",
    "Headhunter", "Apprentice Warden", "Druid",
    # Elixir Spells
    "Lightning Spell", "Healing Spell", "Rage Spell", "Jump Spell", "Freeze Spell",
    "Clone Spell", "Invisibility Spell", "Recall Spell", "Revive Spell", "Totem Spell",
    # Dark Elixir Spells
    "Poison Spell", "Earthquake Spell", "Haste Spell", "Skeleton Spell", "Bat Spell",
    "Overgrowth Spell", "Angry Spell", "Ice Block Spell",
    # Siege Machines
    "Wall Wrecker", "Battle Blimp", "Stone Slammer", "Siege Barracks", "Log Launcher",
    "Flame Flinger", "Battle Drill", "Troop Launcher", "Siege Trebuchet", "Sky Wagon"
]

HERO_PETS = [
    "L.A.S.S.I", "Electro Owl", "Mighty Yak", "Unicorn", "Frosty", "Diggy",
    "Poison Lizard", "Phoenix", "Spirit Fox", "Angry Jelly", "Sneezy", "Greedy Raven"
]

ALL_UPGRADE_UNITS = list(dict.fromkeys(COC_BUILDINGS + HOME_VILLAGE_TROOPS + HERO_PETS))

def _build_letter_templates() -> Dict[str, np.ndarray]:
    """Generates letter templates using Windows Arial Black or fallback font."""
    glyphs = {}
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/ariblk.ttf", 12)
    except Exception:
        font = ImageFont.load_default()

    for ch in string.ascii_letters + "'-":
        im = Image.new("L", (28, 28), color=0)
        d = ImageDraw.Draw(im)
        d.text((3, 3), ch, font=font, fill=255)
        bb = im.getbbox()
        if bb:
            glyphs[ch] = np.array(im.crop(bb))
    return glyphs

LETTER_TEMPLATES = _build_letter_templates()

# Exact Clash of Clans Supercell-Magic font glyph bitstrings extracted from game ground truth
_COC_LETTER_BITSTRINGS = {
    "T": [
        "111111",
        "111111",
        "001100",
        "001100",
        "001100",
        "001100",
        "001100",
        "001100",
    ],
    "o": [
        "0001100",
        "0111111",
        "1110011",
        "1110011",
        "1110011",
        "1110111",
        "0111110",
    ],
    "w": [
        "010011001",
        "111011001",
        "111011101",
        "111111111",
        "011111111",
        "011100111",
        "011100110",
    ],
    "n": [
        "0010000",
        "1111001",
        "1111001",
        "1111111",
        "1111111",
        "1100111",
        "0100011",
    ],
    "H": [
        "0000001",
        "0110011",
        "1110011",
        "1110111",
        "1111111",
        "1111111",
        "1110011",
        "1110011",
        "0110011",
    ],
    "a": [
        "011110",
        "111111",
        "000111",
        "111111",
        "110011",
        "110011",
        "111111",
    ],
    "l": [
        "111",
        "111",
        "111",
        "111",
        "111",
        "111",
        "111",
        "010",
    ],
    "B": [
        "000011110000",
        "111111111110",
        "111111111110",
        "011110011110",
        "011110011110",
        "011110011100",
        "011111111100",
        "011111111110",
        "011110001111",
        "011100001111",
        "011110001111",
        "011111111111",
        "011111111110",
        "001110000000",
    ],
    "r": [
        "111110",
        "111111",
        "110011",
        "110011",
        "111111",
        "110111",
        "110011",
    ],
    "c": [
        "00011",
        "11111",
        "11000",
        "11000",
        "11000",
        "11100",
        "01111",
    ],
    "k": [
        "011000",
        "111000",
        "110011",
        "111111",
        "111110",
        "111110",
        "111011",
        "110011",
    ],
    "s": [
        "000111",
        "011110",
        "011000",
        "111100",
        "000111",
        "000111",
        "011110",
    ],
    "D": [
        "11111110",
        "11111111",
        "11100111",
        "11100111",
        "11100111",
        "11100111",
        "11100111",
        "11111110",
        "01111100",
    ],
    "E": [
        "111111",
        "111100",
        "011000",
        "011100",
        "011110",
        "011000",
        "011100",
        "011111",
    ],
    "x": [
        "110011",
        "011110",
        "011110",
        "011110",
        "011110",
        "110011",
        "100000",
    ],
    "i": [
        "11",
        "11",
        "11",
        "01",
        "01",
    ],
    "S": [
        "001111",
        "011111",
        "111000",
        "111000",
        "111111",
        "000111",
        "000111",
        "011110",
        "010000",
    ],
    "t": [
        "00100",
        "01110",
        "01111",
        "11111",
        "01100",
        "01100",
        "01100",
        "01100",
    ],
    "g": [
        "0111111",
        "1110111",
        "1110111",
        "1110111",
        "1111111",
        "0000110",
        "0000110",
        "0111100",
    ],
    "e": [
        "011111",
        "111011",
        "110011",
        "111111",
        "111000",
        "111110",
    ],
    "W": [
        "1100110001",
        "1100111011",
        "1100111011",
        "1111111111",
        "1111111111",
        "0111011111",
        "0111001110",
        "0111001110",
    ],
    "z": [
        "01111",
        "00011",
        "00110",
        "01110",
        "01100",
        "11111",
    ],
    "d": [
        "0000110",
        "0000111",
        "0000110",
        "0111111",
        "1100111",
        "1100110",
        "1100110",
        "1111110",
    ],
    "M": [
        "000000111",
        "111001111",
        "111101111",
        "111111111",
        "111111111",
        "111111011",
        "110110011",
        "100110011",
        "100000011",
    ],
    "A": [
        "01111100",
        "01111110",
        "01101110",
        "01100110",
        "11101110",
        "11111111",
        "11000111",
        "10000010",
    ],
    "p": [
        "111110",
        "110111",
        "110011",
        "110011",
        "111110",
        "111100",
        "110000",
        "100000",
    ],
    "h": [
        "110011",
        "110011",
        "110011",
        "111111",
        "110011",
        "110011",
        "110011",
    ],
    "P": [
        "000111111000",
        "111111111100",
        "111111111110",
        "111111111110",
        "011100011110",
        "011100011111",
        "111100011111",
        "111111111110",
        "111111111100",
        "111111111000",
        "111100000000",
        "111100000000",
        "111100000000",
        "011000000000",
    ],
    "u": [
        "1110001111",
        "1110001111",
        "1110001111",
        "1110001111",
        "1110001111",
        "1110001111",
        "1110001111",
        "1111111110",
        "0111111110",
    ],
    "G": [
        "00011111100",
        "01111111110",
        "01111110000",
        "11110000000",
        "11110000000",
        "11100011110",
        "11100011110",
        "11100001110",
        "11100000111",
        "11111001111",
        "11111111111",
        "00111111111",
        "00000000111",
    ],
    "b": [
        "1110000000",
        "1110000000",
        "1110000000",
        "1110000000",
        "1111111100",
        "1111111110",
        "1110001111",
        "1110001110",
        "1110001110",
        "1110001110",
        "1110011110",
        "1111111100",
    ],
    "m": [
        "0011000011110",
        "1111100011110",
        "1111100111111",
        "1111100111110",
        "1111111111110",
        "1111111111111",
        "1100111101111",
        "1100111000111",
        "1100011000111",
        "1100010000111",
    ],
    "Q": [
        "001111111110",
        "011111111110",
        "011111111111",
        "111110001111",
        "111110001111",
        "111110001111",
        "111110001111",
        "111110001111",
        "011110111111",
        "011110111111",
        "011111111110",
        "001111111110",
        "000000001110",
    ],
    "F": [
        "011111111",
        "111111111",
        "111111110",
        "111100000",
        "111100000",
        "111110000",
        "111111110",
        "111111110",
        "111100000",
        "111100000",
        "111100000",
        "111100000",
        "111100000",
    ],
    "J": [
        "000001111",
        "000001111",
        "000001111",
        "000001111",
        "000001111",
        "000001111",
        "000001111",
        "000001111",
        "000001111",
        "000001111",
        "000111111",
        "111111111",
        "111111100",
    ],
    "y": [
        "010000011",
        "111000111",
        "111100111",
        "011101110",
        "011111100",
        "001111100",
        "001111000",
        "001111000",
        "001111000",
        "001111000",
    ],
    "O": [
        "001111111100",
        "011111111110",
        "111111111110",
        "111100001111",
        "111100001111",
        "111100001111",
        "111100001111",
        "111100001111",
        "111100001111",
        "111110111111",
        "111111111110",
        "011111111100",
    ],
    "I": [
        "1110",
        "1110",
        "1110",
        "1111",
        "1110",
        "1110",
        "1110",
        "1110",
        "1110",
        "1110",
        "1110",
        "1110",
    ],
    "L": [
        "11110000",
        "11110000",
        "11110000",
        "11110000",
        "11110000",
        "11110000",
        "11110000",
        "11110000",
        "11110000",
        "11111111",
        "11111111",
        "11111111",
    ],
    "U": [
        "11110001111",
        "11110001111",
        "11100001111",
        "11110001111",
        "11100001111",
        "11110001111",
        "11110001111",
        "11110001111",
        "11111111111",
        "01111111110",
        "01111111100",
    ],
    "R": [
        "11111111100",
        "11111111110",
        "11111111111",
        "01110001111",
        "01110001111",
        "01110001111",
        "11111111111",
        "01111111110",
        "01111111110",
        "01111011110",
        "01110011111",
        "01110001111",
        "01100000000",
    ],
}

COC_LETTER_TEMPLATES = {
    _k: np.array([[255 if _c == "1" else 0 for _c in _r] for _r in _rows], dtype=np.uint8)
    for _k, _rows in _COC_LETTER_BITSTRINGS.items()
}

# Character bitstrings for time units: 'd', 'h', 'm', 's'
_UNIT_TEMPLATES = {
    "d": [
        "00000011",
        "00000011",
        "00000011",
        "00111111",
        "01100011",
        "11100011",
        "11100011",
        "11100011",
        "01111111",
        "00111111",
    ],
    "h": [
        "011000111",
        "011000111",
        "111000111",
        "111111111",
        "111111111",
        "011000110",
        "011000110",
        "011000110",
    ],
    "m": [
        "11110011110",
        "11110011110",
        "11110111110",
        "11111111111",
        "11111111111",
        "11011100111",
        "10011100111",
        "10001000111",
    ],
    "s": [
        "0111110",
        "1110011",
        "1100000",
        "0111100",
        "0001110",
        "0000011",
        "1100011",
        "0111110",
    ]
}

def _make_unit_template(rows: list) -> np.ndarray:
    h = len(rows)
    w = max(len(r) for r in rows)
    arr = np.zeros((h, w), dtype=np.uint8)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == "1":
                arr[y, x] = 255
    return arr

UNIT_TEMPLATES = {k: _make_unit_template(v) for k, v in _UNIT_TEMPLATES.items()}


class BuilderVisionScanner:
    """
    Vision scanner for analyzing Clash of Clans Builder Menus and Ongoing Upgrades.
    Works seamlessly across both Home Village and Builder Base.
    """

    def __init__(self, logger=None):
        self.logger = logger or print

    def _log(self, msg: str):
        try:
            self.logger(msg)
        except Exception:
            pass

    def _get_window_rect(self) -> Optional[dict]:
        rect = get_bluestacks_rect()
        if not rect:
            return None
        if isinstance(rect, dict):
            return rect
        return {"x": rect[0], "y": rect[1], "w": rect[2], "h": rect[3]}

    # ═══════════════════════════════════════════════════════════════════
    #  1. VILLAGE MODE DETECTION & AUTO-TRAVEL
    # ═══════════════════════════════════════════════════════════════════

    def detect_current_village(self, screen: Optional[np.ndarray] = None) -> str:
        """
        Detects whether the game is currently showing Home Village or Builder Base.
        Robust indicators:
        - Terrain / Sky HSV: Home Village is sunny green grass (Hue 35-75), Builder Base is night-time slate/blue (Hue 95-135).
        - Resource bars: Home Village has 3 bars (Gold, Elixir, Dark Elixir), Builder Base has 2 bars.
        - Dark Elixir presence (oil drop icon at top-right).
        """
        r = self._get_window_rect()
        if not r:
            return "home"

        if screen is None:
            screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if screen is None or screen.size == 0:
            return "home"

        # 1. Terrain & Ambient Lighting HSV Check
        hsv_full = cv2.cvtColor(screen, cv2.COLOR_BGR2HSV)
        green_pixels = int(np.sum((hsv_full[:, :, 0] >= 35) & (hsv_full[:, :, 0] <= 75) & (hsv_full[:, :, 1] >= 50) & (hsv_full[:, :, 2] >= 50)))
        night_pixels = int(np.sum((hsv_full[:, :, 0] >= 95) & (hsv_full[:, :, 0] <= 135) & (hsv_full[:, :, 1] >= 40)))

        # Direct terrain domination
        if night_pixels > 30000 and night_pixels > green_pixels * 2.0:
            return "builder"
        if green_pixels > 30000 and green_pixels > night_pixels * 2.0:
            return "home"

        # 2. Top-right Resource Bar Analysis
        rx1, rx2 = int(r["w"] * 0.65), int(r["w"] * 0.98)
        ry1, ry2 = int(r["h"] * 0.01), int(r["h"] * 0.35)
        top_right = screen[ry1:ry2, rx1:rx2]

        hsv_tr = cv2.cvtColor(top_right, cv2.COLOR_BGR2HSV)
        dark_mask = cv2.inRange(hsv_tr, np.array([0, 0, 15]), np.array([180, 255, 65]))
        dark_pixels = int(np.sum(dark_mask > 0))

        gray = cv2.cvtColor(top_right, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 50, 150)
        edge_y_sum = np.sum(edges, axis=1)
        peaks = [y for y in range(len(edge_y_sum)) if edge_y_sum[y] > 5000]

        if len(peaks) >= 3 and max(peaks) > int(r["h"] * 0.16) and 60 <= dark_pixels <= 15000:
            return "home"
        elif len(peaks) > 0 and max(peaks) <= int(r["h"] * 0.18):
            return "builder"

        return "home" if green_pixels >= night_pixels else "builder"

    def travel_via_boat(self, target_village: str) -> bool:
        """
        Executes boat travel between Home Village and Builder Base:
        1. Checks current village.
        2. Clicks the Boat on shore (calibrated coordinates).
        3. Waits for cloud transition.
        4. Confirms destination village reached.
        """
        r = self._get_window_rect()
        if not r:
            self._log("❌ Cannot travel: BlueStacks window not found.")
            return False

        current = self.detect_current_village()
        if current == target_village:
            self._log(f"✅ Already in {target_village.replace('_', ' ').title()}! No boat travel required.")
            return True

        curr_name = "Home Village" if current == "home" else "Builder Base"
        target_name = "Home Village" if target_village == "home" else "Builder Base"
        self._log(f"⛵ [Boat Travel] Traveling from {curr_name} to {target_name}...")

        # Calibrated boat locations:
        # In Home Village, the Boat is situated on the left/lower-left shore (~x: 0.18, y: 0.72)
        # In Builder Base, the Boat is situated on the right shore (~x: 0.85, y: 0.70)
        if current == "home":
            boat_x = int(r["x"] + r["w"] * 0.18)
            boat_y = int(r["y"] + r["h"] * 0.72)
        else:
            boat_x = int(r["x"] + r["w"] * 0.85)
            boat_y = int(r["y"] + r["h"] * 0.70)

        # Click the boat
        send_click(boat_x, boat_y)
        time.sleep(1.2)

        # Wait for clouds / transition animation (up to 4.5s)
        start_wait = time.time()
        while time.time() - start_wait < 4.5:
            time.sleep(0.6)
            new_mode = self.detect_current_village()
            if new_mode == target_village:
                self._log(f"⚓ Arrival confirmed! Now in {target_name}.")
                return True

        self._log(f"⚠️ Transition complete, checking status in {target_name}...")
        return self.detect_current_village() == target_village

    # ═══════════════════════════════════════════════════════════════════
    #  2. ACTIVE BUILDERS STATUS EXTRACTION (/builder_status)
    # ═══════════════════════════════════════════════════════════════════

    def parse_builder_row(self, row_bgr: np.ndarray, village: Optional[str] = None) -> Dict[str, Any]:
        """
        Parses a single active builder row (as shown in user screenshot):
        - Building Name (e.g. "Builder's Hut", "Gold Storage", "Wizard Tower" in HV,
          "Crusher", "Roaster", "Multi Mortar", "Mega Tesla" in BB)
        - Remaining Time (e.g. "9h 40m", "11h 5m", "1d 13h", "2d 9h", "5d")
        - Special builder badge (Apprentice Builder, Goblin) - Home Village only!
        """
        h, w = row_bgr.shape[:2]
        gray = cv2.cvtColor(row_bgr, cv2.COLOR_BGR2GRAY)

        # Threshold bright text pixels
        _, thresh = cv2.threshold(gray, 190, 255, cv2.THRESH_BINARY)
        cnts, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes = [cv2.boundingRect(c) for c in cnts if cv2.boundingRect(c)[3] >= 7]
        boxes.sort(key=lambda b: b[0])

        # Partition into Left (Building Name), Center (Apprentice badge), Right (Time)
        # Exclude the building icon at x < 0.04, ensure box ends before w * 0.58, and filter by character size
        name_boxes = [
            b for b in boxes 
            if int(w * 0.04) <= b[0] 
            and (b[0] + b[2]) <= int(w * 0.58)
            and b[1] >= 8
            and b[2] <= 32
            and b[3] <= 32
        ]
        time_boxes = [b for b in boxes if b[0] >= int(w * 0.65)]

        # Check for Apprentice / Goblin Builder badge in center region (Home Village only!)
        has_apprentice = False
        is_bb = (village == "builder")
        if not is_bb:
            app_path = os.path.join(TEMPLATES_DIR, "icon_apprentice.png")
            if os.path.exists(app_path):
                tmpl_app = cv2.imread(app_path)
                if tmpl_app is not None and row_bgr.shape[0] >= tmpl_app.shape[0] and row_bgr.shape[1] >= tmpl_app.shape[1]:
                    search_app = row_bgr[:, int(w * 0.55):int(w * 0.85)]
                    if search_app.shape[0] >= tmpl_app.shape[0] and search_app.shape[1] >= tmpl_app.shape[1]:
                        res_app = cv2.matchTemplate(search_app, tmpl_app, cv2.TM_CCOEFF_NORMED)
                        _, max_v, _, _ = cv2.minMaxLoc(res_app)
                        if max_v >= 0.55:
                            has_apprentice = True
            if not has_apprentice and not os.path.exists(os.path.join(TEMPLATES_DIR, "icon_apprentice.png")):
                center_crop = row_bgr[5:row_bgr.shape[0]-5, int(w * 0.67):int(w * 0.77)]
                if center_crop.size > 0:
                    hsv_c = cv2.cvtColor(center_crop, cv2.COLOR_BGR2HSV)
                    yellow_mask = cv2.inRange(hsv_c, np.array([14, 100, 140]), np.array([38, 255, 255]))
                    if np.sum(yellow_mask > 0) > 60:
                        has_apprentice = True

        # Extract Time string from right-hand side
        time_str = self._extract_time_string(row_bgr[:, int(w * 0.65):])

        # Match Building Name against known list of buildings with village prioritization
        name_crop = row_bgr[:, :int(w * 0.60)]
        detected_name = self._match_building_name(name_crop, name_boxes, village=village)

        return {
            "building": detected_name,
            "time_remaining": time_str,
            "has_apprentice": has_apprentice,
            "village": "builder" if is_bb else ("home" if village == "home" else "auto"),
            "raw_row_height": h,
        }

    def parse_time_grammar(self, raw_tokens: list) -> str:
        """
        Parses and validates time tokens using descending time units (d -> h -> m -> s).
        Eliminates reversed orders (e.g. 10m 0h), out-of-range units, and solitary letters.
        """
        s = "".join(raw_tokens).lower()
        matches = re.findall(r"(\d+)\s*([dhms])", s)
        if not matches:
            return "N/A"
        unit_order = {"d": 4, "h": 3, "m": 2, "s": 1}
        valid_pairs = []
        last_order = 5
        for val_str, u in matches:
            val = int(val_str)
            curr_order = unit_order.get(u, 0)
            if curr_order >= last_order:
                continue
            if u == "d" and val > 30:
                continue
            if u == "h" and (val > 48 or (last_order == 4 and val > 23)):
                continue
            if u == "m" and val > 59:
                continue
            if u == "s" and val > 59:
                continue
            valid_pairs.append(f"{val}{u}")
            last_order = curr_order
        # CoC countdown timers display at most 2 units (e.g. '2d 1h', '9h 40m', '5d', '15s')
        valid_pairs = valid_pairs[:2]
        return " ".join(valid_pairs) if valid_pairs else "N/A"

    def _extract_time_string(self, time_crop: np.ndarray, is_ongoing: bool = True) -> str:
        """
        Extracts countdown timer string (e.g. '9h 40m', '1d 13h', '5d', '2h 33m') using grammar-driven parser.
        is_ongoing: True for active ongoing builder timers (default 'Upgrading'), False for available cards (default 'N/A').
        """
        default_fallback = "Upgrading" if is_ongoing else "N/A"
        if time_crop is None or time_crop.size == 0:
            return "Ready" if not is_ongoing else "Upgrading"

        h, w = time_crop.shape[:2]
        gray = cv2.cvtColor(time_crop, cv2.COLOR_BGR2GRAY)
        # Using threshold 210 isolates text from light-gray card gradient
        _, thresh = cv2.threshold(gray, 210, 255, cv2.THRESH_BINARY)
        cnts, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes = [
            cv2.boundingRect(c) for c in cnts 
            if 7 <= cv2.boundingRect(c)[3] <= 20 
            and cv2.boundingRect(c)[2] >= 2 
        ]
        # Exclude clock icon area at far right
        boxes = [b for b in boxes if b[0] < w - 20]
        if not boxes:
            return default_fallback

        med_y = np.median([b[1] for b in boxes])
        boxes = [b for b in boxes if abs(b[1] - med_y) <= 5]
        boxes.sort(key=lambda b: b[0])

        if not boxes:
            return default_fallback

        # Prune left stray icon edges (e.g. Apprentice head or arrow tips) if separated by gap > 16px
        valid_boxes = []
        for b in reversed(boxes):
            if not valid_boxes or (valid_boxes[0][0] - (b[0] + b[2]) <= 16):
                valid_boxes.insert(0, b)
            else:
                break

        tokens = []
        for i, (bx, by, bw, bh) in enumerate(valid_boxes):
            patch = thresh[by:by+bh, bx:bx+bw]
            if patch.shape != (bh, bw) or patch.size == 0:
                continue
            is_thin = (bw <= 4 or bw / float(bh) < 0.48)

            u_sc = {u: float(np.sum((patch > 0) == (cv2.resize(tmpl, (bw, bh)) > 0)) / (bw*bh)) for u, tmpl in UNIT_TEMPLATES.items()}
            best_u = max(u_sc, key=u_sc.get)

            d_sc = {d: float(np.sum((patch > 0) == (cv2.resize(tmpl, (bw, bh)) > 0)) / (bw*bh)) for d, tmpl in DIGIT_TEMPLATES.items() if d != "1"}
            best_d = "1" if is_thin else max(d_sc, key=d_sc.get)
            d_val = 0.95 if is_thin else d_sc[best_d]

            must_be_unit = (i == len(valid_boxes) - 1) or (len(tokens) >= 2 and tokens[-1] not in ("d", "h", "m", "s") and tokens[-2] not in ("d", "h", "m", "s"))
            can_be_unit = must_be_unit or (len(tokens) > 0 and tokens[-1] not in ("d", "h", "m", "s"))
            is_unit = must_be_unit or (can_be_unit and (u_sc[best_u] >= d_val - 0.03 or (bw >= 11 and best_u == "m")))

            if is_unit:
                tokens.append(best_u)
            else:
                tokens.append(best_d)

        parsed_grammar = self.parse_time_grammar(tokens)
        if parsed_grammar != "N/A":
            return parsed_grammar

        return default_fallback

    def _classify_char(self, patch: np.ndarray) -> Optional[str]:
        """Classifies a digit (0-9) or time unit letter (d, h, m, s)."""
        h, w = patch.shape
        if h < 5 or w < 2:
            return None

        if w <= 5 or w / float(h) < 0.52:
            return "1"

        best_char = None
        best_score = 0.0

        for unit, tmpl in UNIT_TEMPLATES.items():
            resized_tmpl = cv2.resize(tmpl, (w, h), interpolation=cv2.INTER_AREA)
            match_score = float(np.sum((patch > 0) == (resized_tmpl > 0)) / (h * w))
            if match_score > best_score and match_score > 0.68:
                best_score = match_score
                best_char = unit

        for digit, d_tmpl in DIGIT_TEMPLATES.items():
            if digit == "1":
                continue
            resized_dtmpl = cv2.resize(d_tmpl, (w, h), interpolation=cv2.INTER_AREA)
            match_score = float(np.sum((patch > 0) == (resized_dtmpl > 0)) / (h * w))
            if match_score > best_score and match_score > 0.68:
                best_score = match_score
                best_char = digit

        return best_char

    def _match_building_name(self, name_crop: np.ndarray, boxes: list, village: Optional[str] = None, vocabulary: Optional[List[str]] = None) -> str:
        """
        Identifies the building name using RapidFuzz against the CoC master dictionary.
        Supports village context ("home", "builder", or auto) for maximum accuracy.
        """
        if not boxes:
            return "Building Upgrade"

        gray_p = cv2.cvtColor(name_crop, cv2.COLOR_BGR2GRAY) if len(name_crop.shape) == 3 else name_crop
        _, thresh = cv2.threshold(gray_p, 190, 255, cv2.THRESH_BINARY)

        chars = []
        for bx, by, bw, bh in sorted(boxes, key=lambda b: b[0]):
            if bw <= 4 or bw / float(bh) < 0.40:
                chars.append("i")
                continue
            if bw > 32 or bh > 32 or bw <= 0 or bh <= 0:
                continue

            patch = thresh[by:by+bh, bx:bx+bw]
            if patch.shape != (bh, bw) or patch.size == 0:
                continue

            best_c = "?"
            best_sc = -1.0
            p_bin = patch > 128

            # 1. Match against CoC game font glyphs using IoU (scale-invariant aspect ratio)
            for ch, tmpl in COC_LETTER_TEMPLATES.items():
                th, tw = tmpl.shape
                if abs((bw / float(bh)) - (tw / float(th))) > 0.45:
                    continue
                resized = cv2.resize(tmpl, (bw, bh), interpolation=cv2.INTER_AREA) > 128
                inter = np.sum(p_bin & resized)
                union = np.sum(p_bin | resized)
                sc = float(inter) / max(1, union)
                if sc > best_sc:
                    best_sc = sc
                    best_c = ch

            # 2. Fallback to rendered font templates if CoC glyph match score < 0.50
            if best_sc < 0.50:
                for ch, tmpl in LETTER_TEMPLATES.items():
                    if ch in ("'", "-"):
                        continue
                    th, tw = tmpl.shape
                    if abs((bw / float(bh)) - (tw / float(th))) > 0.55:
                        continue
                    resized = cv2.resize(tmpl, (bw, bh), interpolation=cv2.INTER_AREA) > 128
                    inter = np.sum(p_bin & resized)
                    union = np.sum(p_bin | resized)
                    sc = float(inter) / max(1, union)
                    if sc > best_sc:
                        best_sc = sc
                        best_c = ch

            if best_c != "?":
                chars.append(best_c)

        candidate_str = "".join(chars)
        is_bb = (village == "builder")
        is_hv = (village == "home")

        if len(candidate_str) >= 3:
            cand_low = candidate_str.lower()

            # ── Builder Base Vocabulary Disambiguation ──
            if is_bb:
                if "crush" in cand_low:
                    return "Crusher"
                if "roast" in cand_low:
                    return "Roaster"
                if "lava" in cand_low:
                    return "Lava Launcher"
                if "double" in cand_low:
                    return "Double Cannon"
                if "giant" in cand_low:
                    return "Giant Cannon"
                if "mega" in cand_low or ("tesla" in cand_low and "hidden" not in cand_low):
                    return "Mega Tesla"
                if "firecrack" in cand_low:
                    return "Firecrackers"
                if "guard" in cand_low or "post" in cand_low:
                    return "Guard Post"
                if "clock" in cand_low:
                    return "Clock Tower"
                if "gem" in cand_low:
                    return "Gem Mine"
                if "healing" in cand_low or (cand_low.endswith("hut") and len(cand_low) < 12):
                    return "Healing Hut"
                if "otto" in cand_low or "outpost" in cand_low:
                    return "O.T.T.O's Outpost"
                if "bob" in cand_low or "control" in cand_low:
                    return "B.O.B Control"
                if "copter" in cand_low:
                    return "Battle Copter"
                if "machine" in cand_low:
                    return "Battle Machine"
                if "star" in cand_low:
                    return "Star Laboratory"
                if "barrack" in cand_low:
                    return "Builder Barracks"
                if "reinforce" in cand_low:
                    return "Reinforcement Camp"
                if "hall" in cand_low:
                    return "Builder Hall"
                if "mortar" in cand_low:
                    return "Multi Mortar"
                if "push" in cand_low:
                    return "Push Trap"

            # ── Dedicated Hero Pets Disambiguation ──
            if vocabulary and set(vocabulary) == set(HERO_PETS):
                if "fox" in cand_low or "spirit" in cand_low:
                    return "Spirit Fox"
                if "phoe" in cand_low or "enix" in cand_low or "phoenix" in cand_low:
                    return "Phoenix"
                if "digg" in cand_low or "digy" in cand_low:
                    return "Diggy"
                if "frost" in cand_low or "rost" in cand_low or "fros" in cand_low or "erost" in cand_low:
                    return "Frosty"
                if "lizard" in cand_low or "poison" in cand_low:
                    return "Poison Lizard"
                if "yak" in cand_low or "mighty" in cand_low:
                    return "Mighty Yak"
                if "owl" in cand_low or ("electro" in cand_low and "owl" in cand_low):
                    return "Electro Owl"
                if "unic" in cand_low or "corn" in cand_low:
                    return "Unicorn"
                if "lass" in cand_low or "assi" in cand_low or "l.a.s" in cand_low or "16455" in cand_low:
                    return "L.A.S.S.I"
                if "jelly" in cand_low or "angry" in cand_low or "dell" in cand_low:
                    return "Angry Jelly"
                if "snee" in cand_low or "snez" in cand_low:
                    return "Sneezy"
                if "raven" in cand_low or "greedy" in cand_low:
                    return "Greedy Raven"
                best_match, best_sc = None, -1.0
                for p in HERO_PETS:
                    sc = fuzz.ratio(cand_low, p.lower())
                    if sc > best_sc:
                        best_sc, best_match = sc, p
                if best_match and best_sc >= 50:
                    return best_match
                return ""

            # ── Dedicated Army & Laboratory Upgrades Disambiguation ──
            if vocabulary and set(vocabulary) == set(HOME_VILLAGE_TROOPS):
                # Troops
                if "electro" in cand_low and "drag" in cand_low:
                    return "Electro Dragon"
                if "baby" in cand_low and "drag" in cand_low:
                    return "Baby Dragon"
                if "rider" in cand_low and "drag" in cand_low:
                    return "Dragon Rider"
                if "drag" in cand_low and "electro" not in cand_low and "baby" not in cand_low and "rider" not in cand_low:
                    return "Dragon"
                if "barb" in cand_low and "king" not in cand_low:
                    return "Barbarian"
                if "arch" in cand_low and "queen" not in cand_low and "tower" not in cand_low:
                    return "Archer"
                if "wiza" in cand_low and "tower" not in cand_low:
                    return "Wizard"
                if "giant" in cand_low and "cannon" not in cand_low:
                    return "Giant"
                if "gob" in cand_low:
                    return "Goblin"
                if "wall" in cand_low and ("break" in cand_low or "brk" in cand_low):
                    return "Wall Breaker"
                if "loon" in cand_low or ("ball" in cand_low and "oon" in cand_low):
                    return "Balloon"
                if "heal" in cand_low and "spell" not in cand_low and "hut" not in cand_low:
                    return "Healer"
                if "pekka" in cand_low or "p.e.k" in cand_low:
                    return "P.E.K.K.A"
                if "miner" in cand_low:
                    return "Miner"
                if "yeti" in cand_low:
                    return "Yeti"
                if "titan" in cand_low:
                    return "Electro Titan"
                if "root" in cand_low:
                    return "Root Rider"
                if "thrower" in cand_low:
                    return "Thrower"
                if "meteor" in cand_low:
                    return "Meteor Golem"
                if "minion" in cand_low and "prince" not in cand_low:
                    return "Minion"
                if "hog" in cand_low:
                    return "Hog Rider"
                if "valk" in cand_low:
                    return "Valkyrie"
                if "ice" in cand_low and "golem" in cand_low:
                    return "Ice Golem"
                if "golem" in cand_low and "ice" not in cand_low and "meteor" not in cand_low:
                    return "Golem"
                if "witch" in cand_low:
                    return "Witch"
                if "lava" in cand_low or "hound" in cand_low:
                    return "Lava Hound"
                if "bowl" in cand_low:
                    return "Bowler"
                if "head" in cand_low or "hunter" in cand_low:
                    return "Headhunter"
                if "apprentice" in cand_low:
                    return "Apprentice Warden"
                if "druid" in cand_low:
                    return "Druid"
                # Spells
                if "light" in cand_low or "zap" in cand_low:
                    return "Lightning Spell"
                if "heal" in cand_low and "spell" in cand_low:
                    return "Healing Spell"
                if "rage" in cand_low:
                    return "Rage Spell"
                if "jump" in cand_low:
                    return "Jump Spell"
                if "freeze" in cand_low:
                    return "Freeze Spell"
                if "clone" in cand_low:
                    return "Clone Spell"
                if "invis" in cand_low:
                    return "Invisibility Spell"
                if "recall" in cand_low:
                    return "Recall Spell"
                if "revive" in cand_low:
                    return "Revive Spell"
                if "totem" in cand_low:
                    return "Totem Spell"
                if "poison" in cand_low and "lizard" not in cand_low:
                    return "Poison Spell"
                if "earth" in cand_low or "quake" in cand_low:
                    return "Earthquake Spell"
                if "haste" in cand_low:
                    return "Haste Spell"
                if "skel" in cand_low:
                    return "Skeleton Spell"
                if "bat" in cand_low:
                    return "Bat Spell"
                if "overgrowth" in cand_low or "growth" in cand_low:
                    return "Overgrowth Spell"
                if "angry" in cand_low and "jelly" not in cand_low:
                    return "Angry Spell"
                if "ice" in cand_low and "block" in cand_low:
                    return "Ice Block Spell"
                # Sieges
                if "wrecker" in cand_low:
                    return "Wall Wrecker"
                if "blimp" in cand_low:
                    return "Battle Blimp"
                if "slammer" in cand_low:
                    return "Stone Slammer"
                if "siege" in cand_low and "barrack" in cand_low:
                    return "Siege Barracks"
                if "log" in cand_low:
                    return "Log Launcher"
                if "flame" in cand_low or "flinger" in cand_low:
                    return "Flame Flinger"
                if "drill" in cand_low and ("battle" in cand_low or "dark" not in cand_low):
                    return "Battle Drill"
                if "troop" in cand_low and "launcher" in cand_low:
                    return "Troop Launcher"
                if "trebuchet" in cand_low:
                    return "Siege Trebuchet"
                if "wagon" in cand_low or "sky" in cand_low:
                    return "Sky Wagon"
                best_match, best_sc = None, -1.0
                for t in HOME_VILLAGE_TROOPS:
                    sc = fuzz.ratio(cand_low, t.lower())
                    if sc > best_sc:
                        best_sc, best_match = sc, t
                if best_match and best_sc >= 50:
                    return best_match
                return ""

            # ── Home Village Vocabulary Disambiguation ──
            if is_hv or not is_bb:
                if "dark" in cand_low and ("barrack" in cand_low or "arrack" in cand_low or "bar" in cand_low or "bapp" in cand_low or "blpp" in cand_low):
                    return "Dark Barracks"
                if "barrack" in cand_low or "arrack" in cand_low or cand_low.startswith("barr") or "arra" in cand_low:
                    return "Barracks"
                if "dark" in cand_low and ("drill" in cand_low or "dril" in cand_low or "drii" in cand_low or "rii" in cand_low):
                    return "Dark Elixir Drill"
                if "dark" in cand_low and ("stor" in cand_low or "rage" in cand_low or "mrag" in cand_low or "elix" in cand_low or "xir" in cand_low):
                    return "Dark Elixir Storage"
                if (cand_low.endswith("huy") or cand_low.endswith("hut") or "hut" in cand_low) and len(cand_low) >= 9:
                    return "Builder's Hut"
                if "wizard" in cand_low:
                    return "Wizard Tower"
                if cand_low.startswith(("qo", "go", "gd", "qos")) and ("stor" in cand_low or "rou" in cand_low or "oud" in cand_low):
                    return "Gold Storage"
                if "gold" in cand_low:
                    return "Gold Storage" if ("stor" in cand_low or len(cand_low) >= 7) else "Gold Mine"
                if "elix" in cand_low:
                    return "Elixir Storage" if ("stor" in cand_low or len(cand_low) >= 8) else "Elixir Collector"
                if "cannon" in cand_low:
                    return "Cannon"
                if ("archer" in cand_low or "rcher" in cand_low) and ("tower" in cand_low or "dwer" in cand_low or "tdwer" in cand_low):
                    return "Archer Tower"
                if "eagle" in cand_low:
                    return "Eagle Artillery"
                if "scatter" in cand_low:
                    return "Scattershot"
                if "mono" in cand_low and len(cand_low) >= 7:
                    return "Monolith"
                if "ricochet" in cand_low:
                    return "Ricochet Cannon"
                if "inferno" in cand_low:
                    return "Inferno Tower"
                if "blacksmith" in cand_low or ("black" in cand_low and "smith" in cand_low):
                    return "Blacksmith"
                if ("pet" in cand_low and "house" in cand_low) or (cand_low.startswith("p") and ("pet" in cand_low or "house" in cand_low or "hous" in cand_low)):
                    return "Pet House"
                if cand_low in ("townhall", "town hall") or ("town" in cand_low and "hall" in cand_low) or "hall" in cand_low or "haii" in cand_low:
                    return "Town Hall"
                if "hero" in cand_low and "hall" in cand_low:
                    return "Hero Hall"
                if "tesla" in cand_low or "hidden" in cand_low or "tmia" in cand_low:
                    return "Hidden Tesla"
                if "mortar" in cand_low or "mrta" in cand_low:
                    return "Mortar"
                if "air" in cand_low and ("sweeper" in cand_low or "swedper" in cand_low or "swed" in cand_low or "sweep" in cand_low):
                    return "Air Sweeper"
                if "air" in cand_low and ("def" in cand_low or "fens" in cand_low):
                    return "Air Defense"

            # Primary pool matching
            if vocabulary:
                primary_list = vocabulary
            else:
                primary_list = BUILDER_BASE_BUILDINGS if is_bb else (HOME_VILLAGE_BUILDINGS if is_hv else COC_BUILDINGS)
            pool = [b for b in primary_list if abs(len(b.replace(" ", "")) - len(cand_low)) <= 5]
            target_pool = pool if pool else primary_list
            best_match = None
            best_sc = -1.0
            for b in target_pool:
                sc = fuzz.ratio(cand_low, b.lower())
                if sc > best_sc:
                    best_sc = sc
                    best_match = b
            if best_match and best_sc >= 50:
                return best_match

            # Fallback across all buildings, troops, spells, sieges, and pets only if vocabulary was unconstrained
            if not vocabulary:
                for b in ALL_UPGRADE_UNITS:
                    sc = fuzz.ratio(cand_low, b.lower())
                    if sc > best_sc:
                        best_sc = sc
                        best_match = b
                if best_match and best_sc >= 50:
                    return best_match

        if is_bb and boxes:
            return "Builder Base Building"

        return ""

    def get_builder_status(
        self,
        box: Optional[Tuple[int, int, int, int]] = None,
        close_banner: bool = True,
        village: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Public action:
        - If box is provided: captures user-drawn bounding box directly from screen and parses rows.
        - If box is None: opens the Builder Status banner at top center, parses upgrades, and closes banner.
        Supports both Home Village (up to 6 builders + Apprentice) and Builder Base (up to 2 builders, no apprentice).
        Returns list of active upgrades:
        [{'building': '...', 'time_remaining': '...', 'has_apprentice': True/False, 'village': '...'}, ...]
        """
        v = village or self.detect_current_village()
        is_builder = (v == "builder")
        v_name = "Builder Base" if is_builder else "Home Village"
        max_builders = 2 if is_builder else 6

        if box and len(box) == 4 and abs(box[2] - box[0]) >= 40 and abs(box[3] - box[1]) >= 25:
            min_x, max_x = min(box[0], box[2]), max(box[0], box[2])
            min_y, max_y = min(box[1], box[3]), max(box[1], box[3])
            bw = max_x - min_x
            bh = max_y - min_y
            self._log(f"🔨 Reading Builder Status in {v_name} user-selected box: ({min_x}, {min_y}) ➔ ({max_x}, {max_y}) [{bw}×{bh} px]...")
            popup_crop = capture_screen_rect(min_x, min_y, bw, bh)
            if popup_crop is None or popup_crop.size == 0:
                return []
            is_custom_box = True
        else:
            is_custom_box = False
            r = self._get_window_rect()
            if not r:
                return []

            # 1. Click top-center Builder Banner (rel_x ~ 0.50, rel_y ~ 0.05)
            banner_x = int(r["x"] + r["w"] * 0.50)
            banner_y = int(r["y"] + r["h"] * 0.05)
            self._log(f"🔨 Opening Active Builders banner in {v_name} at ({banner_x}, {banner_y})...")
            send_click(banner_x, banner_y)
            time.sleep(0.7)

            screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            if screen is None:
                return []

            # Crop ongoing upgrades popup:
            # Home Village: x: 0.30 to 0.70, y: 0.08 to 0.70
            # Builder Base: x: 0.30 to 0.70, y: 0.08 to 0.45 (shorter popup)
            px1, px2 = int(r["w"] * 0.30), int(r["w"] * 0.70)
            py1 = int(r["h"] * 0.08)
            py2 = int(r["h"] * (0.45 if is_builder else 0.70))
            popup_crop = screen[py1:py2, px1:px2]

        upgrades = []

        # 2. Locate active rows via builder clock icons (each active upgrade has a clock icon on right)
        clock_path = os.path.join(TEMPLATES_DIR, "icon_builder_clock.png")
        detected_ys = []
        if os.path.exists(clock_path):
            tmpl_clock = cv2.imread(clock_path)
            if tmpl_clock is not None:
                pw = popup_crop.shape[1]
                # Search right half of popup crop (from 40% to 100%)
                search_region = popup_crop[:, int(pw * 0.40):]
                if search_region.shape[0] >= tmpl_clock.shape[0] and search_region.shape[1] >= tmpl_clock.shape[1]:
                    res_clk = cv2.matchTemplate(search_region, tmpl_clock, cv2.TM_CCOEFF_NORMED)
                    locs = np.where(res_clk >= 0.65)
                    for pt in zip(*locs[::-1]):
                        cy = pt[1] + tmpl_clock.shape[0] // 2
                        if not any(abs(d - cy) < 18 for d in detected_ys):
                            detected_ys.append(cy)
                    detected_ys.sort()

        # If clocks detected, slice each row around detected clock center
        if detected_ys:
            for cy in detected_ys:
                pad_y1 = max(0, cy - 21)
                pad_y2 = min(popup_crop.shape[0], cy + 22)
                row_crop = popup_crop[pad_y1:pad_y2, :]
                if row_crop.shape[0] >= 22:
                    parsed = self.parse_builder_row(row_crop, village=v)
                    upgrades.append(parsed)
        else:
            # Check if active builders popup is actually open before attempting row fallback.
            # Active upgrade dialogs ALWAYS have green progress bars!
            hsv_crop = cv2.cvtColor(popup_crop, cv2.COLOR_BGR2HSV)
            green_mask = cv2.inRange(hsv_crop, np.array([35, 100, 100]), np.array([75, 255, 255]))
            has_green_bars = (np.sum(green_mask > 0) >= 1500)

            if has_green_bars:
                slices = self.find_card_regions(popup_crop)
                for y1, y2 in slices:
                    row_crop = popup_crop[y1:y2, :]
                    if row_crop.shape[0] >= 22:
                        row_green = np.sum(green_mask[y1:y2, :] > 0)
                        if row_green >= 400:
                            parsed = self.parse_builder_row(row_crop, village=v)
                            if parsed.get("building") and parsed["building"] not in ("Building Upgrade", "Active Upgrade", "?"):
                                upgrades.append(parsed)
            else:
                upgrades = []

        # Cap at maximum realistic builders (2 for Builder Base, 6 for Home Village)
        upgrades = upgrades[:max_builders]

        # Log active builder rows
        if upgrades:
            for idx, u in enumerate(upgrades):
                app_str = " [Apprentice]" if u.get("has_apprentice") else ""
                self._log(f"   • {v_name} Builder #{idx+1}: {u.get('building')}{app_str} | Remaining: {u.get('time_remaining')}")
        else:
            self._log(f"ℹ️ All builders are currently Free / Idle in {v_name} (0/{max_builders} busy).")

        # Save to logs/builder_status.json
        try:
            os.makedirs("logs", exist_ok=True)
            out_file = os.path.join("logs", "builder_status.json")
            with open(out_file, "w", encoding="utf-8") as f:
                json.dump({
                    "timestamp": time.time(),
                    "datetime": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "village": v,
                    "village_name": v_name,
                    "count": len(upgrades),
                    "max_builders": max_builders,
                    "active_builders": upgrades
                }, f, indent=2)
        except Exception as e:
            self._log(f"⚠️ Could not write builder_status.json: {e}")

        # 3. Dismiss dialog if automated banner scan and close requested
        if not is_custom_box and close_banner:
            self._log(f"🔒 Closing {v_name} builder banner...")
            close_path = os.path.join(TEMPLATES_DIR, "btn_builder_close.png")
            if os.path.exists(close_path):
                tmpl_close = cv2.imread(close_path)
                if tmpl_close is not None and popup_crop.shape[0] >= tmpl_close.shape[0] and popup_crop.shape[1] >= tmpl_close.shape[1]:
                    res_c = cv2.matchTemplate(popup_crop, tmpl_close, cv2.TM_CCOEFF_NORMED)
                    _, max_v, _, max_loc = cv2.minMaxLoc(res_c)
                    if max_v >= 0.70:
                        click_x = r["x"] + px1 + max_loc[0] + tmpl_close.shape[1] // 2
                        click_y = r["y"] + py1 + max_loc[1] + tmpl_close.shape[0] // 2
                        send_click(click_x, click_y)
                        time.sleep(0.2)

            from wall_dumper import WallDumperEngine
            WallDumperEngine().deselect_any_selection()
            time.sleep(0.35)

        return upgrades

    # ═══════════════════════════════════════════════════════════════════
    #  3. AVAILABLE UPGRADES LIST EXTRACTION (/build_list)
    # ═══════════════════════════════════════════════════════════════════

    def parse_upgrade_card(self, card_bgr: np.ndarray, village: Optional[str] = None, vocabulary: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        Parses an available upgrade card from the Builder Menu (as in user screenshot):
        - Title & Subtitle: "Multi-Gear Tower", "New" / "Lvl 15"
        - Time: "8d"
        - Cost: "17,000,000"
        - Resource: "Gold" / "Elixir" / "Dark Elixir" (HV) or "Builder Gold" / "Builder Elixir" (BB)
        """
        h, w = card_bgr.shape[:2]

        # 1. Title region: top-left (x: 0.12 to 0.65, y: 0.04 to 0.55)
        title_crop = card_bgr[int(h * 0.04):int(h * 0.55), int(w * 0.12):int(w * 0.65)]
        name, subtitle = self._extract_card_name(title_crop, village=village, vocabulary=vocabulary)

        # 2. Time region: top-right (x: 0.60 to 0.98, y: 0.02 to 0.40)
        time_crop = card_bgr[int(h * 0.02):int(h * 0.40), int(w * 0.60):int(w * 0.98)]
        time_str = self._extract_time_string(time_crop, is_ongoing=False)

        # 3. Cost & Resource region: mid-right (x: 0.50 to 0.98, y: 0.32 to 0.75)
        cost_crop = card_bgr[int(h * 0.32):int(h * 0.75), int(w * 0.50):int(w * 0.98)]
        cost_val, res_type = self._extract_card_cost(cost_crop, village=village)

        return {
            "name": name,
            "subtitle": subtitle,
            "time": time_str,
            "cost": cost_val,
            "resource": res_type,
            "village": village or "auto",
        }

    def _extract_card_name(self, title_crop: np.ndarray, village: Optional[str] = None, vocabulary: Optional[List[str]] = None) -> Tuple[str, str]:
        """Extracts building title and level/status subtitle."""
        h, w = title_crop.shape[:2]
        gray = cv2.cvtColor(title_crop, cv2.COLOR_BGR2GRAY)
        _, thresh = cv2.threshold(gray, 180, 255, cv2.THRESH_BINARY)
        cnts, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes = [cv2.boundingRect(c) for c in cnts if 5 <= cv2.boundingRect(c)[3] <= 32 and 2 <= cv2.boundingRect(c)[2] <= 32]

        # Partition line 1 (title: y < h * 0.55) and line 2 (subtitle: y >= h * 0.40, restricted to left side x < w * 0.45)
        line1_boxes = [b for b in boxes if b[1] < int(h * 0.55)]
        line2_boxes = [b for b in boxes if b[1] >= int(h * 0.40) and b[0] < int(w * 0.45)]

        building_name = self._match_building_name(title_crop, line1_boxes, village=village, vocabulary=vocabulary)
        subtitle = "Available"

        # Check subtitle
        if line2_boxes:
            chars = []
            for b in sorted(line2_boxes, key=lambda b: b[0]):
                patch = thresh[b[1]:b[1]+b[3], b[0]:b[0]+b[2]]
                c = self._classify_char(patch)
                if c:
                    chars.append(c)
            sub_raw = "".join(chars).lower()
            if "new" in sub_raw or "n" in sub_raw:
                subtitle = "New"
            else:
                digits_only = "".join(c for c in sub_raw if c in "0123456789")
                if digits_only and len(digits_only) <= 2:
                    val = int(digits_only)
                    if 1 <= val <= 25:
                        subtitle = f"Lvl {val}"

        return building_name, subtitle

    def _extract_card_cost(self, cost_crop: np.ndarray, village: Optional[str] = None) -> Tuple[Optional[int], str]:
        """
        Extracts upgrade price and detects Gold coin, Elixir, or Dark Elixir icon.
        Supports both white digits and salmon-red digits (insufficient resources).
        Labels resources accurately: 'Gold'/'Elixir'/'Dark Elixir' for Home Village,
        and 'Builder Gold'/'Builder Elixir' for Builder Base.
        Sanity checks ensure no out-of-range multi-card concatenations occur.
        """
        is_bb = (village == "builder")
        default_res = "Builder Gold" if is_bb else "Gold"
        if cost_crop is None or cost_crop.size == 0:
            return None, default_res

        h, w = cost_crop.shape[:2]
        b_row, g_row, r_row = cv2.split(cost_crop)
        gray = cv2.cvtColor(cost_crop, cv2.COLOR_BGR2GRAY)

        # 1. Resource Type Detection (restricted to right-side icon area)
        cw = cost_crop.shape[1]
        icon_area = cost_crop[:, int(cw * 0.55):]
        res_type = default_res
        icon_min_x = w

        if icon_area.size > 0:
            hsv_icon = cv2.cvtColor(icon_area, cv2.COLOR_BGR2HSV)
            purple_mask = cv2.inRange(hsv_icon, np.array([120, 60, 60]), np.array([168, 255, 255]))
            yellow_mask = cv2.inRange(hsv_icon, np.array([14, 70, 70]), np.array([38, 255, 255]))
            cyan_mask = cv2.inRange(hsv_icon, np.array([85, 70, 70]), np.array([115, 255, 255]))

            p_count = int(np.count_nonzero(purple_mask))
            y_count = int(np.count_nonzero(yellow_mask))
            c_count = int(np.count_nonzero(cyan_mask))

            best_mask = None
            if not is_bb and c_count >= 15 and c_count > y_count and c_count > p_count:
                res_type = "Dark Elixir"
                best_mask = cyan_mask
            elif p_count >= 15 and p_count > y_count:
                res_type = "Builder Elixir" if is_bb else "Elixir"
                best_mask = purple_mask
            elif y_count >= 15:
                res_type = "Builder Gold" if is_bb else "Gold"
                best_mask = yellow_mask

            if best_mask is not None:
                # Find the main icon component (filtering out stray 1-2px noise)
                num_i, _, stats_i, _ = cv2.connectedComponentsWithStats(best_mask)
                icon_blobs = [stats_i[lbl] for lbl in range(1, num_i) if stats_i[lbl][4] >= 15]
                if icon_blobs:
                    main_blob = max(icon_blobs, key=lambda b: b[4])
                    icon_min_x = int(cw * 0.55) + main_blob[0]

        # 2. Extract digits (White or Salmon-red)
        is_white = (gray > 185) & (np.maximum.reduce([b_row, g_row, r_row]) - np.minimum.reduce([b_row, g_row, r_row]) < 35)
        # In Clash of Clans, insufficient resource text is bright salmon/light coral pink (R >= 180, G >= 50, B >= 50, R - G >= 40, R - B >= 40)
        # Excludes dark red button border (where G < 40 and B < 40) and warm wood background (where R < 180)
        is_salmon = (r_row >= 180) & (g_row >= 50) & (b_row >= 50) & (r_row.astype(int) - g_row.astype(int) >= 40) & (r_row.astype(int) - b_row.astype(int) >= 40)
        text_bin = ((is_white) | (is_salmon)).astype(np.uint8) * 255

        # Restrict to area left of icon
        if icon_min_x > 4:
            text_bin[:, icon_min_x - 1:] = 0

        num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(text_bin)
        raw_comps = []
        for lbl in range(1, num_labels):
            x, y, bw, bh, area = stats[lbl]
            if 7 <= bh <= 28 and 2 <= bw <= 28 and area >= 10:
                raw_comps.append((x, y, bw, bh, area))

        if not raw_comps:
            return None, res_type

        y_vals = [c[1] for c in raw_comps]
        med_y = np.median(y_vals)
        comps = [c for c in raw_comps if abs(c[1] - med_y) <= 5]
        comps.sort(key=lambda c: c[0])

        clusters = []
        curr = []
        for c in comps:
            if not curr or c[0] - (curr[-1][0] + curr[-1][2]) <= 16:
                curr.append(c)
            else:
                clusters.append(curr)
                curr = [c]
        if curr:
            clusters.append(curr)

        if not clusters:
            return None, res_type

        main_cluster = max(clusters, key=lambda cl: len(cl))
        if len(main_cluster) < 2:
            return None, res_type

        digits = []
        for x, y, bw, bh, _ in main_cluster:
            if bw <= 5 or bw / float(bh) < 0.48:
                digits.append("1")
                continue
            patch = text_bin[y:y+bh, x:x+bw]

            third = bh // 3
            half_w = bw // 2
            tr = float(np.mean(patch[:third, half_w:] > 128)) if third > 0 and half_w > 0 else 0.0
            bl = float(np.mean(patch[-third:, :half_w] > 128)) if third > 0 and half_w > 0 else 0.0
            br = float(np.mean(patch[-third:, half_w:] > 128)) if third > 0 and half_w > 0 else 0.0

            # Structural 7 detection: open top-left and empty bottom-right with diagonal stem from top-right to bottom-left
            if tr > 0.55 and bl > 0.50 and br < 0.25:
                digits.append("7")
                continue

            best_d = "?"
            best_score = -1.0
            sec_d = "?"
            sec_score = -1.0
            for d in "0123456789":
                tmpl = DIGIT_TEMPLATES[d]
                th, tw = tmpl.shape
                scaled_tw = max(1, int(round(tw * (bh / float(th)))))
                scaled_tmpl = cv2.resize(tmpl, (scaled_tw, bh), interpolation=cv2.INTER_NEAREST)
                cw_p = max(bw, scaled_tw) + 4
                ch_p = bh + 4
                p_char = np.zeros((ch_p, cw_p), dtype=np.uint8)
                p_tmpl = np.zeros((ch_p, cw_p), dtype=np.uint8)
                p_char[2:2 + bh, (cw_p - bw) // 2:(cw_p - bw) // 2 + bw] = patch
                p_tmpl[2:2 + bh, (cw_p - scaled_tw) // 2:(cw_p - scaled_tw) // 2 + scaled_tw] = scaled_tmpl
                inter = np.sum((p_char > 128) & (p_tmpl > 128))
                union = np.sum((p_char > 128) | (p_tmpl > 128))
                iou = inter / float(union) if union > 0 else 0.0
                res_ncc = cv2.matchTemplate(p_char.astype(np.float32), p_tmpl.astype(np.float32), cv2.TM_CCOEFF_NORMED)
                ncc = float(np.max(res_ncc)) if res_ncc.size > 0 else 0.0
                score = 0.5 * iou + 0.5 * max(0.0, ncc)
                if score > best_score:
                    sec_score = best_score
                    sec_d = best_d
                    best_score = score
                    best_d = d
                elif score > sec_score:
                    sec_score = score
                    sec_d = d
            if best_d != "?" and sec_d != "?" and sec_score > 0 and (best_score - sec_score) < 0.08:
                best_d = _structural_tiebreak(patch, best_d, sec_d, best_score, sec_score)
            if best_d != "?":
                digits.append(best_d)

        num_str = "".join(digits)
        price = int(num_str) if num_str.isdigit() and len(num_str) >= 3 else None

        # Cap sanity check: no CoC upgrade costs > 25M in HV or > 15M in BB
        max_cap = 15000000 if is_bb else 25000000
        if price and price > max_cap:
            price = None
        return price, res_type

    def find_card_regions(self, crop_bgr: np.ndarray) -> List[Tuple[int, int]]:
        """
        Dynamically identifies individual card bounding regions (y1, y2) within any box crop.
        Uses multi-signal detection:
        1. Resource icons (Gold coin, Elixir droplet, Dark Elixir) and clock icons on right side.
        2. Horizontal separator edges via Sobel morphology.
        3. Adaptive slicing matched to true Clash of Clans card height (~50-55px).
        """
        if crop_bgr is None or crop_bgr.size == 0:
            return []
        h, w = crop_bgr.shape[:2]
        if h <= 70:
            return [(0, h)]

        icon_ys = []
        # 1. Search for resource icons in right half
        hsv = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2HSV)
        right = hsv[:, int(w * 0.50):]
        yellow = cv2.inRange(right, np.array([14, 70, 70]), np.array([38, 255, 255]))
        purple = cv2.inRange(right, np.array([120, 60, 60]), np.array([168, 255, 255]))
        res_mask = cv2.bitwise_or(yellow, purple)

        cnts, _ = cv2.findContours(res_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts:
            bx, by, bw, bh = cv2.boundingRect(c)
            if 6 <= bh <= 30 and 6 <= bw <= 30:
                cy = by + bh // 2
                if not any(abs(y - cy) < 28 for y in icon_ys):
                    icon_ys.append(cy)

        # 2. Clock icons
        for clk_name in ["icon_clock.png", "icon_builder_clock.png"]:
            clk_path = os.path.join(TEMPLATES_DIR, clk_name)
            if os.path.exists(clk_path):
                tmpl = cv2.imread(clk_path)
                search_half = crop_bgr[:, int(w * 0.50):]
                if tmpl is not None and search_half.shape[0] >= tmpl.shape[0] and search_half.shape[1] >= tmpl.shape[1]:
                    res = cv2.matchTemplate(search_half, tmpl, cv2.TM_CCOEFF_NORMED)
                    locs = np.where(res >= 0.65)
                    for pt in zip(*locs[::-1]):
                        cy = pt[1] + tmpl.shape[0] // 2
                        if not any(abs(y - cy) < 28 for y in icon_ys):
                            icon_ys.append(cy)

        icon_ys.sort()
        if len(icon_ys) >= 1:
            slices = []
            for cy in icon_ys:
                y1 = max(0, cy - 25)
                y2 = min(h, cy + 30)
                if y2 - y1 >= 35:
                    slices.append((y1, y2))
            return slices

        # 3. Horizontal edge dividers
        gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
        k_len = max(20, int(w * 0.25))
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k_len, 1))
        grad_y = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        horiz = cv2.morphologyEx(np.abs(grad_y).astype(np.uint8), cv2.MORPH_OPEN, kernel)
        row_sum = np.sum(horiz, axis=1)
        divs = [y for y in range(2, h - 2) if row_sum[y] > w * 12 and row_sum[y] >= row_sum[y - 1] and row_sum[y] >= row_sum[y + 1]]
        filtered_divs = []
        for d in divs:
            if not filtered_divs or (d - filtered_divs[-1] >= 40):
                filtered_divs.append(d)

        if len(filtered_divs) >= 2:
            slices = []
            for i in range(len(filtered_divs) - 1):
                slices.append((filtered_divs[i], filtered_divs[i + 1]))
            return slices

        # 4. Adaptive ~52px slicing (true CoC card height)
        slices = []
        card_h = 52
        for y in range(0, h - 35, card_h):
            y2 = min(h, y + card_h)
            if y2 - y >= 35:
                slices.append((y, y2))
        return slices

    def parse_box_items(self, crop_bgr: np.ndarray, village: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Parses all visible building info cards/items within any screen box or dialog crop:
        - Segments cards vertically using dynamic anchors and parses each card one by one.
        - If the box represents a single card or dialog, parses it directly.
        Returns a list of parsed card dictionaries:
        [{'name': '...', 'subtitle': '...', 'cost': 12345, 'resource': 'Gold'|'Builder Gold', 'time': '8d'}, ...]
        """
        if crop_bgr is None or crop_bgr.size == 0:
            return []

        h, w = crop_bgr.shape[:2]
        if h < 20 or w < 30:
            return []

        # If box is short (<= 75px), treat as a single card
        if h <= 75:
            single = self.parse_upgrade_card(crop_bgr, village=village)
            return [single] if single.get("name") and single["name"] not in ("Building", "Building Upgrade", "Builder Base Building", "Home Village Building", "?") else ([single] if single.get("cost") else [])

        # For taller boxes, detect card segments using dynamic card region anchors
        items = []
        seen_in_crop = set()

        slices = self.find_card_regions(crop_bgr)
        for y1, y2 in slices:
            card_slice = crop_bgr[y1:y2, :]
            parsed = self.parse_upgrade_card(card_slice, village=village)
            name = parsed.get("name", "")
            if name and name not in ("Building", "Building Upgrade", "Builder Base Building", "Home Village Building", "?"):
                key = (name, parsed.get("subtitle", "Available"), parsed.get("cost"))
                if key not in seen_in_crop:
                    seen_in_crop.add(key)
                    items.append(parsed)

        # Fallback: if slicing didn't match distinct cards, try full crop
        if not items:
            single = self.parse_upgrade_card(crop_bgr, village=village)
            if single.get("name") and single["name"] not in ("Building", "Building Upgrade", "Builder Base Building", "Home Village Building", "?"):
                items.append(single)

        return items

    def record_info_cards(
        self,
        box: Optional[Tuple[int, int, int, int]] = None,
        max_scrolls: int = 40,
        close_menu: bool = False,
        village: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Scans and records all available written info cards in the specified screen box
        (or Builder Menu if box is None). Uses small, slow, steady scrolls up to max_scrolls times,
        collecting cards carefully and precisely one by one.
        Optimized for both Home Village and Builder Base.
        Saves results to logs/recorded_info.json and returns the collected cards list.
        """
        from wall_dumper import WallDumperEngine
        engine = WallDumperEngine()

        v = village or self.detect_current_village()
        is_builder = (v == "builder")
        v_name = "Builder Base" if is_builder else "Home Village"
        engine.village_mode = "builder" if is_builder else "home"

        # Determine target bounding box coordinates on screen
        if box and len(box) == 4 and abs(box[2] - box[0]) >= 30 and abs(box[3] - box[1]) >= 30:
            x1, y1, x2, y2 = box
            min_x, max_x = min(x1, x2), max(x1, x2)
            min_y, max_y = min(y1, y2), max(y1, y2)
            bw = max_x - min_x
            bh = max_y - min_y
            is_custom_box = True
            self._log(f"📋 Recording info cards in {v_name} user-selected box: ({min_x}, {min_y}) ➔ ({max_x}, {max_y}) [{bw}×{bh} px]...")
        else:
            is_custom_box = False
            r = self._get_window_rect()
            if not r:
                self._log("❌ Could not get BlueStacks window rect for record_info.")
                return []
            if not engine.open_builder_menu(sort_by_cost=False):
                self._log(f"❌ Could not open {v_name} Builder Menu to scan upgrades.")
                return []
            min_x = int(r["x"] + r["w"] * 0.68)
            max_x = int(r["x"] + r["w"] * 0.985)
            min_y = int(r["y"] + r["h"] * 0.08)
            max_y = int(r["y"] + r["h"] * 0.88)
            bw = max_x - min_x
            bh = max_y - min_y
            self._log(f"📋 Scanning available building upgrades list in {v_name} Builder Menu...")

        collected = []
        consecutive_no_new = 0

        # Small, slow, steady scroll parameters inside the box
        x_drag = min_x + int(bw * 0.75)
        drag_dist = max(45, min(75, int(bh * 0.12)))
        y_start = min_y + int(bh * 0.70)
        y_end = y_start - drag_dist

        for scroll_idx in range(max_scrolls):
            crop = capture_screen_rect(min_x, min_y, bw, bh)
            if crop is None or crop.size == 0:
                break

            items = self.parse_box_items(crop, village=v)
            new_cards_found = 0

            for card in items:
                name = card.get("name", "Unknown")
                sub = card.get("subtitle", "Available")
                cost = card.get("cost")
                res = card.get("resource", "")
                time_str = card.get("time", "N/A")

                if not name or name in ("Building", "Building Upgrade", "Builder Base Building", "Home Village Building", "?"):
                    continue

                # Match against already collected cards to update or append
                found_match = None
                for existing in collected:
                    if existing["name"] == name:
                        # Same building: check if level matches or is compatible
                        ex_sub = existing.get("subtitle", "Available")
                        if ex_sub == sub or ex_sub == "Available" or sub == "Available":
                            if existing.get("cost") is not None and cost is not None:
                                if existing["cost"] == cost:
                                    found_match = existing
                                    break
                            else:
                                found_match = existing
                                break

                if found_match:
                    # Enrich existing record with newly revealed details
                    if found_match.get("cost") is None and cost is not None:
                        found_match["cost"] = cost
                        found_match["resource"] = res
                    if found_match.get("subtitle") in ("Available", "", None) and sub not in ("Available", "", None):
                        found_match["subtitle"] = sub
                    if found_match.get("time") in ("N/A", "Ready", "", None) and time_str not in ("N/A", "Ready", "", None):
                        found_match["time"] = time_str
                else:
                    collected.append(card)
                    new_cards_found += 1
                    cost_disp = f"{int(cost):,}" if (cost is not None and isinstance(cost, (int, float))) else "N/A"
                    self._log(f"   • Card #{len(collected)}: {name} ({sub}) — {cost_disp} {res} [{time_str}]")

            # Check if wall section reached (stop scrolling to avoid loop in Builder Menu)
            if not is_custom_box:
                walls = engine._find_all_visible_walls()
                if len(walls) > 0:
                    self._log(f"🛑 Reached wall section at bottom of {v_name} Builder Menu. Complete.")
                    break

            # If no new cards discovered for 3 consecutive scrolls, we've reached the end of the list
            if new_cards_found == 0:
                consecutive_no_new += 1
                if consecutive_no_new >= 3:
                    self._log(f"🛑 Reached end of scrollable list in {v_name} (no new cards after {consecutive_no_new} scrolls).")
                    break
            else:
                consecutive_no_new = 0

            # Small, slow, steady scroll drag with complete settling pause
            if scroll_idx < max_scrolls - 1:
                engine._menu_scroll_drag(x_drag, y_start, x_drag, y_end, duration_sec=0.45)
                time.sleep(0.65)

        # Save collected info to disk
        try:
            os.makedirs("logs", exist_ok=True)
            out_file = os.path.join("logs", "recorded_info.json")
            with open(out_file, "w", encoding="utf-8") as f:
                json.dump({
                    "timestamp": time.time(),
                    "datetime": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "village": v,
                    "village_name": v_name,
                    "box": [min_x, min_y, max_x, max_y],
                    "count": len(collected),
                    "cards": collected
                }, f, indent=2)
        except Exception as e:
            self._log(f"⚠️ Could not write recorded_info.json: {e}")

        if close_menu and not is_custom_box:
            engine.deselect_any_selection()

        self._log(f"✅ [record_info] Successfully recorded {len(collected)} {v_name} info cards.")
        return collected

    def get_available_build_list(self, max_scrolls: int = 40, village: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Public action for Builder Suggestions menu scan (/build_list).
        Delegates to record_info_cards and closes menu.
        """
        return self.record_info_cards(box=None, max_scrolls=max_scrolls, close_menu=True, village=village)

    # ═══════════════════════════════════════════════════════════════════
    #  4. INTERACTIVE BUILDING UPGRADE EXECUTION (/upgrade_building)
    # ═══════════════════════════════════════════════════════════════════

    def scroll_to_building_card(
        self,
        target_building_name: str,
        box: Optional[Tuple[int, int, int, int]] = None,
        max_scrolls: int = 40,
        village: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Locates target building card in the Builder Menu or specified screen box.
        Supports fuzzy name matching, level matching, and cost matching.
        Uses dynamic ~52px card slice detection via find_card_regions.
        Returns dict with click_x, click_y, and parsed card info.
        """
        from wall_dumper import WallDumperEngine
        engine = WallDumperEngine()
        v = village or self.detect_current_village()
        engine.village_mode = "builder" if v == "builder" else "home"
        r = self._get_window_rect()
        if not r:
            return None

        # Parse target query (building name, optional level, optional cost)
        target_clean = target_building_name.lower().strip()
        is_generic = target_clean in (
            "", "available", "any", "first", "cheapest", "building", "active upgrade",
            "upgrade a specific building", "upgrade the specific building",
            "upgrade a specefic building", "upgrade the specefic building",
            "upgrade_specific_building", "upgrade_specific"
        )
        b_candidates = BUILDER_BASE_BUILDINGS if v == "builder" else (HOME_VILLAGE_BUILDINGS if v == "home" else COC_BUILDINGS)
        best_target_b = ""
        best_b_score = 0
        for b in b_candidates:
            if b.lower() in target_clean:
                score = 100 + len(b)
            else:
                score = fuzz.partial_ratio(b.lower(), target_clean)
            if score > best_b_score:
                best_b_score = score
                best_target_b = b

        target_b_name = best_target_b if best_b_score >= 65 else target_clean

        m_lvl = re.search(r'l(?:e?v(?:e?l)?)?\s*(\d+)', target_clean)
        target_lvl = int(m_lvl.group(1)) if m_lvl else None

        # Determine search bounds
        is_custom_box = False
        if box and len(box) == 4 and abs(box[2] - box[0]) >= 30 and abs(box[3] - box[1]) >= 30:
            x1, y1, x2, y2 = box
            min_x, max_x = min(x1, x2), max(x1, x2)
            min_y, max_y = min(y1, y2), max(y1, y2)
            menu_x1, menu_x2 = min_x - r["x"], max_x - r["x"]
            menu_y1, menu_y2 = min_y - r["y"], max_y - r["y"]
            x_drag = min_x + int((max_x - min_x) * 0.75)
            drag_dist = max(45, min(75, int((max_y - min_y) * 0.12)))
            y_start = min_y + int((max_y - min_y) * 0.70)
            y_end = y_start - drag_dist
            is_custom_box = True
        else:
            if not engine.open_builder_menu(sort_by_cost=False):
                self._log(f"❌ Could not open {engine.village_mode.replace('_', ' ').title()} Builder Menu.")
                return None
            menu_x1, menu_x2 = int(r["w"] * 0.68), int(r["w"] * 0.985)
            menu_y1, menu_y2 = int(r["h"] * 0.08), int(r["h"] * 0.88)
            x_drag = int(r["x"] + r["w"] * 0.81)
            drag_dist = max(45, min(75, int(r["h"] * 0.12)))
            y_start = int(r["y"] + r["h"] * 0.65)
            y_end = y_start - drag_dist

        for scroll_idx in range(max_scrolls):
            screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            if screen is None:
                break
            menu_crop = screen[menu_y1:menu_y2, menu_x1:menu_x2]
            h_crop = menu_crop.shape[0]

            # Use dynamic card anchors
            slices = self.find_card_regions(menu_crop)
            if not slices:
                slices = [(y, min(h_crop, y + 52)) for y in range(0, h_crop - 35, 52)]

            best_card_match = None
            best_match_score = 0.0

            for y1, y2 in slices:
                card_slice = menu_crop[y1:y2, :]
                if card_slice.shape[0] >= 35:
                    parsed = self.parse_upgrade_card(card_slice, village=v)
                    name_clean = parsed["name"].lower().strip()
                    if not name_clean or name_clean in ("?", "building", "building upgrade"):
                        continue

                    if is_generic:
                        card_center_x = r["x"] + menu_x1 + int(card_slice.shape[1] * 0.50)
                        card_center_y = r["y"] + menu_y1 + y1 + int((y2 - y1) * 0.50)
                        self._log(f"🎯 Auto-selected first available upgrade card '{parsed['name']}' at ({card_center_x}, {card_center_y})")
                        return {
                            "click_x": card_center_x,
                            "click_y": card_center_y,
                            "card": parsed,
                            "score": 100.0
                        }

                    sc = fuzz.ratio(name_clean, target_b_name.lower().strip())
                    is_sub = (target_b_name.lower() in name_clean or name_clean in target_b_name.lower())
                    if is_sub:
                        sc = max(sc, 90)

                    # Bonus for matching level if specified
                    if target_lvl is not None:
                        parsed_sub = parsed.get("subtitle", "")
                        m_card_lvl = re.search(r'\d+', parsed_sub)
                        if m_card_lvl and int(m_card_lvl.group(0)) == target_lvl:
                            sc += 15
                        elif parsed_sub == "Available":
                            sc += 5

                    if sc > best_match_score and (sc >= 65 or is_sub):
                        best_match_score = sc
                        card_center_x = r["x"] + menu_x1 + int(card_slice.shape[1] * 0.50)
                        card_center_y = r["y"] + menu_y1 + y1 + int((y2 - y1) * 0.50)
                        best_card_match = {
                            "click_x": card_center_x,
                            "click_y": card_center_y,
                            "card": parsed,
                            "score": sc
                        }

            if best_card_match and best_match_score >= 70:
                self._log(f"🎯 Found target card '{best_card_match['card']['name']}' at ({best_card_match['click_x']}, {best_card_match['click_y']}) [Score: {best_match_score}]")
                return best_card_match

            # Check if wall row is reached (only for standard builder menu)
            if not is_custom_box:
                walls = engine._find_all_visible_walls()
                if len(walls) > 0:
                    self._log("🛑 Reached wall section; target building not present in this list.")
                    break

            engine._menu_scroll_drag(x_drag, y_start, x_drag, y_end, duration_sec=0.45)
            time.sleep(0.65)

        if not is_custom_box:
            engine.deselect_any_selection()
        return None

    def extract_level_from_dialog(self, screen_bgr: np.ndarray) -> Optional[int]:
        """
        Extracts the target level integer from the in-dialog modal header:
        'Upgrade <Building> to Level <X>?'
        Isolates the yellow text 'Level X?' and identifies the level digits.
        """
        if screen_bgr is None or screen_bgr.size == 0:
            return None
        try:
            h, w = screen_bgr.shape[:2]
            crop = screen_bgr[0:max(45, int(h * 0.15)), :]
            hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
            lower_yellow = np.array([15, 100, 150])
            upper_yellow = np.array([35, 255, 255])
            mask = cv2.inRange(hsv, lower_yellow, upper_yellow)
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            boxes = []
            for c in contours:
                x, y, bw, bh = cv2.boundingRect(c)
                if 10 <= bh <= 40 and 4 <= bw <= 40:
                    boxes.append((x, y, bw, bh))
            boxes.sort(key=lambda b: b[0])

            if len(boxes) < 6:
                return None

            # Digits are after 5th character (Level) and before the last (?)
            digit_boxes = boxes[5:-1]
            if not digit_boxes:
                return None

            try:
                font = ImageFont.truetype("C:/Windows/Fonts/ariblk.ttf", 20)
            except Exception:
                font = ImageFont.load_default()

            result_digits = []
            for bx, by, bw, bh in digit_boxes:
                d_mask = mask[by:by+bh, bx:bx+bw]
                scores = {}
                for digit in "0123456789":
                    im = Image.new("L", (30, 30), color=0)
                    d = ImageDraw.Draw(im)
                    d.text((2, 2), digit, font=font, fill=255)
                    bb = im.getbbox()
                    if not bb:
                        continue
                    tmpl = np.array(im.crop(bb))
                    resized_tmpl = cv2.resize(tmpl, (bw, bh), interpolation=cv2.INTER_AREA)
                    ncc = np.sum((d_mask > 0) & (resized_tmpl > 50)) / (np.sum((d_mask > 0) | (resized_tmpl > 50)) + 1e-6)
                    scores[digit] = ncc
                if scores:
                    best = max(scores, key=scores.get)
                    result_digits.append(best)

            if result_digits:
                return int("".join(result_digits))
        except Exception as e:
            self._log(f"Error extracting dialog level: {e}")
        return None

    def close_upgrade_dialog(self, rect: Optional[Dict[str, int]] = None) -> None:
        """Clicks the Red X close button on the top right of the upgrade confirmation modal."""
        r = rect or self._get_window_rect()
        if not r:
            return
        close_x = int(r["x"] + r["w"] * 0.968)
        close_y = int(r["y"] + r["h"] * 0.051)
        self._log(f"🛑 Clicking modal close button (Red X) at ({close_x}, {close_y})...")
        send_click(close_x, close_y)
        time.sleep(0.5)

    def scroll_to_and_select_building(
        self,
        target_building_name: str,
        box: Optional[Tuple[int, int, int, int]] = None,
        max_scrolls: int = 40,
        village: Optional[str] = None,
        confirm_upgrade: bool = True,
        check_builders: bool = False,
        target_level: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Locates target building card in the Builder Menu or specified screen box,
        clicks it to select that exact building on the map (centering map camera on it),
        and optionally confirms its upgrade button.
        """
        r = self._get_window_rect()
        if not r:
            return {"success": False, "error": "BlueStacks window not found"}

        from wall_dumper import WallDumperEngine
        engine = WallDumperEngine()
        v = village or self.detect_current_village()
        engine.village_mode = "builder" if v == "builder" else "home"

        # 1. Builder check (only when explicitly requested, e.g. from idle map):
        busy_count = 0
        total_builders = 2 if v == "builder" else 6
        if check_builders:
            active_upgrades = self.get_builder_status(village=v)
            busy_count = len(active_upgrades)
            if busy_count >= total_builders:
                self._log(f"⚠️ Cannot upgrade: All builders are busy ({busy_count}/{total_builders}).")
                return {
                    "success": False,
                    "error": f"All builders are currently busy ({busy_count}/{total_builders})!",
                    "builders": f"{busy_count}/{total_builders}"
                }

        # 2. Find target building card
        found = self.scroll_to_building_card(target_building_name, box=box, max_scrolls=max_scrolls, village=v)
        if not found:
            self._log(f"❌ Building '{target_building_name}' not found in available upgrades.")
            return {"success": False, "error": f"Building '{target_building_name}' not found in upgrades list."}

        card_info = found["card"]
        cx, cy = found["click_x"], found["click_y"]
        self._log(f"🖱 Clicking building card '{card_info['name']}' at ({cx}, {cy}) to select exact building...")
        send_click(cx, cy)
        time.sleep(1.0)  # Wait for map camera pan and bottom action bar animation

        if not confirm_upgrade:
            self._log(f"🎯 Selected building '{card_info['name']}' on map.")
            return {"success": True, "building": card_info["name"], "card": card_info, "selected_only": True}

        # 3. Locate bottom Upgrade button (y: 0.78 to 0.98, x: 0.30 to 0.70)
        screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if screen is None:
            engine.deselect_any_selection()
            return {"success": False, "error": "Screen capture failed after card click"}

        bx1, bx2 = int(r["w"] * 0.30), int(r["w"] * 0.70)
        by1, by2 = int(r["h"] * 0.78), int(r["h"] * 0.98)
        bottom_bar = screen[by1:by2, bx1:bx2]

        upg_btn_pos = None
        for tmpl_name in ["btn_upgrade_gold.png", "btn_upgrade_elixir.png", "btn_upgrade.png"]:
            p = os.path.join(TEMPLATES_DIR, tmpl_name)
            if os.path.exists(p):
                tmpl = cv2.imread(p)
                m = engine._match_template_multiscale(bottom_bar, tmpl, threshold=0.62)
                if m:
                    upg_btn_pos = (r["x"] + bx1 + m[0], r["y"] + by1 + m[1])
                    self._log(f"🎯 Matched upgrade button via {tmpl_name} at {upg_btn_pos}")
                    break

        if upg_btn_pos is None:
            upg_btn_pos = (int(r["x"] + r["w"] * 0.50), int(r["y"] + r["h"] * 0.88))
            self._log(f"📍 Using calibrated Upgrade button at {upg_btn_pos}")

        send_click(upg_btn_pos[0], upg_btn_pos[1])
        time.sleep(0.8)

        # 4. Check for Confirmation dialog or Gem prompt
        screen_confirm = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if screen_confirm is not None:
            hsv_conf = cv2.cvtColor(screen_confirm, cv2.COLOR_BGR2HSV)
            gem_mask = cv2.inRange(hsv_conf, np.array([60, 180, 180]), np.array([80, 255, 255]))
            if np.sum(gem_mask > 0) > 120:
                self._log("🛡️ Gem prompt detected! Cancelling immediately to prevent gem spend.")
                engine.deselect_any_selection()
                return {
                    "success": False,
                    "error": "Insufficient resources! Game requested gems to complete upgrade.",
                    "card": card_info
                }

            # In-Dialog Level Verification (The Tab / Header Check)
            dialog_lvl = self.extract_level_from_dialog(screen_confirm)
            if dialog_lvl is not None and target_level is not None:
                self._log(f"🔍 [Dialog Header Verification] Dialog shows Level {dialog_lvl}? | Expected Target: Level {target_level}")

                # Case A: Dialog level > target level (Already bypassed or completed)
                if dialog_lvl > target_level:
                    self._log(f"⚠️ [Dialog Level Check] Dialog shows Level {dialog_lvl} > Target Level {target_level}! Item is already completed. Aborting via Red X...")
                    self.close_upgrade_dialog(r)
                    engine.deselect_any_selection()
                    return {
                        "success": False,
                        "aborted": True,
                        "reason": "ALREADY_COMPLETED_OR_EXCEEDED",
                        "dialog_level": dialog_lvl,
                        "target_level": target_level,
                        "building": card_info["name"]
                    }

                # Case B: Dialog level < target level (Multi-step upgrade, e.g. 2->3 when target is 4)
                elif dialog_lvl < target_level:
                    remaining_steps = target_level - dialog_lvl
                    self._log(f"⏳ [Dialog Level Check] Multi-step upgrade in progress: upgrading to Level {dialog_lvl} ({remaining_steps} steps remaining to Target {target_level}).")

                # Case C: Dialog level == target level (Final step)
                else:
                    self._log(f"🎯 [Dialog Level Check] Exact target level reached: Level {dialog_lvl}! Confirming final upgrade...")

            confirm_x = int(r["x"] + r["w"] * 0.60)
            confirm_y = int(r["y"] + r["h"] * 0.68)
            send_click(confirm_x, confirm_y)
            time.sleep(0.6)

        self._log(f"🎉 Upgrade routine completed for {card_info['name']}!")
        engine.deselect_any_selection()

        cost_val = card_info.get("cost")
        cost_fmt = f"{int(cost_val):,}" if (cost_val is not None and isinstance(cost_val, (int, float))) else "N/A"
        return {
            "success": True,
            "building": card_info["name"],
            "subtitle": card_info.get("subtitle", ""),
            "cost": f"{cost_fmt} {card_info.get('resource', 'Gold')}",
            "time": card_info.get("time", "N/A"),
            "builders": f"{busy_count + 1}/{total_builders}",
            "card": card_info,
            "dialog_level": dialog_lvl if 'dialog_lvl' in locals() else None
        }

    def upgrade_building(
        self,
        target_building_name: str,
        village: Optional[str] = None,
        target_level: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Executes complete upgrade of a building chosen from the list.
        Delegates to scroll_to_and_select_building.
        """
        return self.scroll_to_and_select_building(
            target_building_name,
            box=None,
            village=village,
            confirm_upgrade=True,
            target_level=target_level
        )

    # ═══════════════════════════════════════════════════════════════════
    #  5. AUTO-RECOVERY: DISCONNECTS & PERSONAL BREAKS
    # ═══════════════════════════════════════════════════════════════════

    def check_disconnect_or_break(self, screen: Optional[np.ndarray] = None) -> Dict[str, Any]:
        """
        Auto-recovery and Personal Break checks have been completely disabled.
        """
        return {"status": "normal", "button_pos": None, "message": "Normal"}

    def recover_from_disconnect(self, info: Dict[str, Any]) -> bool:
        """
        Disabled.
        """
        return True

    def reboot_game(self) -> bool:
        """Executes clean game reboot via WallDumperEngine."""
        from wall_dumper import WallDumperEngine
        engine = WallDumperEngine(logger=self.logger)
        self._log("🔄 Executing Clean Game Reboot...")
        return engine.clean_game_restart()

    # ═══════════════════════════════════════════════════════════════════
    #  6. DEDICATED OVERVIEW MENU SCANNERS (Delegation)
    # ═══════════════════════════════════════════════════════════════════

    def select_priority_upgrade(
        self,
        slot_index: int = 1,
        category: str = "buildings",
        max_scrolls: int = 30,
        auto_open: bool = True
    ) -> Dict[str, Any]:
        """Delegates priority upgrade selection to the appropriate dedicated scanner."""
        if category == "troops":
            return self.select_priority_troop(slot_index=slot_index, max_scrolls=max_scrolls, auto_open=auto_open)
        elif category == "pets":
            return self.select_priority_pet(slot_index=slot_index, max_scrolls=max_scrolls, auto_open=auto_open)
        else:
            return self.select_priority_building(slot_index=slot_index, max_scrolls=max_scrolls, auto_open=auto_open)

    def select_priority_building(self, slot_index: int = 1, max_scrolls: int = 30, auto_open: bool = True) -> Dict[str, Any]:
        """Selects priority building or hero using the dedicated BuildingHeroVisionScanner."""
        scanner = getattr(self, "building_scanner", None) or BuildingHeroVisionScanner(logger=self.logger)
        return scanner.select_priority_building(slot_index=slot_index, max_scrolls=max_scrolls, auto_open=auto_open)

    def select_priority_troop(self, slot_index: int = 1, max_scrolls: int = 30, auto_open: bool = True) -> Dict[str, Any]:
        """Selects priority troop, spell, or siege using the dedicated ArmyLabVisionScanner."""
        scanner = getattr(self, "army_scanner", None) or ArmyLabVisionScanner(logger=self.logger)
        return scanner.select_priority_troop(slot_index=slot_index, max_scrolls=max_scrolls, auto_open=auto_open)

    def select_priority_pet(self, slot_index: int = 1, max_scrolls: int = 30, auto_open: bool = True) -> Dict[str, Any]:
        """Selects priority pet using the dedicated HeroPetVisionScanner."""
        scanner = getattr(self, "pet_scanner", None) or HeroPetVisionScanner(logger=self.logger)
        return scanner.select_priority_pet(slot_index=slot_index, max_scrolls=max_scrolls, auto_open=auto_open)


# ═══════════════════════════════════════════════════════════════════════════
#  DEDICATED MENU SCANNERS (1. Building/Hero, 2. Pet, 3. Army Research)
# ═══════════════════════════════════════════════════════════════════════════

class BaseOverviewMenuScanner:
    """Base class for dedicated Overview Menu category vision scanners."""

    TAB_REL_X = {
        "buildings": 0.125,
        "troops": 0.375,
        "blacksmith": 0.625,
        "pets": 0.875
    }

    HEADER_CONFIG = {
        "buildings": {
            "template": "header_buildings_heroes.png",
            "title": "Buildings & Heroes"
        },
        "troops": {
            "template": "header_army_upgrades.png",
            "title": "Army Upgrades"
        },
        "pets": {
            "template": "header_hero_pets.png",
            "title": "Hero Pets"
        }
    }

    def __init__(self, stop_event=None, logger=None):
        self.stop_event = stop_event
        self.logger = logger or print
        self._engine = None

    def _log(self, msg: str):
        try:
            self.logger(msg)
        except Exception:
            pass

    def _get_engine(self):
        """Lazy loads WallDumperEngine instance with shared stop event and logger."""
        if self._engine is None:
            from wall_dumper import WallDumperEngine
            self._engine = WallDumperEngine(stop_event=self.stop_event, logger=self.logger)
        return self._engine

    def is_stopped(self) -> bool:
        """Checks if cancellation/stop was signaled via stop_event or internal engine."""
        if self.stop_event is not None and self.stop_event.is_set():
            return True
        if self._engine is not None and self._engine.is_stopped():
            return True
        return False

    def _get_window_rect(self) -> Optional[dict]:
        rect = get_bluestacks_rect()
        if not rect:
            return None
        if isinstance(rect, dict):
            return rect
        return {"x": rect[0], "y": rect[1], "w": rect[2], "h": rect[3]}

    def is_menu_open(self, r: Optional[dict] = None, screen: Optional[np.ndarray] = None) -> bool:
        """
        Verifies if the Overview / Builder Menu is open by checking:
        1. Red [X] close button at top-right
        2. Or any category header match (Buildings & Heroes, Army Upgrades, Hero Pets)
        """
        if r is None:
            r = self._get_window_rect()
        if not r:
            return False

        engine = self._get_engine()
        if engine._is_builder_menu_open(r, screen):
            return True

        if screen is None:
            screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if screen is not None:
            # Header fallback check
            for cat in ("buildings", "troops", "pets"):
                h_ver = self.verify_menu_header(screen, cat)
                if h_ver.get("score", 0.0) >= 0.75:
                    return True
        return False

    def ensure_menu_open(self, r: dict, auto_open: bool = True) -> bool:
        """
        Ensures the Overview / Builder Menu is open.
        If closed and auto_open is True:
        - Deselects any active selection or dialog
        - Re-triggers open_builder_menu() with full verification
        """
        if self.is_stopped():
            return False
        if self.is_menu_open(r):
            return True
        if not auto_open:
            return False

        self._log("ℹ️ Overview Menu is closed. Auto-opening Builder Menu...")
        engine = self._get_engine()
        engine.deselect_any_selection()
        if self.is_stopped():
            return False

        opened = engine.open_builder_menu()
        if opened:
            self._log("✅ Overview / Builder Menu re-triggered and verified open.")
            return True
        else:
            self._log("❌ Could not open Overview / Builder Menu after auto-retrigger attempt.")
            return False

    def switch_to_category_tab(self, r: dict, target_category: str) -> bool:
        """
        Switches to the required Overview Menu tab:
        - 'buildings': Tab 1 (Buildings & Heroes)
        - 'troops': Tab 2 (Army Upgrades)
        - 'pets': Tab 4 (Hero Pets)
        Verifies header after switching. Returns True on success.
        """
        if self.is_stopped() or not r:
            return False

        menu_x1, menu_x2 = int(r["w"] * 0.68), int(r["w"] * 0.985)
        menu_w = menu_x2 - menu_x1
        rel_x = self.TAB_REL_X.get(target_category, 0.125)

        tab_cx = r["x"] + menu_x1 + int(menu_w * rel_x)
        # Bottom tabs row sits at ~91.5% of window height inside the builder menu panel
        tab_cy = r["y"] + int(r["h"] * 0.915)

        target_title = self.HEADER_CONFIG.get(target_category, {}).get("title", target_category)
        self._log(f"🖱 Switching to Overview tab '{target_title}' by clicking bottom Tab at ({tab_cx}, {tab_cy})...")
        send_click(tab_cx, tab_cy)

        engine = self._get_engine()
        if not engine._sleep_interruptible(0.55):
            return False

        # Verify new header
        screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if screen is not None:
            h_ver = self.verify_menu_header(screen, target_category)
            if h_ver.get("verified"):
                self._log(f"✅ Verified tab switch to '{h_ver['expected']}' (Score: {h_ver['score']:.2f}).")
                return True
            else:
                self._log(f"⚠️ Tab switch verification failed: Expected '{h_ver.get('expected')}', but found '{h_ver.get('detected')}'.")
                return False
        return False

    def verify_menu_header(self, screen: np.ndarray, category: str) -> Dict[str, Any]:
        """
        Verifies that the Overview Menu header matches the expected tab:
        - 'Buildings & Heroes' (Tab 1)
        - 'Army Upgrades' (Tab 2)
        - 'Hero Pets' (Tab 4)
        Returns dict with 'verified': bool, 'match_score': float, 'expected': str, 'detected': str.
        """
        if screen is None:
            return {"verified": False, "score": 0.0, "error": "No screen capture available"}

        h_full, w_full = screen.shape[:2]
        # Full BlueStacks window vs pre-cropped menu panel
        if w_full >= 900:
            x1 = int(w_full * 0.65)
            x2 = w_full
        else:
            x1 = 0
            x2 = w_full

        y1 = 0
        y2 = int(h_full * 0.18)
        header_area = screen[y1:y2, x1:x2]

        if header_area.shape[0] < 20 or header_area.shape[1] < 50:
            return {"verified": False, "score": 0.0, "error": "Header area too small"}

        expected_info = self.HEADER_CONFIG.get(category, {})
        expected_tmpl_name = expected_info.get("template")
        expected_title = expected_info.get("title", category)

        # 1. Match expected header
        best_sc = -1.0
        tmpl_path = os.path.join(TEMPLATES_DIR, expected_tmpl_name) if expected_tmpl_name else None
        if tmpl_path and os.path.exists(tmpl_path):
            tmpl = cv2.imread(tmpl_path)
            if tmpl is not None:
                for s in [0.60, 0.65, 0.67, 0.72, 0.80, 0.88, 0.95, 1.0, 1.05, 1.15]:
                    tw = int(tmpl.shape[1] * s)
                    th = int(tmpl.shape[0] * s)
                    if th >= header_area.shape[0] or tw >= header_area.shape[1] or tw < 20 or th < 10:
                        continue
                    tmpl_s = cv2.resize(tmpl, (tw, th), interpolation=cv2.INTER_AREA if s < 1.0 else cv2.INTER_LINEAR)
                    res = cv2.matchTemplate(header_area, tmpl_s, cv2.TM_CCOEFF_NORMED)
                    sc = float(cv2.minMaxLoc(res)[1])
                    if sc > best_sc:
                        best_sc = sc

        if best_sc >= 0.78:
            return {
                "verified": True,
                "score": best_sc,
                "expected": expected_title,
                "detected": expected_title
            }

        # 2. If mismatch, check which tab is actually open
        detected_title = "Unknown / Menu Closed"
        alt_best_sc = -1.0
        for cat_key, c_info in self.HEADER_CONFIG.items():
            if cat_key == category:
                continue
            alt_path = os.path.join(TEMPLATES_DIR, c_info["template"])
            if os.path.exists(alt_path):
                alt_tmpl = cv2.imread(alt_path)
                if alt_tmpl is not None:
                    for s in [0.60, 0.65, 0.67, 0.72, 0.80, 0.88, 0.95, 1.0, 1.05, 1.15]:
                        tw = int(alt_tmpl.shape[1] * s)
                        th = int(alt_tmpl.shape[0] * s)
                        if th >= header_area.shape[0] or tw >= header_area.shape[1] or tw < 20 or th < 10:
                            continue
                        tmpl_s = cv2.resize(alt_tmpl, (tw, th), interpolation=cv2.INTER_AREA if s < 1.0 else cv2.INTER_LINEAR)
                        res = cv2.matchTemplate(header_area, tmpl_s, cv2.TM_CCOEFF_NORMED)
                        sc = float(cv2.minMaxLoc(res)[1])
                        if sc > alt_best_sc:
                            alt_best_sc = sc
                            if sc >= 0.78:
                                detected_title = c_info["title"]

        return {
            "verified": False,
            "score": best_sc,
            "expected": expected_title,
            "detected": detected_title,
            "error": f"Header verification failed: Expected '{expected_title}', but found '{detected_title}' (Score: {best_sc:.2f})"
        }

    def _scan_and_select(
        self,
        scanner_tag: str,
        category: str,
        vocabulary: List[str],
        slot_index: int = 1,
        target_name: Optional[str] = None,
        target_level: Optional[int] = None,
        source: str = "user_priority",
        max_scrolls: int = 30,
        auto_open: bool = True
    ) -> Dict[str, Any]:
        """
        Scans standard right-side Overview Menu (68%-98.5% W, 8%-88% H) dynamically.
        Includes full protections from find_walls:
        - Auto-detects if menu is closed & auto-retriggers / reopens it.
        - Auto-detects wrong tab & auto-switches to the required category tab.
        - Controlled touch-drag with anti-click breakout (12px move to cancel taps) & zero-velocity release.
        - Re-aligns and retries menu opening once if target not found on first pass.
        - Deselects any accidental dialogs upon exit.
        - Clicks target card row to select it on the base (never clicks confirmation checkmark).
        """
        if self.is_stopped():
            return {"success": False, "error": "Operation stopped by user"}

        r = self._get_window_rect()
        if not r:
            return {"success": False, "error": "BlueStacks window not found"}

        engine = self._get_engine()

        # ── Pre-flight Town Hall Constraint Check ──
        try:
            from brain.priority_manager import PriorityManager
            pm = PriorityManager()
            acc_th = pm.get_account_th(str(slot_index))
            if category == "pets" and acc_th < 14:
                self._log(
                    f"⚠️ [{scanner_tag}] Hero pets require Town Hall 14, but Slot {slot_index} is TH{acc_th}. Cannot exist on base."
                )
                engine.deselect_any_selection()
                return {
                    "success": False,
                    "error": f"Hero pets require TH14 > Slot {slot_index} (TH{acc_th})",
                    "invalid_th": True,
                    "target": target_name,
                    "hall_req": 14,
                    "account_th": acc_th
                }
            hall_req = pm.get_unit_hall_req(target_name)
            if hall_req is not None and acc_th < hall_req:
                self._log(
                    f"⚠️ [{scanner_tag}] Target '{target_name}' requires Town Hall {hall_req}, but Slot {slot_index} is TH{acc_th}. Cannot exist on base."
                )
                engine.deselect_any_selection()
                return {
                    "success": False,
                    "error": f"'{target_name}' requires TH{hall_req} > Slot {slot_index} (TH{acc_th})",
                    "invalid_th": True,
                    "target": target_name,
                    "hall_req": hall_req,
                    "account_th": acc_th
                }
        except Exception:
            pass

        # ── Protection 1: Ensure Overview / Builder Menu is open ──
        if not self.ensure_menu_open(r, auto_open=auto_open):
            self._log(f"❌ [{scanner_tag}] Overview Menu is closed and auto-retrigger failed.")
            return {"success": False, "error": "Overview / Builder Menu is closed", "target": target_name}

        # ── Protection 2: Header Verification & Auto Tab-Switching ──
        screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        h_ver = self.verify_menu_header(screen, category) if screen is not None else {"verified": False}
        if not h_ver.get("verified"):
            self._log(
                f"ℹ️ [{scanner_tag}] Current tab '{h_ver.get('detected', 'Unknown')}' does not match '{category}'. Auto-switching tabs..."
            )
            if not self.switch_to_category_tab(r, category):
                engine.deselect_any_selection()
                return {
                    "success": False,
                    "error": f"Failed to switch to {category} tab: {h_ver.get('error', 'Tab mismatch')}",
                    "header_mismatch": True,
                    "expected_header": h_ver.get("expected"),
                    "detected_header": h_ver.get("detected"),
                    "target": target_name
                }
            screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        else:
            self._log(f"✅ [{scanner_tag}] Header verified: '{h_ver['expected']}' (Score: {h_ver['score']:.2f})")

        self._log(
            f"🎯 [{scanner_tag}] Targeting: '{target_name}'"
            + (f" ➔ Lvl {target_level}" if target_level else "")
            + f" (Source: {source.replace('_', ' ').title()}) for Slot {slot_index}..."
        )

        menu_x1, menu_x2 = int(r["w"] * 0.68), int(r["w"] * 0.985)
        menu_y1, menu_y2 = int(r["h"] * 0.08), int(r["h"] * 0.88)
        menu_w = menu_x2 - menu_x1

        # Small, slow, steady scroll parameters matching record_info_cards:
        x_drag = int(r["x"] + r["w"] * 0.81)
        drag_dist = max(45, min(75, int(r["h"] * 0.12)))
        y_start = int(r["y"] + r["h"] * 0.70)
        y_end = y_start - drag_dist

        # Crop coordinates for detecting bottom hard-stop motion
        mc_x1 = int(r["w"] * 0.70)
        mc_x2 = int(r["w"] * 0.95)
        mc_y1 = int(r["h"] * 0.25)
        mc_y2 = int(r["h"] * 0.70)

        base_scanner = BuilderVisionScanner(logger=self.logger)

        def _scan_cards_in_view(screen_img: np.ndarray):
            """
            Identifies target unit card in the Overview Menu crop using direct text-line recognition.
            Filters out active ongoing upgrades (which have a green progress bar spanning the row).
            Returns (matched_card_dict, match_score, click_tuple) or (None, 0.0, None).
            """
            tgt = target_name.lower().strip()
            m_crop = screen_img[menu_y1:menu_y2, menu_x1:menu_x2]
            ch, cw = m_crop.shape[:2]

            # 1. Direct title text line recognition
            title_col = m_crop[:, int(cw * 0.12):int(cw * 0.70)]
            gray = cv2.cvtColor(title_col, cv2.COLOR_BGR2GRAY)
            _, thresh = cv2.threshold(gray, 195, 255, cv2.THRESH_BINARY)
            cnts, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            boxes = [cv2.boundingRect(c) for c in cnts if 5 <= cv2.boundingRect(c)[3] <= 32 and 2 <= cv2.boundingRect(c)[2] <= 32]

            lines = {}
            for b in boxes:
                by = b[1]
                k = next((k for k in lines if abs(k - by) <= 8), None)
                if k is not None:
                    lines[k].append(b)
                else:
                    lines[by] = [b]

            best_card, best_score, best_click = None, 0.0, None

            for line_y, line_boxes in sorted(lines.items(), key=lambda x: x[0]):
                lbs = [b for b in line_boxes if b[0] >= 15]
                if len(lbs) < 3:
                    continue

                # Filter out active ongoing upgrades (green progress bar spanning across card body)
                # Restrict to cw * 0.20 to cw * 0.85 to avoid village grass and thumbnail borders
                row_y1 = max(0, line_y - 12)
                row_y2 = min(ch, line_y + 40)
                card_body = m_crop[row_y1:row_y2, int(cw * 0.20):int(cw * 0.85)]
                hsv_body = cv2.cvtColor(card_body, cv2.COLOR_BGR2HSV)
                green_mask = cv2.inRange(hsv_body, np.array([35, 100, 100]), np.array([85, 255, 255]))
                if np.count_nonzero(green_mask) > 1500:
                    continue

                lbs.sort(key=lambda b: b[0])
                name = base_scanner._match_building_name(title_col, lbs, village="home", vocabulary=vocabulary)
                name_clean = name.lower().strip()

                score = fuzz.ratio(name_clean, tgt) if name_clean else 0.0

                # Direct target-specific matching with modifier collision prevention
                has_conflict = False
                modifiers = (
                    "super", "dark", "electro", "baby", "inferno", "ice",
                    "meteor", "battle", "siege", "dragon rider", "wizard tower",
                    "archer tower", "barbarian king", "archer queen", "grand warden",
                    "royal champion", "minion prince", "poison lizard", "angry jelly"
                )
                for mod in modifiers:
                    if (mod in name_clean and mod not in tgt) or (mod in tgt and mod not in name_clean):
                        has_conflict = True
                        break

                if not has_conflict:
                    if tgt == name_clean:
                        score = 100.0
                    elif tgt in name_clean:
                        score = max(score, 90.0)
                    elif name_clean in tgt and len(name_clean) >= len(tgt) * 0.8:
                        score = max(score, 85.0)

                # Special target aliases
                if tgt == "barracks" and "dark" not in name_clean and ("barrack" in name_clean or "barr" in name_clean or name_clean.startswith("bar") or "arra" in name_clean):
                    score = max(score, 98.0)
                elif tgt == "dark barracks" and "dark" in name_clean and ("barrack" in name_clean or "bar" in name_clean or "arra" in name_clean):
                    score = max(score, 98.0)
                elif tgt == "l.a.s.s.i" and ("lass" in name_clean or "assi" in name_clean or "16455" in name_clean):
                    score = max(score, 98.0)
                elif tgt == "angry jelly" and ("jelly" in name_clean or "angry" in name_clean or "dell" in name_clean):
                    score = max(score, 98.0)
                elif tgt == "spirit fox" and ("fox" in name_clean or "spirit" in name_clean):
                    score = max(score, 98.0)
                elif tgt == "frosty" and ("frost" in name_clean or "rost" in name_clean or "erost" in name_clean):
                    score = max(score, 98.0)

                if score > best_score and score >= 65:
                    best_score = score
                    card_cx = r["x"] + menu_x1 + int(cw * 0.50)
                    card_cy = r["y"] + menu_y1 + line_y + 12
                    best_card = {"name": name or target_name, "line_y": line_y}
                    best_click = (card_cx, card_cy)

            # Fallback to card region slicing if text line scan didn't match
            if not best_card:
                slices = base_scanner.find_card_regions(m_crop)
                if not slices:
                    slices = [(y, min(ch, y + 55)) for y in range(0, ch - 35, 55)]
                for y1, y2 in slices:
                    card_slice = m_crop[y1:y2, :]
                    if card_slice.shape[0] < 35:
                        continue
                    # Filter out active ongoing upgrades (green progress bar spanning across card body)
                    hsv_slice = cv2.cvtColor(card_slice[:, int(cw * 0.20):int(cw * 0.85)], cv2.COLOR_BGR2HSV)
                    if np.count_nonzero(cv2.inRange(hsv_slice, np.array([35, 100, 100]), np.array([85, 255, 255]))) > 1500:
                        continue
                    parsed = base_scanner.parse_upgrade_card(card_slice, village="home", vocabulary=vocabulary)
                    c_name = parsed["name"].lower().strip()
                    if not c_name or c_name in ("?", "building", "building upgrade"):
                        continue
                    sc = fuzz.ratio(c_name, tgt)

                    c_conflict = False
                    for mod in modifiers:
                        if (mod in c_name and mod not in tgt) or (mod in tgt and mod not in c_name):
                            c_conflict = True
                            break

                    if not c_conflict:
                        if tgt == c_name:
                            sc = 100.0
                        elif tgt in c_name:
                            sc = max(sc, 90.0)
                        elif c_name in tgt and len(c_name) >= len(tgt) * 0.8:
                            sc = max(sc, 85.0)

                    if tgt == "barracks" and "dark" not in c_name and ("barrack" in c_name or "barr" in c_name or "arra" in c_name):
                        sc = max(sc, 98.0)
                    elif tgt == "dark barracks" and "dark" in c_name and ("barrack" in c_name or "bar" in c_name or "arra" in c_name):
                        sc = max(sc, 98.0)
                    elif tgt == "l.a.s.s.i" and ("lass" in c_name or "assi" in c_name or "16455" in c_name):
                        sc = max(sc, 98.0)
                    elif tgt == "angry jelly" and ("jelly" in c_name or "angry" in c_name or "dell" in c_name):
                        sc = max(sc, 98.0)
                    elif tgt == "spirit fox" and ("fox" in c_name or "spirit" in c_name):
                        sc = max(sc, 98.0)
                    elif tgt == "frosty" and ("frost" in c_name or "rost" in c_name or "erost" in c_name):
                        sc = max(sc, 98.0)

                    if sc > best_score and sc >= 65:
                        best_score = sc
                        card_cx = r["x"] + menu_x1 + int(cw * 0.50)
                        card_cy = r["y"] + menu_y1 + y1 + int((y2 - y1) * 0.50)
                        best_card = parsed
                        best_click = (card_cx, card_cy)

            return best_card, best_score, best_click

        # ── Protection 3: Pass 1 Search with Touch-Slop Breakout Scrolling ──
        consecutive_stable = 0
        for scroll_idx in range(max_scrolls):
            if self.is_stopped():
                return {"success": False, "error": "Operation stopped by user"}

            screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            if screen is None:
                break

            # Verify menu hasn't accidentally closed during swipe
            if not self.is_menu_open(r, screen):
                self._log(f"⚠️ [{scanner_tag}] Menu closed during scrolling. Re-aligning...")
                if self.ensure_menu_open(r, auto_open=True):
                    self.switch_to_category_tab(r, category)
                    screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])

            # Check if target is visible on current screen
            best_card, best_score, best_click = _scan_cards_in_view(screen)
            if best_card and best_click:
                self._log(f"✅ [{scanner_tag}] Found match '{best_card['name']}' (Score: {best_score:.1f})! Clicking at {best_click}...")
                send_click(best_click[0], best_click[1])
                engine._sleep_interruptible(0.50)
                return {
                    "success": True,
                    "target": target_name,
                    "matched_name": best_card["name"],
                    "category": category,
                    "source": source,
                    "target_level": target_level,
                    "click_pos": best_click,
                    "card": best_card
                }

            if scroll_idx < max_scrolls - 1:
                # Capture scroll crop before swipe to detect hard-stop motion
                prev_crop = None
                if screen is not None:
                    prev_crop = cv2.cvtColor(screen[mc_y1:mc_y2, mc_x1:mc_x2], cv2.COLOR_BGR2GRAY)

                # Controlled slow, steady touch-drag with anti-click breakout & complete settling pause
                engine._menu_scroll_drag(x_drag, y_start, x_drag, y_end, duration_sec=0.45)
                if not engine._sleep_interruptible(0.65):
                    return {"success": False, "error": "Operation interrupted"}

                # Check pixel motion difference to detect bottom hard-stop
                screen_after = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
                if prev_crop is not None and screen_after is not None:
                    curr_crop = cv2.cvtColor(screen_after[mc_y1:mc_y2, mc_x1:mc_x2], cv2.COLOR_BGR2GRAY)
                    if curr_crop.shape == prev_crop.shape:
                        diff = float(np.mean(np.abs(curr_crop.astype(np.float32) - prev_crop.astype(np.float32))))
                        if diff < 2.5 and scroll_idx >= 3:
                            consecutive_stable += 1
                            if consecutive_stable >= 2:
                                self._log(f"📋 [{scanner_tag}] Menu scroll reached confirmed bottom hard-stop.")
                                break
                        else:
                            consecutive_stable = 0

        # ── Protection 4: Fallback Re-trigger if Target Not Found on Pass 1 ──
        if auto_open and not self.is_stopped():
            self._log(f"ℹ️ [{scanner_tag}] '{target_name}' not detected on initial pass. Re-aligning & re-triggering Overview Menu...")
            engine.deselect_any_selection()
            if engine.open_builder_menu():
                self.switch_to_category_tab(r, category)
                # Second scan pass
                for pass2_idx in range(min(20, max_scrolls)):
                    if self.is_stopped():
                        return {"success": False, "error": "Operation stopped by user"}
                    screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
                    if screen is not None:
                        best_card, best_score, best_click = _scan_cards_in_view(screen)
                        if best_card and best_click:
                            self._log(f"✅ [{scanner_tag}] Found match '{best_card['name']}' after re-trigger! Clicking at {best_click}...")
                            send_click(best_click[0], best_click[1])
                            engine._sleep_interruptible(0.50)
                            return {
                                "success": True,
                                "target": target_name,
                                "matched_name": best_card["name"],
                                "category": category,
                                "source": source,
                                "target_level": target_level,
                                "click_pos": best_click,
                                "card": best_card
                            }
                    if pass2_idx < min(20, max_scrolls) - 1:
                        engine._menu_scroll_drag(x_drag, y_start, x_drag, y_end, duration_sec=0.45)
                        if not engine._sleep_interruptible(0.65):
                            return {"success": False, "error": "Operation interrupted"}

        # ── Protection 5: Clean Deselect on Failure ──
        self._log(f"⚠️ [{scanner_tag}] Could not locate '{target_name}' in {category} list.")
        engine.deselect_any_selection()
        return {
            "success": False,
            "error": f"Target '{target_name}' not found in {category} list.",
            "target": target_name
        }


class BuildingHeroVisionScanner(BaseOverviewMenuScanner):
    """Dedicated scanner for Overview Menu Tab 1: Buildings, Defenses, Traps, Storages, and Heroes."""

    def __init__(self, stop_event=None, logger=None):
        super().__init__(stop_event=stop_event, logger=logger)
        self.category = "buildings"
        self.vocabulary = COC_BUILDINGS

    def select_priority_building(self, slot_index: int = 1, max_scrolls: int = 30, auto_open: bool = True) -> Dict[str, Any]:
        """Locates and selects the highest priority building/hero from PriorityManager."""
        from brain.priority_manager import PriorityManager
        pm = PriorityManager()
        raw_data = pm._load_fallback_raw_data(slot=str(slot_index))
        target_info = pm.get_next_priority_target(str(slot_index), category=self.category, fallback_to_brain=True, raw_data=raw_data)

        if not target_info:
            self._log(f"⚠️ [BuildingHeroScanner] No priority building target found for Slot {slot_index}.")
            return {"success": False, "error": "No building priority target available"}

        return self._scan_and_select(
            scanner_tag="BuildingHeroScanner",
            category=self.category,
            vocabulary=self.vocabulary,
            slot_index=slot_index,
            target_name=target_info.get("name", "").strip(),
            target_level=target_info.get("target_level"),
            source=target_info.get("source", "user_priority"),
            max_scrolls=max_scrolls,
            auto_open=auto_open
        )

    def select_building_or_hero(self, target_name: str, target_level: Optional[int] = None, slot_index: int = 1, max_scrolls: int = 30, auto_open: bool = True) -> Dict[str, Any]:
        """Locates and selects an explicit building or hero name."""
        return self._scan_and_select(
            scanner_tag="BuildingHeroScanner",
            category=self.category,
            vocabulary=self.vocabulary,
            slot_index=slot_index,
            target_name=target_name,
            target_level=target_level,
            source="explicit",
            max_scrolls=max_scrolls,
            auto_open=auto_open
        )


class ArmyLabVisionScanner(BaseOverviewMenuScanner):
    """Dedicated scanner for Overview Menu Tab 2: Army & Laboratory Research (Troops, Spells, Sieges)."""

    def __init__(self, stop_event=None, logger=None):
        super().__init__(stop_event=stop_event, logger=logger)
        self.category = "troops"
        self.vocabulary = HOME_VILLAGE_TROOPS

    def select_priority_troop(self, slot_index: int = 1, max_scrolls: int = 30, auto_open: bool = True) -> Dict[str, Any]:
        """Locates and selects the highest priority army research item from PriorityManager."""
        from brain.priority_manager import PriorityManager
        pm = PriorityManager()
        raw_data = pm._load_fallback_raw_data(slot=str(slot_index))
        target_info = pm.get_next_priority_target(str(slot_index), category=self.category, fallback_to_brain=True, raw_data=raw_data)

        if not target_info:
            self._log(f"⚠️ [ArmyLabScanner] No priority army target found for Slot {slot_index}.")
            return {"success": False, "error": "No army priority target available"}

        return self._scan_and_select(
            scanner_tag="ArmyLabScanner",
            category=self.category,
            vocabulary=self.vocabulary,
            slot_index=slot_index,
            target_name=target_info.get("name", "").strip(),
            target_level=target_info.get("target_level"),
            source=target_info.get("source", "user_priority"),
            max_scrolls=max_scrolls,
            auto_open=auto_open
        )

    def select_army_research(self, target_unit_name: str, target_level: Optional[int] = None, slot_index: int = 1, max_scrolls: int = 30, auto_open: bool = True) -> Dict[str, Any]:
        """Locates and selects an explicit troop, spell, or siege machine."""
        return self._scan_and_select(
            scanner_tag="ArmyLabScanner",
            category=self.category,
            vocabulary=self.vocabulary,
            slot_index=slot_index,
            target_name=target_unit_name,
            target_level=target_level,
            source="explicit",
            max_scrolls=max_scrolls,
            auto_open=auto_open
        )


class HeroPetVisionScanner(BaseOverviewMenuScanner):
    """Dedicated scanner for Overview Menu Tab 4: Hero Pets (Spirit Fox, Phoenix, Diggy, Frosty, etc.)."""

    def __init__(self, stop_event=None, logger=None):
        super().__init__(stop_event=stop_event, logger=logger)
        self.category = "pets"
        self.vocabulary = HERO_PETS

    def select_priority_pet(self, slot_index: int = 1, max_scrolls: int = 30, auto_open: bool = True) -> Dict[str, Any]:
        """Locates and selects the highest priority hero pet from PriorityManager."""
        from brain.priority_manager import PriorityManager
        pm = PriorityManager()
        raw_data = pm._load_fallback_raw_data(slot=str(slot_index))
        target_info = pm.get_next_priority_target(str(slot_index), category=self.category, fallback_to_brain=True, raw_data=raw_data)

        if not target_info:
            self._log(f"⚠️ [HeroPetScanner] No priority pet target found for Slot {slot_index}.")
            return {"success": False, "error": "No pet priority target available"}

        return self._scan_and_select(
            scanner_tag="HeroPetScanner",
            category=self.category,
            vocabulary=self.vocabulary,
            slot_index=slot_index,
            target_name=target_info.get("name", "").strip(),
            target_level=target_info.get("target_level"),
            source=target_info.get("source", "user_priority"),
            max_scrolls=max_scrolls,
            auto_open=auto_open
        )

    def select_pet(self, target_pet_name: str, target_level: Optional[int] = None, slot_index: int = 1, max_scrolls: int = 30, auto_open: bool = True) -> Dict[str, Any]:
        """Locates and selects an explicit hero pet name."""
        return self._scan_and_select(
            scanner_tag="HeroPetScanner",
            category=self.category,
            vocabulary=self.vocabulary,
            slot_index=slot_index,
            target_name=target_pet_name,
            target_level=target_level,
            source="explicit",
            max_scrolls=max_scrolls,
            auto_open=auto_open
        )
