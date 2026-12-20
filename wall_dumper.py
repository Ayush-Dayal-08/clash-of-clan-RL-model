"""
wall_dumper.py — Automated Wall Loot Dumping Engine for Clash of Clans
=======================================================================
Autonomous Builder Base Wall Dumper & Camera Centering Engine:
- State-aware Builder Menu opening with template fallback & already-open detection
- Bottom-of-list scroll detection (handles 1-tier, 2-tier, and multi-tier wall bases)
- Smart Elixir wall tier probing (verifies Elixir button presence for least-cost wall >= 400k)
- Resolution-anchored multi-scale template matching (eliminates small-scale false positives)
- Mean-Absolute-Difference (MAD) price change detection (immune to BlueStacks pixel jitter)
- Post-click price verification + coarse/fine [+10] / [-1] tuning loop
- Multi-pass dump support
- Clean Game Restart & Camera Centering via BlueStacks shortcuts:
  (Ctrl+Shift+1 -> Ctrl+Shift+5 -> CLEAR ALL -> Relaunch CoC -> Wait for village load)
- Thread-safe, stop-event responsive, and headless-ready for integration with autoclicker.py
"""

import os
import time
import threading
import cv2
import numpy as np

from input_sender import (
    send_click,
    send_key_esc,
    send_hotkey_ctrl_shift_1,
    send_hotkey_ctrl_shift_5,
    mouse_down,
    mouse_up,
    set_cursor_pos,
)
from human_mouse import drag_with_curve
from anomaly_detector import get_bluestacks_rect, find_bluestacks_window
from resource_tracker import capture_screen_rect, DIGIT_TEMPLATES, _structural_tiebreak

TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
REFERENCE_HEIGHT = 771.0

# ═══════════════════════════════════════════════════════════════════
#  WALL COST & LEVEL MAPPINGS (Home Village & Builder Base)
# ═══════════════════════════════════════════════════════════════════
# Home Village Wall Costs (supporting up to TH18 / Level 19 walls)
HOME_WALL_COSTS = {
    1: 0,
    2: 1000,
    3: 5000,
    4: 10000,
    5: 20000,
    6: 30000,
    7: 50000,
    8: 75000,
    9: 100000,
    10: 200000,
    11: 500000,
    12: 1000000,
    13: 1500000,
    14: 2000000,
    15: 3000000,
    16: 4000000,
    17: 5000000,
    18: 7000000,
    19: 10000000,
}

HOME_COST_TO_LEVEL = {
    10000000: 19,
    9000000: 19,   # 10% discount on 10M
    8500000: 19,   # 15% discount on 10M
    8000000: 19,   # 20% discount on 10M
    7000000: 18,
    6300000: 18,   # 10% discount on 7M
    5950000: 18,   # 15% discount on 7M
    5600000: 18,   # 20% discount on 7M
    5000000: 17,
    4500000: 17,   # 10% discount on 5M
    4250000: 17,   # 15% discount on 5M
    4000000: 16,
    3600000: 16,   # 10% discount on 4M
    3400000: 16,   # 15% discount on 4M
    3200000: 16,   # 20% discount on 4M
    3000000: 15,
    2700000: 15,   # 10% discount on 3M
    2550000: 15,   # 15% discount on 3M
    2400000: 15,   # 20% discount on 3M
    2000000: 14,
    1800000: 14,   # 10% discount on 2M
    1700000: 14,   # 15% discount on 2M
    1600000: 14,   # 20% discount on 2M
    1500000: 13,
    1350000: 13,   # 10% discount on 1.5M
    1275000: 13,   # 15% discount on 1.5M
    1200000: 13,   # 20% discount on 1.5M
    1000000: 12,
    900000: 12,    # 10% discount on 1M
    850000: 12,    # 15% discount on 1M
    800000: 12,    # 20% discount on 1M
    500000: 11,
    450000: 11,    # 10% discount on 500k
    425000: 11,    # 15% discount on 500k
    400000: 11,    # 20% discount on 500k
    200000: 10,
    180000: 10,    # 10% discount on 200k
    170000: 10,    # 15% discount on 200k
    160000: 10,    # 20% discount on 200k
    100000: 9,
    90000: 9,
    85000: 9,
    80000: 9,
    75000: 8,
    67500: 8,
    63750: 8,
    60000: 8,
    50000: 7,
    45000: 7,
    42500: 7,
    40000: 7,
    30000: 6,
    27000: 6,
    25500: 6,
    24000: 6,
    20000: 5,
    18000: 5,
    17000: 5,
    16000: 5,
    10000: 4,
    9000: 4,
    8500: 4,
    8000: 4,
    5000: 3,
    4500: 3,
    4250: 3,
    4000: 3,
    1000: 2,
    900: 2,
    850: 2,
    800: 2,
    0: 1,
}

def resolve_home_wall_level(price: int) -> int:
    """
    Resolves the wall level for Home Village from a parsed upgrade price.
    Handles exact costs and Gold Pass discounts up to Level 19 (TH18).
    """
    if price in HOME_COST_TO_LEVEL:
        return HOME_COST_TO_LEVEL[price]
    if price >= 8000000:
        return 19
    elif price >= 5600000:
        return 18
    elif price >= 4200000:
        return 17
    elif price >= 3200000:
        return 16
    elif price >= 2400000:
        return 15
    elif price >= 1600000:
        return 14
    elif price >= 1200000:
        return 13
    elif price >= 750000:
        return 12
    elif price >= 350000:
        return 11
    elif price >= 150000:
        return 10
    elif price >= 85000:
        return 9
    elif price >= 60000:
        return 8
    elif price >= 40000:
        return 7
    elif price >= 25000:
        return 6
    elif price >= 15000:
        return 5
    elif price >= 7500:
        return 4
    elif price >= 2500:
        return 3
    elif price >= 500:
        return 2
    else:
        return 1

BUILDER_WALL_COSTS = {
    1: 1000,
    2: 3000,
    3: 10000,
    4: 30000,
    5: 100000,
    6: 200000,
    7: 400000,
    8: 600000,
    9: 800000,
    10: 1000000,
}

BUILDER_COST_TO_LEVEL = {
    1000000: 10,
    800000: 9,
    600000: 8,
    400000: 7,
    200000: 6,
    100000: 5,
    30000: 4,
    10000: 3,
    3000: 2,
    1000: 1,
    # Backward compatibility / legacy variations
    1500000: 10,
    240000: 6,
}

def resolve_builder_wall_level(price: int) -> int:
    """
    Resolves the wall level for Builder Base from a parsed upgrade price.
    """
    if price in BUILDER_COST_TO_LEVEL:
        return BUILDER_COST_TO_LEVEL[price]
    if price >= 900000:
        return 10
    elif price >= 700000:
        return 9
    elif price >= 500000:
        return 8
    elif price >= 300000:
        return 7
    elif price >= 150000:
        return 6
    elif price >= 60000:
        return 5
    elif price >= 20000:
        return 4
    elif price >= 6000:
        return 3
    elif price >= 2000:
        return 2
    else:
        return 1


def load_template(filename: str):
    path = os.path.join(TEMPLATES_DIR, filename)
    if os.path.exists(path):
        return cv2.imread(path)
    return None


class WallDumperEngine:
    def __init__(self, logger=None, stop_event=None, village_mode: str = "builder"):
        """
        :param logger: Optional callable taking a string message (e.g. self._log or print).
        :param stop_event: Optional threading.Event to signal cancellation from parent.
        :param village_mode: Active village mode ("home" for Home Village, "builder" for Builder Base).
        """
        self.logger = logger
        self.stop_event = stop_event
        self.village_mode = village_mode
        self.internal_stop_event = threading.Event()
        self.stop_requested = False

        # Load all required templates
        self.tmpl_plus10 = load_template("btn_plus10.png")
        self.tmpl_minus1 = load_template("btn_minus1.png")
        self.tmpl_plus1 = load_template("btn_plus1.png")
        self.tmpl_badge_plus10 = load_template("badge_plus10.png")
        self.tmpl_badge_minus1 = load_template("badge_minus1.png")
        self.tmpl_text_remove_wall = load_template("text_remove_wall.png")
        self.tmpl_text_add_wall = load_template("text_add_wall.png")
        self.tmpl_upgrade_more = load_template("btn_upgrade_more.png")
        self.tmpl_text_upgrade_more = load_template("text_upgrade_more.png")
        self.tmpl_icon_plus_more = load_template("icon_plus_more.png")
        self.tmpl_close = load_template("btn_menu_close.png")
        self.tmpl_word_wall = load_template("word_wall.png")
        self.tmpl_upgrade_gold = load_template("btn_upgrade_gold.png")
        self.tmpl_upgrade_elixir = load_template("btn_upgrade_elixir.png")
        self.tmpl_upgrade = load_template("btn_upgrade.png")
        self.tmpl_text_upgrade = load_template("text_upgrade.png")
        self.tmpl_hammers_upgrade = load_template("hammers_upgrade.png")
        self.tmpl_build_hammer = load_template("btn_build_hammer.png")
        self.tmpl_btn_clear_all = load_template("btn_clear_all.png")
        self.tmpl_app_coc = load_template("app_clash_of_clans.png")
        self.tmpl_text_coc = load_template("text_clash_of_clans.png")
        self.tmpl_menu_elixir_drop = load_template("menu_elixir_drop.png")
        self.tmpl_btn_okay = load_template("btn_okay.png")
        self.tmpl_word_okay = load_template("word_okay.png")
        self.tmpl_dialog_upgrade_walls = load_template("dialog_upgrade_walls.png")

        # Wall level icon templates (Home Village Levels 19-14 & Builder Base Levels 9-5)
        self.tmpl_wall_lvl19 = load_template("icon_wall_lvl19.png")
        self.tmpl_wall_lvl18 = load_template("icon_wall_lvl18.png")
        self.tmpl_wall_lvl17 = load_template("icon_wall_lvl17.png")
        self.tmpl_wall_lvl16 = load_template("icon_wall_lvl16.png")
        self.tmpl_wall_lvl15 = load_template("icon_wall_lvl15.png")
        self.tmpl_wall_lvl14 = load_template("icon_wall_lvl14.png")
        self.tmpl_wall_lvl9 = load_template("icon_wall_lvl9.png")
        self.tmpl_wall_lvl8 = load_template("icon_wall_lvl8.png")
        self.tmpl_wall_lvl7 = load_template("icon_wall_lvl7.png")
        self.tmpl_wall_lvl6 = load_template("icon_wall_lvl6.png")
        self.tmpl_wall_lvl5 = load_template("icon_wall_lvl5.png")
        self.wall_level_templates = {
            19: self.tmpl_wall_lvl19,
            18: self.tmpl_wall_lvl18,
            17: self.tmpl_wall_lvl17,
            16: self.tmpl_wall_lvl16,
            15: self.tmpl_wall_lvl15,
            14: self.tmpl_wall_lvl14,
            9: self.tmpl_wall_lvl9,
            8: self.tmpl_wall_lvl8,
            7: self.tmpl_wall_lvl7,
            6: self.tmpl_wall_lvl6,
            5: self.tmpl_wall_lvl5,
        }

    def _log(self, msg: str):
        if self.logger:
            try:
                self.logger(msg)
                return
            except Exception:
                pass
        try:
            print(f"[{time.strftime('%H:%M:%S')}] {msg}")
        except UnicodeEncodeError:
            print(f"[{time.strftime('%H:%M:%S')}] {msg.encode('ascii', 'replace').decode('ascii')}")

    def request_stop(self):
        self.stop_requested = True
        self.internal_stop_event.set()

    def reset_stop(self):
        self.stop_requested = False
        self.internal_stop_event.clear()

    def is_stopped(self) -> bool:
        if self.stop_requested:
            return True
        if self.internal_stop_event.is_set():
            return True
        if self.stop_event is not None and self.stop_event.is_set():
            return True
        return False

    def _sleep_interruptible(self, seconds: float) -> bool:
        if self.is_stopped():
            return False
        # Event wait allows instantaneous 0ms thread interruption
        ev = self.stop_event or self.internal_stop_event
        if ev:
            triggered = ev.wait(timeout=seconds)
            return not (triggered or self.is_stopped())
        end_time = time.time() + seconds
        while time.time() < end_time:
            if self.is_stopped():
                return False
            time.sleep(min(0.02, max(0.0, end_time - time.time())))
        return not self.is_stopped()

    def deselect_any_selection(self):
        """Dismisses any active dialog/selection using ESC and clicks empty ocean cliff ground."""
        r = self._get_rect()
        if not r:
            return
        # 1. Send ESC to dismiss any active dialog, menu, or selection
        try:
            send_key_esc()
        except Exception:
            pass
        self._sleep_interruptible(0.15)

        # 2. Click safe empty ocean/cliff ground calibrated from user sequence: rel (0.1085, 0.2413) ~ (255, 285)
        cx = int(r["x"] + r["w"] * 0.1085)
        cy = int(r["y"] + r["h"] * 0.2413)
        self._log(f"🖱 Clicking empty ground at ({cx}, {cy}) to clear any selection...")
        send_click(cx, cy)
        self._sleep_interruptible(0.35)

    def _get_rect(self):
        rect = get_bluestacks_rect()
        if not rect:
            self._log("❌ BlueStacks window not found! Please ensure BlueStacks is running.")
            return None
        hwnd = find_bluestacks_window()
        title = ""
        if hwnd:
            try:
                import ctypes
                buf = ctypes.create_unicode_buffer(512)
                ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
                title = buf.value
            except Exception:
                pass
        r = {"x": rect[0], "y": rect[1], "w": rect[2], "h": rect[3]}
        if not hasattr(self, "_logged_window_rect") or self._logged_window_rect != rect:
            self._logged_window_rect = rect
            self._log(f"🖥️ BlueStacks Window: '{title}' at ({r['x']}, {r['y']}) [{r['w']}x{r['h']}]")
        return r

    def _focus_bluestacks(self):
        hwnd = find_bluestacks_window()
        if hwnd:
            try:
                import ctypes
                ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                ctypes.windll.user32.SetForegroundWindow(hwnd)
                time.sleep(0.08)
            except Exception:
                pass

    def _get_base_scale(self, r: dict) -> float:
        return max(0.5, min(2.5, r["h"] / REFERENCE_HEIGHT))

    def _match_template_multiscale(
        self, screen_crop, template, threshold=0.70, base_scale=1.0, scale_spread=0.48, num_steps=19
    ):
        if screen_crop is None or template is None:
            return None
        crop_h, crop_w = screen_crop.shape[:2]
        scales = np.linspace(base_scale * (1.0 - scale_spread), base_scale * (1.0 + scale_spread), num_steps)

        best_v, best_loc, best_tw, best_th, best_s = 0.0, None, 0, 0, base_scale
        for s in scales:
            tw = int(template.shape[1] * s)
            th = int(template.shape[0] * s)
            if th >= crop_h or tw >= crop_w or tw < 12 or th < 10:
                continue
            interp = cv2.INTER_AREA if s < 1.0 else cv2.INTER_LINEAR
            t = cv2.resize(template, (tw, th), interpolation=interp)
            res = cv2.matchTemplate(screen_crop, t, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if max_val > best_v:
                best_v = float(max_val)
                best_loc = max_loc
                best_tw, best_th = tw, th
                best_s = float(s)

        if best_v >= threshold and best_loc is not None:
            cx = best_loc[0] + best_tw // 2
            cy = best_loc[1] + best_th // 2
            return (cx, cy, best_v, best_tw, best_th, best_s)
        return None

    def _is_builder_menu_open(self, r: dict, screen=None) -> bool:
        if screen is None:
            screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if screen is None or self.tmpl_close is None:
            return False

        base_scale = self._get_base_scale(r)
        cx = int(r["w"] * 0.82)
        cy = int(r["h"] * 0.01)
        cw = int(r["w"] * 0.17)
        ch = int(r["h"] * 0.18)
        crop_close = screen[cy:cy + ch, cx:cx + cw]
        match = self._match_template_multiscale(
            crop_close, self.tmpl_close, threshold=0.65, base_scale=base_scale, scale_spread=0.48, num_steps=19
        )
        return match is not None

    def _parse_price_from_row(self, row_crop: np.ndarray) -> tuple:
        """
        Extracts numeric upgrade price and resource icon presence (purple elixir / yellow gold)
        from a menu row crop using topological hole analysis and Supercell font templates.
        Returns: (price: Optional[int], has_purple: bool, has_yellow: bool)
        """
        if row_crop is None or row_crop.size == 0:
            return None, False, False

        h, w = row_crop.shape[:2]
        # 1. Resource icon color detection (right edge: 70% to 100%)
        right_edge = row_crop[:, int(w * 0.70):]
        has_purple = False
        has_yellow = False
        icon_min_x = w

        if right_edge.size > 0:
            hsv = cv2.cvtColor(right_edge, cv2.COLOR_BGR2HSV)
            purple_mask = cv2.inRange(hsv, np.array([120, 70, 70]), np.array([165, 255, 255]))
            yellow_mask = cv2.inRange(hsv, np.array([15, 100, 100]), np.array([38, 255, 255]))
            p_count = int(np.count_nonzero(purple_mask))
            y_count = int(np.count_nonzero(yellow_mask))
            if p_count >= 12 and p_count > y_count:
                has_purple = True
                _, xs = np.where(purple_mask)
                if len(xs) > 0:
                    icon_min_x = int(w * 0.70) + int(xs.min())
            elif y_count >= 12:
                has_yellow = True
                _, xs = np.where(yellow_mask)
                if len(xs) > 0:
                    icon_min_x = int(w * 0.70) + int(xs.min())

        # 2. White digit extraction (from 45% width up to icon boundary)
        gray = cv2.cvtColor(row_crop, cv2.COLOR_BGR2GRAY)
        x_start = int(w * 0.45)
        x_end = min(w, icon_min_x - 2)
        cost_crop = gray[:, x_start:x_end]
        thresh = (cost_crop > 190).astype(np.uint8) * 255
        num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(thresh)

        raw_comps = []
        for lbl in range(1, num_labels):
            x, y, bw, bh, area = stats[lbl]
            if 8 <= bh <= 28 and 3 <= bw <= 28 and area >= 16:
                raw_comps.append((x + x_start, y, bw, bh, area))

        if not raw_comps:
            return None, has_purple, has_yellow

        y_vals = [c[1] for c in raw_comps]
        med_y = np.median(y_vals)
        comps = [c for c in raw_comps if abs(c[1] - med_y) <= 4]
        comps.sort(key=lambda c: c[0])

        clusters = []
        curr = []
        for c in comps:
            if not curr:
                curr.append(c)
            else:
                prev = curr[-1]
                gap = c[0] - (prev[0] + prev[2])
                if gap <= 18:
                    curr.append(c)
                else:
                    clusters.append(curr)
                    curr = [c]
        if curr:
            clusters.append(curr)

        if not clusters:
            return None, has_purple, has_yellow

        main_cluster = max(clusters, key=lambda cl: len(cl))
        if len(main_cluster) < 4:
            return None, has_purple, has_yellow

        digits = []
        for x, y, bw, bh, _ in main_cluster:
            char_patch = thresh[y:y + bh, x - x_start:x - x_start + bw]

            # Hole topology to restrict candidate digits
            contours, hierarchy = cv2.findContours(char_patch, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
            holes = 0
            hole_cy = 0.5
            if hierarchy is not None:
                for c_idx, h_info in enumerate(hierarchy[0]):
                    if h_info[3] != -1:
                        holes += 1
                        M = cv2.moments(contours[c_idx])
                        if M["m00"] > 0:
                            hole_cy = ((M["m01"] / M["m00"]) - 1) / float(bh)

            if holes >= 2:
                allowed = {"8"}
            elif holes == 1:
                if hole_cy > 0.62:
                    allowed = {"6", "0"}
                elif hole_cy < 0.32:
                    allowed = {"9", "4", "0"}
                else:
                    allowed = {"0", "4", "6", "9"}
            else:
                allowed = {"1", "2", "3", "5", "7"}

            best_d = "?"
            best_score = -1.0
            sec_d = "?"
            sec_score = -1.0

            for d in allowed:
                tmpl = DIGIT_TEMPLATES[d]
                th, tw = tmpl.shape
                scaled_tw = max(1, int(round(tw * (bh / float(th)))))
                scaled_tmpl = cv2.resize(tmpl, (scaled_tw, bh), interpolation=cv2.INTER_NEAREST)
                cw = max(bw, scaled_tw) + 4
                ch = bh + 4
                p_char = np.zeros((ch, cw), dtype=np.uint8)
                p_tmpl = np.zeros((ch, cw), dtype=np.uint8)
                p_char[2:2 + bh, (cw - bw) // 2:(cw - bw) // 2 + bw] = char_patch
                p_tmpl[2:2 + bh, (cw - scaled_tw) // 2:(cw - scaled_tw) // 2 + scaled_tw] = scaled_tmpl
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
                best_d = _structural_tiebreak(char_patch, best_d, sec_d, best_score, sec_score)

            if best_d != "?":
                digits.append(best_d)

        s = "".join(digits)
        price = int(s) if s.isdigit() and len(s) >= 4 else None
        return price, has_purple, has_yellow

    def _find_all_visible_walls(self):
        """
        Scans 'Buildings & Heroes' column for all 'Wall' rows.
        Returns a sorted list (top to bottom = highest cost to lowest cost).
        Detects exact price via digit recognizer, Wall Level, and Elixir/Gold resource indicator.
        Supports all wall levels up to TH17 (Level 18).
        """
        r = self._get_rect()
        if not r or self.tmpl_word_wall is None:
            return []

        screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if screen is None:
            return []

        menu_x1 = int(r["w"] * 0.68)
        menu_x2 = int(r["w"] * 0.985)
        menu_y1 = int(r["h"] * 0.08)
        menu_y2 = int(r["h"] * 0.88)
        menu_crop = screen[menu_y1:menu_y2, menu_x1:menu_x2]
        crop_h = menu_crop.shape[0]

        base_scale = self._get_base_scale(r)
        scales = np.linspace(base_scale * 0.85, base_scale * 1.15, 11)

        best_matches = []
        tol = max(16, int(22 * base_scale))

        for s in scales:
            tw = int(self.tmpl_word_wall.shape[1] * s)
            th = int(self.tmpl_word_wall.shape[0] * s)
            if th >= crop_h or tw >= menu_crop.shape[1] or tw < 12 or th < 10:
                continue
            interp = cv2.INTER_AREA if s < 1.0 else cv2.INTER_LINEAR
            tmpl_s = cv2.resize(self.tmpl_word_wall, (tw, th), interpolation=interp)
            res = cv2.matchTemplate(menu_crop, tmpl_s, cv2.TM_CCOEFF_NORMED)
            locs = np.where(res >= 0.78)

            for pt in zip(*locs[::-1]):
                score = float(res[pt[1], pt[0]])
                found = False
                for m in best_matches:
                    if abs(pt[1] - m["y"]) < tol:
                        found = True
                        if score > m["score"]:
                            m["score"] = score
                            m["y"] = pt[1]
                            m["x"] = pt[0]
                            m["scale"] = float(s)
                        break
                if not found:
                    best_matches.append({"y": pt[1], "x": pt[0], "score": score, "scale": float(s)})

        best_matches.sort(key=lambda m: m["y"])

        walls = []
        is_home = (getattr(self, "village_mode", "home") == "home")
        cost_map = HOME_COST_TO_LEVEL if is_home else BUILDER_COST_TO_LEVEL
        cost_table = HOME_WALL_COSTS if is_home else BUILDER_WALL_COSTS

        for i, m in enumerate(best_matches):
            s = m["scale"]
            cx = r["x"] + menu_x1 + m["x"] + int(60 * s)
            cy = r["y"] + menu_y1 + m["y"] + int(18 * s)

            # Detect Wall Level from the icon area to the left of 'Wall'
            patch_x1 = max(0, int(m["x"] - 60 * s))
            patch_x2 = min(menu_crop.shape[1], int(m["x"] - 4 * s))
            patch_y1 = max(0, int(m["y"] - 15 * s))
            patch_y2 = min(crop_h, int(m["y"] + 48 * s))
            icon_patch = menu_crop[patch_y1:patch_y2, patch_x1:patch_x2]

            detected_lvl = None
            best_lvl_score = 0.0

            if icon_patch.size > 0:
                for lvl, tmpl_lvl in self.wall_level_templates.items():
                    if tmpl_lvl is None:
                        continue
                    for ls in np.linspace(s * 0.88, s * 1.12, 5):
                        tw = int(tmpl_lvl.shape[1] * ls)
                        th = int(tmpl_lvl.shape[0] * ls)
                        if th <= icon_patch.shape[0] and tw <= icon_patch.shape[1]:
                            t = cv2.resize(tmpl_lvl, (tw, th))
                            res = cv2.matchTemplate(icon_patch, t, cv2.TM_CCOEFF_NORMED)
                            _, max_v, _, _ = cv2.minMaxLoc(res)
                            if max_v > best_lvl_score:
                                best_lvl_score = max_v
                                detected_lvl = lvl

            if best_lvl_score < 0.70:
                detected_lvl = None

            # Parse upgrade price and resource icon colors directly from row crop
            row_y1 = max(0, int(m["y"] - 12 * s))
            row_y2 = min(crop_h, int(m["y"] + 50 * s))
            row_crop = menu_crop[row_y1:row_y2, :]
            parsed_price, has_purple, has_yellow = self._parse_price_from_row(row_crop)

            # If template didn't match with high confidence, infer level from parsed price
            if detected_lvl is None and parsed_price:
                if parsed_price >= 2000000 or is_home:
                    detected_lvl = resolve_home_wall_level(parsed_price)
                else:
                    detected_lvl = resolve_builder_wall_level(parsed_price)

            # Determine Elixir eligibility:
            # In Home Village: Level 5+ (costs >= 20,000) supports Elixir
            # In Builder Base: Level 7+ (costs >= 400,000) supports Elixir
            if has_purple:
                has_elixir = True
            elif has_yellow:
                if is_home or (parsed_price and parsed_price >= 2000000):
                    has_elixir = (parsed_price is not None and parsed_price >= 20000) or (detected_lvl is not None and detected_lvl >= 5)
                else:
                    has_elixir = (parsed_price is not None and parsed_price >= 400000) or (detected_lvl is not None and detected_lvl >= 7)
            elif is_home:
                has_elixir = (parsed_price is None) or (parsed_price >= 20000) or (detected_lvl is not None and detected_lvl >= 5)
            else:
                has_elixir = (parsed_price is None) or (parsed_price >= 400000) or (detected_lvl is not None and detected_lvl >= 7)

            # Establish price
            if parsed_price is not None:
                price = parsed_price
            elif detected_lvl is not None and detected_lvl in cost_table:
                price = cost_table[detected_lvl]
            elif is_home:
                price = 2000000 if has_elixir else 10000
            else:
                price = 400000 if has_elixir else 200000

            res_desc = "Gold + Elixir" if has_elixir else "Gold Only"

            walls.append({
                "rank": i + 1,
                "click_x": cx,
                "click_y": cy,
                "menu_y": m["y"],
                "menu_rel_y": m["y"] / float(max(1, crop_h)),
                "score": m["score"],
                "scale": m["scale"],
                "detected_level": detected_lvl,
                "level_score": best_lvl_score,
                "has_elixir": has_elixir,
                "resource": res_desc,
                "price": price,
            })

        return walls

    # ═══════════════════════════════════════════════════════════════════
    #  STEP 1: OPEN BUILDER MENU
    # ═══════════════════════════════════════════════════════════════════

    def open_builder_menu(self, sort_by_cost: bool = False) -> bool:
        if self.is_stopped():
            return False
        r = self._get_rect()
        if not r:
            return False

        # 1. Check if Builder Menu is ALREADY open
        screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if self._is_builder_menu_open(r, screen):
            self._log("✅ Builder Menu is already open!")
            if sort_by_cost:
                self.sort_builder_menu_by_cost()
            return True

        base_scale = self._get_base_scale(r)
        # Calibrated default Build Hammer position from user sequence: (1496, 835) -> rel (0.9050, 0.8586)
        bx = int(r["x"] + r["w"] * 0.9050)
        by = int(r["y"] + r["h"] * 0.8586)

        # 2. Locate Build Hammer in bottom-right corner (tight crop: x>=0.83, y>=0.78)
        # Avoids center action bar (Gem mine/wall action buttons)
        hammer_found = False
        rx1, ry1 = int(r["w"] * 0.83), int(r["h"] * 0.78)
        if screen is not None and self.tmpl_build_hammer is not None:
            crop_br = screen[ry1:, rx1:]
            match = self._match_template_multiscale(
                crop_br, self.tmpl_build_hammer, threshold=0.75, base_scale=base_scale, scale_spread=0.35, num_steps=15
            )
            if match:
                cand_bx = r["x"] + rx1 + match[0]
                cand_by = r["y"] + ry1 + match[1]
                # Enforce physical bottom-right bounds (rel_x >= 0.85, rel_y >= 0.80)
                if (cand_bx - r["x"]) / r["w"] >= 0.85 and (cand_by - r["y"]) / r["h"] >= 0.80:
                    bx, by = cand_bx, cand_by
                    hammer_found = True
                    self._log(f"🔍 Matched Build Hammer at ({bx}, {by}) [Score: {match[2]:.2f}]")

        # 3. If Build Hammer not visible or obscured, deselect any active building/wall and re-scan
        if not hammer_found:
            self._log("ℹ️ Build Hammer not visible or obscured (building/wall may be selected). Deselecting...")
            self.deselect_any_selection()
            if self.is_stopped():
                return False
            screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            if screen is not None and self.tmpl_build_hammer is not None:
                crop_br = screen[ry1:, rx1:]
                match = self._match_template_multiscale(
                    crop_br, self.tmpl_build_hammer, threshold=0.75, base_scale=base_scale, scale_spread=0.35, num_steps=15
                )
                if match:
                    cand_bx = r["x"] + rx1 + match[0]
                    cand_by = r["y"] + ry1 + match[1]
                    if (cand_bx - r["x"]) / r["w"] >= 0.85 and (cand_by - r["y"]) / r["h"] >= 0.80:
                        bx, by = cand_bx, cand_by
                        hammer_found = True
                        self._log(f"🔍 Matched Build Hammer after deselect at ({bx}, {by}) [Score: {match[2]:.2f}]")

        if not hammer_found:
            self._log(f"📍 Using calibrated Build button position at ({bx}, {by})")

        # 4. Click Build button and strictly verify Builder Menu opens
        for attempt in range(1, 3):
            if self.is_stopped():
                return False
            self._log(f"🖱 Clicking Build button at ({bx}, {by}) (Attempt {attempt}/2)...")
            send_click(bx, by)
            if not self._sleep_interruptible(1.0):
                return False

            if self._is_builder_menu_open(r):
                self._log("✅ Builder Menu opened successfully! ('[✕]' close button verified)")
                if sort_by_cost:
                    self.sort_builder_menu_by_cost()
                return True

            # If not open on attempt 1, deselect any accidental selection and retry with calibrated coords
            self._log("⚠️ Builder Menu did not open on attempt 1. Deselecting and retrying...")
            self.deselect_any_selection()
            bx = int(r["x"] + r["w"] * 0.9050)
            by = int(r["y"] + r["h"] * 0.8586)

        self._log("❌ Could not open Builder Menu! (Close button not verified)")
        return False

    def sort_builder_menu_by_cost(self) -> bool:
        """
        Sorts the open Builder Menu by minimum cost (Ascending),
        matching the calibrated user sequence (Op 2, 3, 4):
        - Op 2: Click Sort button at rel (0.7593, 0.0651) [~ (1269, 128)]
        - Op 3: Click 'Cost: Min (Ascending)' at rel (0.5558, 0.6577) [~ (952, 656)]
        - Op 4: Dismiss sort popup back to sorted list with ESC / back hotkey
        """
        if self.is_stopped():
            return False
        r = self._get_rect()
        if not r:
            return False

        if not self._is_builder_menu_open(r):
            self._log("⚠️ Builder Menu is not open; cannot sort.")
            return False

        sort_x = int(r["x"] + r["w"] * 0.7593)
        sort_y = int(r["y"] + r["h"] * 0.0651)
        self._log(f"🖱 Clicking Sort button at ({sort_x}, {sort_y})...")
        send_click(sort_x, sort_y)
        if not self._sleep_interruptible(0.4):
            return False

        cost_min_x = int(r["x"] + r["w"] * 0.5558)
        cost_min_y = int(r["y"] + r["h"] * 0.6577)
        self._log(f"🖱 Selecting 'Cost: Min (Ascending)' at ({cost_min_x}, {cost_min_y})...")
        send_click(cost_min_x, cost_min_y)
        if not self._sleep_interruptible(0.3):
            return False

        # Dismiss sort dropdown back to sorted Builder Menu
        try:
            send_key_esc()
        except Exception:
            pass
        self._sleep_interruptible(0.35)
        self._log("✅ Builder Menu sorted by Cost Min (Ascending).")
        return True

    # ═══════════════════════════════════════════════════════════════════
    #  STEP 2: SCAN FULL MENU TO REVEAL ALL WALLS
    # ═══════════════════════════════════════════════════════════════════

    def _menu_scroll_drag(
        self, start_x: int, start_y: int, end_x: int, end_y: int, duration_sec: float = 0.40
    ) -> None:
        """
        Executes a controlled touch-scroll drag specifically tuned for the Clash of Clans Builder Menu:
        1. Touch-Down & Immediate Breakout:
           Immediately moves cursor by 12px within 12ms to exceed Android touch slop (>8px),
           forcing Android's ViewGroup to intercept as an ACTION_MOVE (scroll) and cancelling
           any click/tap events on building cards or upgrade buttons.
        2. Smooth, Controlled Drag:
           Interpolates smoothly along the path over ~400ms at natural reading speed (no hypersonic fling).
        3. Zero-Velocity Release:
           Decelerates to a complete stop and holds stationary for 60ms before mouse_up,
           ensuring Android's velocity tracker sees 0 px/s (ZERO inertial momentum / NO fling).
        """
        set_cursor_pos(start_x, start_y)
        time.sleep(0.02)

        dy = end_y - start_y
        dx = end_x - start_x
        sign_y = 1 if dy > 0 else -1
        sign_x = 1 if dx > 0 else (-1 if dx < 0 else 0)

        try:
            # 1. Touch down
            mouse_down(start_x, start_y, button="left")

            # 2. Anti-click breakout: Move immediately past Android touch slop (12px in 12ms)
            slop_steps = 4
            slop_dist = min(14, max(4, abs(dy) // 3))
            cur_x = start_x
            cur_y = start_y
            for i in range(1, slop_steps + 1):
                cur_y = start_y + int(sign_y * (slop_dist * (i / float(slop_steps))))
                cur_x = start_x + int(sign_x * ((slop_dist // 2) * (i / float(slop_steps))))
                set_cursor_pos(cur_x, cur_y)
                time.sleep(0.003)

            # 3. Smooth interpolation to destination with ease-out cubic curve
            remaining_dy = end_y - cur_y
            remaining_dx = end_x - cur_x
            drag_start_x = cur_x
            drag_start_y = cur_y
            steps = max(20, min(36, int(abs(dy) / 6)))
            step_delay = max(0.008, (duration_sec - 0.08) / steps)

            for step in range(1, steps + 1):
                t = step / float(steps)
                # Cubic ease-out: smooth deceleration toward destination
                ease = 1.0 - (1.0 - t) ** 3
                px = int(drag_start_x + remaining_dx * ease)
                py = int(drag_start_y + remaining_dy * ease)
                set_cursor_pos(px, py)
                time.sleep(step_delay)

            # 4. Zero-velocity release:
            # Hold stationary at the exact endpoint for 60ms so Android sees velocity = 0 (eliminates fling).
            set_cursor_pos(end_x, end_y)
            time.sleep(0.06)

        finally:
            mouse_up(end_x, end_y, button="left")
            time.sleep(0.04)

    def scroll_to_walls(self) -> bool:
        r = self._get_rect()
        if not r:
            return False

        # 1. Ensure Builder Menu is open and verified
        if not self._is_builder_menu_open(r):
            self.deselect_any_selection()
            if not self.open_builder_menu():
                return False

        self._log("📜 Scanning and scrolling 'Buildings & Heroes' to reveal all wall tiers...")

        # Drag coordinates tuned for the Builder Menu:
        # X: 0.81 * width is in the safe column between building text and price badge
        x_drag = int(r["x"] + r["w"] * 0.81)

        # Scroll distance: ~28% of window height (scrolls ~2.5 - 3 building cards per swipe)
        # Stays well within the scrollable content area (from 0.65 to 0.37)
        drag_dist = int(r["h"] * 0.28)
        y_start = int(r["y"] + r["h"] * 0.65)
        y_end = y_start - drag_dist  # Drag UP to scroll list DOWN

        # Crop coordinates for detecting bottom hard-stop motion
        mc_x1 = int(r["w"] * 0.72)
        mc_x2 = int(r["w"] * 0.94)
        mc_y1 = int(r["h"] * 0.25)
        mc_y2 = int(r["h"] * 0.70)

        walls = self._find_all_visible_walls()
        if len(walls) > 0:
            self._log(f"🛑 [HARD STOP] Wall row already visible in Builder Menu! Found {len(walls)} wall tier(s). Stopping scroll immediately.")
            return True

        scroll_attempts = 0
        consecutive_stable = 0
        max_scrolls = 40  # Increased to 40 for long building upgrade lists (TH16/TH17)

        while scroll_attempts < max_scrolls and not self.is_stopped():
            prev_positions = [w["menu_y"] for w in walls]

            # Capture menu crop before scrolling to detect motion
            screen_before = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            prev_crop = None
            if screen_before is not None:
                prev_crop = cv2.cvtColor(screen_before[mc_y1:mc_y2, mc_x1:mc_x2], cv2.COLOR_BGR2GRAY)

            scroll_attempts += 1
            self._log(f"↔ Scrolling menu list down (drag #{scroll_attempts}/{max_scrolls})...")
            self._menu_scroll_drag(x_drag, y_start, x_drag, y_end, duration_sec=0.36)

            # Safety guard: Check if an accidental tap closed the Builder Menu or opened another building dialog!
            if not self._is_builder_menu_open(r):
                self._log("⚠️ Builder Menu closed or building dialog opened during scroll! Re-aligning...")
                self.deselect_any_selection()
                if not self.open_builder_menu():
                    return False

            if not self._sleep_interruptible(0.35):
                return False

            walls = self._find_all_visible_walls()
            curr_positions = [w["menu_y"] for w in walls]
            self._log(f"   • Visible walls count: {len(walls)}")

            # 🛑 HARD STOP ON FIRST WALL FOUND:
            # As soon as the first wall row appears in the Builder Menu, stop scrolling immediately!
            if len(walls) > 0:
                self._log(f"🛑 [HARD STOP] Found first wall row on scroll #{scroll_attempts}! Stopping scroll immediately.")
                break

            is_stable = False
            # Check hard-stop signal A: If positions didn't shift by > 5px
            if prev_positions and len(prev_positions) == len(curr_positions):
                max_shift = max(abs(c - p) for c, p in zip(curr_positions, prev_positions))
                if max_shift < 6:
                    is_stable = True

            # Check hard-stop signal B: Pixel difference of menu content before and after scroll
            screen_after = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            if prev_crop is not None and screen_after is not None:
                curr_crop = cv2.cvtColor(screen_after[mc_y1:mc_y2, mc_x1:mc_x2], cv2.COLOR_BGR2GRAY)
                if curr_crop.shape == prev_crop.shape:
                    diff = float(np.mean(np.abs(curr_crop.astype(np.float32) - prev_crop.astype(np.float32))))
                    if diff < 2.5:
                        is_stable = True

            # Require at least 2 consecutive stable swipes before stopping at hard-stop
            if is_stable and scroll_attempts >= 4:
                consecutive_stable += 1
                if consecutive_stable >= 2:
                    self._log("   • Menu scroll reached confirmed bottom hard-stop.")
                    break
            else:
                consecutive_stable = 0

        # If no walls found after scrolling down, attempt one gentle scroll UP (drag DOWN) to re-align
        if len(walls) == 0 and not self.is_stopped():
            self._log("ℹ️ Re-aligning list (gentle pull back)...")
            y_up_start = int(r["y"] + r["h"] * 0.38)
            y_up_end = y_up_start + int(drag_dist * 0.75)
            self._menu_scroll_drag(x_drag, y_up_start, x_drag, y_up_end, duration_sec=0.36)

            if not self._is_builder_menu_open(r):
                self._log("⚠️ Builder Menu closed during scroll back. Re-aligning...")
                self.deselect_any_selection()
                self.open_builder_menu()

            if not self._sleep_interruptible(0.35):
                return False
            walls = self._find_all_visible_walls()

        if len(walls) > 0:
            self._log(f"✅ Wall list revealed! Found {len(walls)} wall tier(s).")
            return True
        else:
            self._log("❌ No wall tiers found after scrolling.")
            # Clear any accidental building dialog before returning
            self.deselect_any_selection()
            return False

    # ═══════════════════════════════════════════════════════════════════
    #  STEP 3: SELECT LEAST COST WALL
    # ═══════════════════════════════════════════════════════════════════

    def _wait_for_upgrade_ui(self, r: dict, timeout: float = 2.0):
        end_t = time.time() + timeout
        half_h = int(r["h"] * 0.20)
        base_scale = self._get_base_scale(r)
        while time.time() < end_t and not self.is_stopped():
            screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            if screen is not None:
                btns = self._find_upgrade_buttons(screen[half_h:, :], base_scale=base_scale)
                if btns:
                    return btns
            time.sleep(0.2)
        return []

    def find_cheapest_wall_gold(self, select: bool = True, auto_open: bool = False, scroll: bool = True):
        """
        Finds the least cost wall tier in the Builder Menu for Gold dumping.
        In Clash of Clans, lower cost / lower level walls are sorted towards the bottom.
        :param select: If True, clicks the wall row to select it on the village map.
        :param auto_open: If True, automatically opens Builder Menu if not open.
                          If False (default for custom sequence actions), assumes menu is already open.
        :param scroll: If True (default), scrolls the menu list down to reveal all wall tiers.
        :return: Wall dictionary if found, else None.
        """
        if self.stop_event is not None and not self.stop_event.is_set():
            self.stop_requested = False
            self.internal_stop_event.clear()
        if self.is_stopped():
            return None
        r = self._get_rect()
        if not r:
            return None

        self._log("🪙 [Gold Wall Search] Scanning Builder Menu for CHEAPEST wall...")

        # 1. Open Builder Menu only if auto_open is True
        if auto_open:
            if not self._is_builder_menu_open(r):
                self.deselect_any_selection()
                if not self.open_builder_menu():
                    self._log("❌ Could not open Builder Menu for Gold wall search.")
                    return None

        # 2. Scroll the menu list down to reveal lower level walls at the bottom
        if scroll:
            if not self.scroll_to_walls():
                self._log("⚠️ Could not scroll to reveal wall list, checking visible items...")

        walls = self._find_all_visible_walls()
        if not walls and auto_open:
            self._log("ℹ️ No walls detected in view; attempting to reopen Builder Menu...")
            self.deselect_any_selection()
            if self.open_builder_menu():
                if scroll:
                    self.scroll_to_walls()
                walls = self._find_all_visible_walls()

        if not walls:
            self._log("❌ No walls detected in the Builder Menu!")
            if auto_open:
                self.deselect_any_selection()
            return None

        # Lowest cost wall tier:
        # Sort by price ascending (cheapest first); tie-break by detected level or rank
        cheapest = min(
            walls,
            key=lambda w: (
                w.get("price", 999999999),
                w.get("detected_level") if w.get("detected_level") is not None else 99,
                -w["rank"]
            )
        )

        lvl_str = f"Level {cheapest['detected_level']}" if cheapest.get("detected_level") else f"Rank #{cheapest['rank']}"
        cost_txt = f", Cost: {cheapest['price']:,}" if cheapest.get("price") is not None else ""
        self._log(f"🪙 Found Cheapest Wall for Gold: {lvl_str} (Rank #{cheapest['rank']}{cost_txt}) at ({cheapest['click_x']}, {cheapest['click_y']})")

        if select:
            c_cost_txt = f", Cost: {cheapest['price']:,}" if cheapest.get("price") is not None else ""
            self._log(f"🖱 Selecting Gold wall ({lvl_str}{c_cost_txt}) at ({cheapest['click_x']}, {cheapest['click_y']})...")
            send_click(cheapest["click_x"], cheapest["click_y"])
            self._sleep_interruptible(0.45)
            cheapest["selected"] = True
            return cheapest

        cheapest["selected"] = False
        return cheapest

    def find_cheapest_wall_elixir(self, min_cost: int = 400000, select: bool = True, auto_open: bool = False, scroll: bool = True):
        """
        Finds the least cost wall tier in the Builder Menu that supports Elixir upgrades:
        - Home Village: Level 5+ (costs >= 20,000) up to Level 19 for TH18.
        - Builder Base: Level 7+ (costs >= 400,000).
        :param min_cost: Minimum cost required for Elixir (20,000 for Home Village, 400,000 for Builder Base).
        :param select: If True, selects the wall on base.
        :param auto_open: If True, automatically opens Builder Menu if not open.
        :param scroll: If True (default), scrolls the menu list down to reveal all wall tiers.
        :return: Wall dictionary if found/confirmed, else None.
        """
        if self.stop_event is not None and not self.stop_event.is_set():
            self.stop_requested = False
            self.internal_stop_event.clear()
        if self.is_stopped():
            return None
        r = self._get_rect()
        if not r:
            return None

        is_home = (getattr(self, "village_mode", "home") == "home")
        elixir_threshold = 20000 if is_home else 400000
        lvl_cutoff = 5 if is_home else 7
        req_cost = min_cost if min_cost > 0 else elixir_threshold

        self._log(f"🧪 [Elixir Wall Search] Scanning Builder Menu for CHEAPEST wall >= {req_cost:,} ({'Home Village Lvl 5+' if is_home else 'Builder Base Lvl 7+'})...")

        # 1. Open Builder Menu only if auto_open is True
        if auto_open:
            if not self._is_builder_menu_open(r):
                self.deselect_any_selection()
                if not self.open_builder_menu():
                    self._log("❌ Could not open Builder Menu for Elixir wall search.")
                    return None

        # 2. Scroll the menu list down to reveal all wall tiers
        if scroll:
            if not self.scroll_to_walls():
                self._log("⚠️ Could not scroll to reveal wall list, checking visible items...")

        walls = self._find_all_visible_walls()
        if not walls and auto_open:
            self._log("ℹ️ No walls detected in view; attempting to reopen Builder Menu...")
            self.deselect_any_selection()
            if self.open_builder_menu():
                if scroll:
                    self.scroll_to_walls()
                walls = self._find_all_visible_walls()

        if not walls:
            self._log("❌ No walls detected in the Builder Menu!")
            self.deselect_any_selection()
            return None

        self._log(f"🧱 Found {len(walls)} wall tier(s) in view:")
        for w in walls:
            lvl_str = f"Level {w['detected_level']}" if w.get('detected_level') else f"Rank #{w['rank']}"
            elix_str = "🧪 Elixir Eligible" if w.get("has_elixir", False) else "🪙 Gold Only"
            score_val = w.get('score', 1.0)
            c_cost = f", Cost: {w['price']:,}" if w.get("price") is not None else ""
            self._log(f"   • {lvl_str} (Rank #{w['rank']}{c_cost}) [{elix_str}, Score: {score_val:.2f}]")

        # In Home Village: Level 5+ (>= 20k) supports Elixir.
        # In Builder Base: Level 7+ (>= 400k) supports Elixir.
        cost_table = HOME_WALL_COSTS if is_home else BUILDER_WALL_COSTS
        eligible = []
        for w in walls:
            if w.get("has_elixir") is False:
                continue
            price = w.get("price")
            if price is None and w.get("detected_level") is not None:
                price = cost_table.get(w["detected_level"])
            if price is not None and price < req_cost:
                continue
            if w.get("has_elixir") is True or (price is not None and price >= req_cost) or (w.get("detected_level") is not None and w.get("detected_level") >= lvl_cutoff):
                eligible.append(w)

        if not eligible:
            self._log("❌ No Elixir-eligible walls exist in view!")
            if auto_open:
                self.deselect_any_selection()
            return None

        # Sort eligible candidates by price ascending
        candidates = sorted(
            eligible,
            key=lambda w: (
                w.get("price", 999999999),
                w.get("detected_level") if w.get("detected_level") is not None else 99,
                -w["rank"]
            )
        )

        target = candidates[0]
        lvl_str = f"Level {target.get('detected_level', target['rank'])}"
        t_cost = f", Cost: {target['price']:,}" if target.get("price") is not None else ""
        self._log(f"🧪 Identified Cheapest Elixir Wall: {lvl_str} (Rank #{target['rank']}{t_cost}) at ({target['click_x']}, {target['click_y']})")

        if select:
            sel_cost = f", Cost: {target['price']:,}" if target.get("price") is not None else ""
            self._log(f"🖱 Selecting Elixir wall ({lvl_str}{sel_cost}) at ({target['click_x']}, {target['click_y']})...")
            send_click(target["click_x"], target["click_y"])
            self._sleep_interruptible(0.45)
            target["selected"] = True
            return target

        target["selected"] = False
        return target

    def record_info(self, box: tuple = None, max_scrolls: int = 40, village: str = None) -> list:
        """
        Scans and records all available written info cards in the specified screen box
        (or Builder Menu if box is None). Uses small, slow, steady scrolls up to max_scrolls times,
        collecting cards one by one without clicking or upgrading.
        Optimized for Home Village and Builder Base.
        Returns the collected info cards list.
        """
        from builder_vision import BuilderVisionScanner
        scanner = BuilderVisionScanner()
        v = village or getattr(self, "village_mode", "home")
        return scanner.record_info_cards(box=box, max_scrolls=max_scrolls, village=v)

    def get_builder_status(self, box: tuple = None, village: str = None) -> list:
        """
        Scans active ongoing building upgrades in the user-specified box
        (or automatically opens and scans the builder banner if box is None).
        Optimized for Home Village (up to 6 builders + Apprentice) and Builder Base (up to 2 builders).
        Returns list of active builder rows:
        [{'building': '...', 'time_remaining': '...', 'has_apprentice': True/False, 'village': '...'}, ...]
        """
        from builder_vision import BuilderVisionScanner
        scanner = BuilderVisionScanner()
        v = village or getattr(self, "village_mode", "home")
        return scanner.get_builder_status(box=box, close_banner=(box is None), village=v)

    def select_cheapest_wall(self, res_override=None) -> bool:
        res_type = res_override if res_override in ("Gold", "Elixir") else "Gold"
        if res_type == "Elixir":
            min_c = 20000 if getattr(self, "village_mode", "home") == "home" else 400000
            res = self.find_cheapest_wall_elixir(min_cost=min_c, select=True, auto_open=True)
            return res is not None
        else:
            res = self.find_cheapest_wall_gold(select=True, auto_open=True)
            return res is not None

    def check_and_trigger_dump(
        self,
        curr_gold: int = 0,
        curr_elixir: int = 0,
        gold_limit: int = 6000000,
        elixir_limit: int = 5000000,
        dry_run: bool = False,
        max_passes: int = 1,
    ) -> bool:
        """
        Trigger function that evaluates whether current resources hit or exceed capacity limits.
        If limit is hit, automatically triggers the wall dump for that resource (Gold, Elixir, or Both).
        :param curr_gold: Current Gold amount.
        :param curr_elixir: Current Elixir amount.
        :param gold_limit: Gold capacity threshold (e.g. 6,000,000).
        :param elixir_limit: Elixir capacity threshold (e.g. 5,000,000).
        :param dry_run: If True, simulates tuning without spending resources.
        :param max_passes: Max wall upgrade passes per phase.
        :return: True if a wall dump was executed, False otherwise.
        """
        need_gold = (gold_limit > 0 and curr_gold >= gold_limit)
        need_elixir = (elixir_limit > 0 and curr_elixir >= elixir_limit)

        if not (need_gold or need_elixir):
            return False

        if need_gold and need_elixir:
            mode = "Both"
            reason = f"🪙 Gold ({curr_gold:,} >= {gold_limit:,}) AND 🧪 Elixir ({curr_elixir:,} >= {elixir_limit:,})"
        elif need_gold:
            mode = "Gold"
            reason = f"🪙 Gold ({curr_gold:,} >= {gold_limit:,})"
        else:
            mode = "Elixir"
            reason = f"🧪 Elixir ({curr_elixir:,} >= {elixir_limit:,})"

        self._log(f"🧱 [CAPACITY TRIGGER] Resource limit reached! Condition: {reason}")
        self._log(f"🚀 Triggering automated {mode} Wall Dump Routine...")
        return self.run_full_wall_dump(mode=mode, dry_run=dry_run, max_passes=max_passes)

    # ═══════════════════════════════════════════════════════════════════
    #  STEP 4: OPEN BATCH MODE ('UPGRADE MORE')
    # ═══════════════════════════════════════════════════════════════════

    def open_batch_mode(self) -> bool:
        r = self._get_rect()
        if not r:
            return False
        self._log("➕ Looking for 'Upgrade More' button...")

        base_scale = self._get_base_scale(r)
        half_h = int(r["h"] * 0.45)

        for _ in range(3):
            if self.is_stopped():
                return False
            screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            if screen is None:
                return False

            crop_bottom = screen[half_h:, :]
            match = None
            for tmpl, thresh in [
                (self.tmpl_text_upgrade_more, 0.70),
                (self.tmpl_upgrade_more, 0.68),
                (self.tmpl_icon_plus_more, 0.72),
            ]:
                if tmpl is not None:
                    match = self._match_template_multiscale(
                        crop_bottom, tmpl, threshold=thresh, base_scale=base_scale
                    )
                    if match:
                        break

            if match:
                bx = r["x"] + match[0]
                by = r["y"] + half_h + match[1]
                self._log(f"✅ 'Upgrade More' detected at ({bx}, {by}) [Score: {match[2]:.2f}]")
                self._log("🖱 Clicking 'Upgrade More' to open batch quantity controls...")
                send_click(bx, by)
                self._sleep_interruptible(1.0)
                return True

            self._sleep_interruptible(0.35)

        self._log("ℹ️ 'Upgrade More' not detected. Single wall piece or already in batch mode.")
        return False

    # ═══════════════════════════════════════════════════════════════════
    #  STEP 5: DYNAMIC [+10] / [-1] TUNING LOOP
    # ═══════════════════════════════════════════════════════════════════

    def _find_upgrade_buttons(self, screen_crop, base_scale=1.0):
        crop_h, crop_w = screen_crop.shape[:2]
        matches = []

        use_text = self.tmpl_text_upgrade is not None
        tmpl = self.tmpl_text_upgrade if use_text else self.tmpl_hammers_upgrade
        if tmpl is None:
            return matches

        scales = np.linspace(max(0.45, base_scale * 0.65), min(1.70, base_scale * 1.55), 17)
        for s in scales:
            tw, th = int(tmpl.shape[1] * s), int(tmpl.shape[0] * s)
            if tw >= crop_w or th >= crop_h or tw < 14 or th < 10:
                continue
            interp = cv2.INTER_AREA if s < 1.0 else cv2.INTER_LINEAR
            t = cv2.resize(tmpl, (tw, th), interpolation=interp)
            res = cv2.matchTemplate(screen_crop, t, cv2.TM_CCOEFF_NORMED)
            locs = np.where(res >= 0.78)
            for pt in zip(*locs[::-1]):
                cx = pt[0] + tw // 2
                cy = pt[1] + th // 2
                if cx > crop_w * 0.85 or cy < crop_h * 0.12:
                    continue
                score = float(res[pt[1], pt[0]])
                found = False
                for m in matches:
                    if abs(cx - m["x"]) < int(35 * s) and abs(cy - m["y"]) < int(35 * s):
                        found = True
                        if score > m["score"]:
                            m.update({"x": cx, "y": cy, "score": score, "scale": float(s)})
                        break
                if not found:
                    matches.append({"x": cx, "y": cy, "score": score, "scale": float(s)})

        matches.sort(key=lambda m: m["x"])
        buttons = []
        for m in matches:
            mx, my, s = m["x"], m["y"], m["scale"]
            text_y = my if use_text else int(my + 22 * s)
            buttons.append({
                "click_x": mx,
                "click_y": int(text_y - 25 * s),
                "text_x": mx,
                "text_y": text_y,
                "scale": s,
                "score": m["score"],
            })
        return buttons

    def _get_price_status(self, screen_crop, upgrade_button):
        crop_h, crop_w = screen_crop.shape[:2]
        tx = upgrade_button["text_x"]
        ty = upgrade_button["text_y"]
        s = upgrade_button["scale"]

        py1 = max(0, int(ty - 76 * s))
        py2 = min(crop_h, int(ty - 48 * s))
        px1 = max(0, int(tx - 58 * s))
        px2 = min(crop_w, int(tx + 30 * s))

        patch = screen_crop[py1:py2, px1:px2]
        if patch.size == 0:
            return False, 0, 0, None

        b = patch[:, :, 0].astype(int)
        g = patch[:, :, 1].astype(int)
        r = patch[:, :, 2].astype(int)

        red_mask = (r > 185) & (r - g > 55) & (r - b > 55)
        white_mask = (r > 205) & (g > 205) & (b > 205)

        red_count = int(np.sum(red_mask))
        white_count = int(np.sum(white_mask))

        red_thresh = max(18, int(32 * (s ** 2)))
        white_thresh = max(12, int(20 * (s ** 2)))
        # Price is unaffordable/invalid if red pixels exceed threshold OR no white digits are visible
        is_red = (red_count > red_thresh) or (white_count < white_thresh)

        gray_small = cv2.cvtColor(cv2.resize(patch, (24, 10)), cv2.COLOR_BGR2GRAY).astype(np.float32)
        return is_red, red_count, white_count, gray_small

    @staticmethod
    def _is_same_price_patch(patch_a, patch_b, mad_threshold: float = 4.5) -> bool:
        if patch_a is None or patch_b is None or patch_a.shape != patch_b.shape:
            return False
        mad = float(np.mean(np.abs(patch_a - patch_b)))
        return mad < mad_threshold

    def _find_batch_controls(self, screen_crop, base_scale=1.0):
        def _match_best(tmpls, crop_area):
            best_v, best_loc = 0.0, None
            for tmpl in tmpls:
                if tmpl is None:
                    continue
                res = self._match_template_multiscale(
                    crop_area, tmpl, threshold=0.62, base_scale=base_scale, scale_spread=0.45, num_steps=15
                )
                if res and res[2] > best_v:
                    best_v = res[2]
                    best_loc = (res[0], res[1])
            return best_loc, best_v

        p10_loc, p10_v = _match_best([self.tmpl_badge_plus10, self.tmpl_plus10], screen_crop)
        if not p10_loc or p10_v < 0.64:
            return None, None, None

        p10_x = p10_loc[0]
        crop_left_w = max(20, p10_x - 15)
        crop_left = screen_crop[:, :crop_left_w]

        m1_loc, m1_v = _match_best([self.tmpl_text_remove_wall, self.tmpl_badge_minus1, self.tmpl_minus1], crop_left)
        if not m1_loc or m1_v < 0.64:
            return None, None, None

        p1_loc, p1_v = _match_best([self.tmpl_text_add_wall, self.tmpl_plus1], screen_crop)
        return p10_loc, m1_loc, (p1_loc if p1_v >= 0.64 else None)

    def tune_batch_amount(self, res_override=None, dry_run=False) -> bool:
        r = self._get_rect()
        if not r:
            return False
        res_type = res_override if res_override in ("Gold", "Elixir") else "Gold"
        base_scale = self._get_base_scale(r)
        self._log(f"⚖️ Starting Dynamic [+10] / [-1] Tuning Loop for {res_type}...")

        screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if screen is None:
            return False

        half_h = int(r["h"] * 0.20)
        crop_bottom = screen[half_h:, :]

        p10_rel, m1_rel, _ = self._find_batch_controls(crop_bottom, base_scale=base_scale)
        if not p10_rel or not m1_rel:
            self._log("❌ Could not find [+10] or [-1] buttons on screen. Make sure 'Upgrade More' is active.")
            return False

        p10_x, p10_y = r["x"] + p10_rel[0], r["y"] + half_h + p10_rel[1]
        m1_x, m1_y = r["x"] + m1_rel[0], r["y"] + half_h + m1_rel[1]
        self._log(f"📍 [+10] Button at ({p10_x}, {p10_y}) | [-1] Button at ({m1_x}, {m1_y})")

        upg_buttons = self._find_upgrade_buttons(crop_bottom, base_scale=base_scale)
        if not upg_buttons:
            self._log("❌ Could not locate Upgrade button in batch controls!")
            return False

        if res_type == "Elixir":
            if len(upg_buttons) < 2:
                self._log("⚠️ Elixir mode requested, but only 1 Upgrade button (Gold) found. Aborting Elixir pass.")
                self.deselect_any_selection()
                return False
            target_btn = upg_buttons[-1]
            self._log("🧪 Selected Elixir Upgrade button (right button).")
        else:
            target_btn = upg_buttons[0]
            self._log("🪙 Selected Gold Upgrade button.")

        upg_click_x = r["x"] + target_btn["click_x"]
        upg_click_y = r["y"] + half_h + target_btn["click_y"]
        self._log(f"📍 Target Upgrade Button at ({upg_click_x}, {upg_click_y})")

        is_red, r_cnt, w_cnt, prev_patch = self._get_price_status(crop_bottom, target_btn)
        self._log(f"🔍 Initial Price State: {'🔴 RED (Unaffordable)' if is_red else '⚪ WHITE (Affordable)'} [red={r_cnt}, white={w_cnt}]")

        if is_red:
            self._log("❌ Initial price is already RED (insufficient loot for even 1 wall). Cannot upgrade!")
            self.deselect_any_selection()
            return False

        self._log("📈 Step 5a: Tapping [+10] to find maximum affordable batch...")
        clicks_p10 = 0
        max_p10_clicks = 25
        turned_red = False
        consecutive_same_count = 0

        while clicks_p10 < max_p10_clicks and not self.is_stopped():
            send_click(p10_x, p10_y)
            clicks_p10 += 1
            if not self._sleep_interruptible(0.38):
                self.deselect_any_selection()
                return False

            scr = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            if scr is None:
                break
            crop_b = scr[half_h:, :]
            is_red, r_cnt, w_cnt, curr_patch = self._get_price_status(crop_b, target_btn)

            if is_red:
                turned_red = True
                self._log(f"🔴 Price turned RED after +10 x{clicks_p10}! (Cost exceeds loot, red={r_cnt})")
                break

            if self._is_same_price_patch(curr_patch, prev_patch):
                consecutive_same_count += 1
                if consecutive_same_count >= 2:
                    self._log("ℹ️ All available walls of this tier on base are selected (price is WHITE & affordable)!")
                    break
            else:
                consecutive_same_count = 0

            prev_patch = curr_patch

        clicks_m1 = 0
        max_m1_clicks = max(12, clicks_p10 * 10)
        if turned_red and not self.is_stopped():
            self._log("📉 Step 5b: Tapping [-1] until Upgrade cost turns back WHITE...")
            while clicks_m1 < max_m1_clicks and not self.is_stopped():
                send_click(m1_x, m1_y)
                clicks_m1 += 1
                if not self._sleep_interruptible(0.38):
                    self.deselect_any_selection()
                    return False

                scr = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
                if scr is None:
                    break
                crop_b = scr[half_h:, :]
                is_red, r_cnt, w_cnt, _ = self._get_price_status(crop_b, target_btn)

                if not is_red:
                    self._log(f"⚪ Price turned back WHITE after -1 x{clicks_m1}! (Affordable, white={w_cnt})")
                    break
        else:
            self._log("✅ Wall batch is already affordable! No [-1] reductions needed.")

        if self.is_stopped():
            self.deselect_any_selection()
            return False

        if not self._sleep_interruptible(0.3):
            self.deselect_any_selection()
            return False
        scr_final = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if scr_final is not None:
            is_red_final, r_cnt, w_cnt, _ = self._get_price_status(scr_final[half_h:, :], target_btn)
            if is_red_final:
                self._log(f"❌ Final verification failed: Cost is still RED ({r_cnt} red pixels). Aborting upgrade.")
                self.deselect_any_selection()
                return False

        self._log(f"🎯 Tuning complete (+10 x{clicks_p10}, -1 x{clicks_m1}) — Cost is WHITE (affordable)!")

        if dry_run:
            self._log("🛡️ DRY-RUN: Skipping final Upgrade click. Tuning was successful!")
            self.deselect_any_selection()
        else:
            self._log(f"🖱 Clicking Upgrade button at ({upg_click_x}, {upg_click_y})...")
            send_click(upg_click_x, upg_click_y)
            if not self._sleep_interruptible(0.8):
                return False
            # Detect and click 'Okay' on confirmation dialog
            self.confirm_upgrade_dialog(timeout=3.5)
            self._log("🎉 Wall batch successfully upgraded!")

        return True

    # ═══════════════════════════════════════════════════════════════════
    #  STEP 5B: CONFIRM UPGRADE DIALOG ('OKAY')
    # ═══════════════════════════════════════════════════════════════════

    def confirm_upgrade_dialog(self, timeout: float = 3.5) -> bool:
        """
        Detects and clicks the green 'Okay' confirmation button on the 'Upgrade Walls'
        modal dialog ('Do you really want to upgrade the selected Walls for X Builder Elixir/Gold?')
        """
        r = self._get_rect()
        if not r:
            return False

        self._log("🔍 Checking for 'Upgrade Walls' confirmation dialog...")
        base_scale = self._get_base_scale(r)
        start_t = time.time()

        while (time.time() - start_t) < timeout and not self.is_stopped():
            screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            if screen is None:
                time.sleep(0.15)
                continue

            cx1, cy1 = int(r["w"] * 0.20), int(r["h"] * 0.20)
            cx2, cy2 = int(r["w"] * 0.80), int(r["h"] * 0.85)
            dialog_crop = screen[cy1:cy2, cx1:cx2]

            okay_x, okay_y = None, None

            # 1. Multi-scale template matching with btn_okay or word_okay
            for tmpl, thresh in [(self.tmpl_btn_okay, 0.65), (self.tmpl_word_okay, 0.68)]:
                if tmpl is not None:
                    match = self._match_template_multiscale(
                        dialog_crop, tmpl, threshold=thresh, base_scale=base_scale
                    )
                    if match:
                        okay_x = r["x"] + cx1 + match[0]
                        okay_y = r["y"] + cy1 + match[1]
                        self._log(f"✅ Matched 'Okay' button at ({okay_x}, {okay_y}) [Score: {match[2]:.2f}]")
                        break

            # 2. Color contour fallback for lime green button on right side of dialog
            if okay_x is None:
                b = dialog_crop[:, :, 0].astype(int)
                g = dialog_crop[:, :, 1].astype(int)
                r_col = dialog_crop[:, :, 2].astype(int)
                green_mask = ((g > 175) & (g > r_col + 15) & (g > b + 45)).astype(np.uint8)
                contours, _ = cv2.findContours(green_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                for cnt in contours:
                    bx, by, bw, bh = cv2.boundingRect(cnt)
                    if bw > int(60 * base_scale) and bh > int(20 * base_scale):
                        if (bx + bw // 2) > dialog_crop.shape[1] * 0.45:
                            okay_x = r["x"] + cx1 + bx + bw // 2
                            okay_y = r["y"] + cy1 + by + bh // 2
                            self._log(f"🔍 Located 'Okay' button via green color patch at ({okay_x}, {okay_y})")
                            break

            # 3. Calibrated position fallback ONLY if the dialog header is confirmed on screen
            if okay_x is None and (time.time() - start_t) > 1.2 and self.tmpl_dialog_upgrade_walls is not None:
                dlg_match = self._match_template_multiscale(
                    dialog_crop, self.tmpl_dialog_upgrade_walls, threshold=0.65, base_scale=base_scale
                )
                if dlg_match:
                    okay_x = int(r["x"] + r["w"] * 0.598)
                    okay_y = int(r["y"] + r["h"] * 0.654)
                    self._log(f"📍 Dialog verified; using calibrated 'Okay' position at ({okay_x}, {okay_y})")

            if okay_x is not None:
                self._log(f"🖱 Clicking 'Okay' to confirm wall upgrade at ({okay_x}, {okay_y})...")
                send_click(okay_x, okay_y)
                self._sleep_interruptible(1.0)
                self._log("🎉 Wall upgrade confirmed and completed!")
                return True

            time.sleep(0.2)

        self._log("ℹ️ No confirmation dialog detected (upgrade applied directly).")
        return True

    # ═══════════════════════════════════════════════════════════════════
    #  STEP 6: CLEAN GAME RESTART (CLEARS APPS & RESTORES CAMERA TO CENTER)
    # ═══════════════════════════════════════════════════════════════════

    def clean_game_restart(self) -> bool:
        r = self._get_rect()
        if not r:
            return False
        self._log("🔄 Starting Clean Game Restart & Camera Centering Routine...")

        # 1. Close open builder menu if present
        if self._is_builder_menu_open(r):
            close_x = int(r["x"] + r["w"] * 0.935)
            close_y = int(r["y"] + r["h"] * 0.065)
            self._log(f"🖱 Closing Builder Menu at ({close_x}, {close_y})...")
            send_click(close_x, close_y)
            self._sleep_interruptible(0.3)

        # 2. Exit to BlueStacks Home
        self._log("🏠 Step 6a: Exiting game to BlueStacks Home (Ctrl + Shift + 1)...")
        self._focus_bluestacks()
        send_hotkey_ctrl_shift_1()
        if not self._sleep_interruptible(1.2):
            return False

        screen_check = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        base_scale = self._get_base_scale(r)
        rx1, ry1 = int(r["w"] * 0.72), int(r["h"] * 0.68)
        if screen_check is not None and self.tmpl_build_hammer is not None:
            if self._match_template_multiscale(
                screen_check[ry1:, rx1:], self.tmpl_build_hammer, threshold=0.68, base_scale=base_scale
            ) is not None:
                self._log("ℹ️ In-game still detected. Clicking top-bar Home icon fallback...")
                home_click_x = int(r["x"] + r["w"] * 0.202)
                home_click_y = int(r["y"] + r["h"] * 0.029)
                send_click(home_click_x, home_click_y)
                if not self._sleep_interruptible(1.2):
                    return False

        # 3. Open Recent Apps
        self._log("📑 Step 6b: Opening Recent Apps / Task Switcher (Ctrl + Shift + 5)...")
        self._focus_bluestacks()
        send_hotkey_ctrl_shift_5()
        if not self._sleep_interruptible(1.2):
            return False

        # 4. Click 'CLEAR ALL'
        self._log("🧹 Step 6c: Locating and clicking 'CLEAR ALL'...")
        scr_recent = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        clear_x, clear_y = None, None

        if scr_recent is not None and self.tmpl_btn_clear_all is not None:
            top_crop = scr_recent[:int(r["h"] * 0.35), :]
            m_clear = self._match_template_multiscale(
                top_crop, self.tmpl_btn_clear_all, threshold=0.62, base_scale=base_scale
            )
            if m_clear:
                clear_x = r["x"] + m_clear[0]
                clear_y = r["y"] + m_clear[1]
                self._log(f"🔍 Matched 'CLEAR ALL' at ({clear_x}, {clear_y}) [Score: {m_clear[2]:.2f}]")

        if clear_x is None:
            clear_x = int(r["x"] + r["w"] * 0.683)
            clear_y = int(r["y"] + r["h"] * 0.123)
            self._log(f"📍 Using calibrated 'CLEAR ALL' position at ({clear_x}, {clear_y})")

        send_click(clear_x, clear_y)
        self._log("🖱 Clicked 'CLEAR ALL'. All background tabs cleared.")
        if not self._sleep_interruptible(1.5):
            return False

        # 5. Relaunch Clash of Clans
        self._log("🚀 Step 6d: Relaunching Clash of Clans from Home Screen...")
        scr_home = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        app_x, app_y = None, None

        if scr_home is not None:
            if self.tmpl_app_coc is not None:
                m_app = self._match_template_multiscale(
                    scr_home, self.tmpl_app_coc, threshold=0.62, base_scale=base_scale
                )
                if m_app:
                    app_x = r["x"] + m_app[0]
                    app_y = r["y"] + m_app[1]
                    self._log(f"🔍 Matched Barbarian app icon at ({app_x}, {app_y}) [Score: {m_app[2]:.2f}]")

            if app_x is None and self.tmpl_text_coc is not None:
                m_txt = self._match_template_multiscale(
                    scr_home, self.tmpl_text_coc, threshold=0.62, base_scale=base_scale
                )
                if m_txt:
                    app_x = r["x"] + m_txt[0]
                    app_y = r["y"] + m_txt[1] - int(35 * base_scale)
                    self._log(f"🔍 Matched app text at ({app_x}, {app_y}) [Score: {m_txt[2]:.2f}]")

        if app_x is None:
            app_x = int(r["x"] + r["w"] * 0.415)
            app_y = int(r["y"] + r["h"] * 0.245)
            self._log(f"📍 Using calibrated Clash of Clans desktop position at ({app_x}, {app_y})")

        send_click(app_x, app_y)
        self._log("🖱 Clicked Clash of Clans app icon. Waiting for game to load fresh...")

        # 6. Poll for village UI
        self._log("⏳ Step 6e: Polling for village load (Build Hammer / Village UI)...")
        village_loaded = False
        start_t = time.time()
        timeout_load = 28.0

        while (time.time() - start_t) < timeout_load and not self.is_stopped():
            if not self._sleep_interruptible(1.0):
                return False
            scr_poll = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            if scr_poll is None:
                continue

            rx1, ry1 = int(r["w"] * 0.72), int(r["h"] * 0.68)
            if self.tmpl_build_hammer is not None:
                m_h = self._match_template_multiscale(
                    scr_poll[ry1:, rx1:], self.tmpl_build_hammer, threshold=0.68, base_scale=base_scale
                )
                if m_h:
                    village_loaded = True
                    self._log("✅ Build button detected! Clash of Clans village is fully loaded.")
                    break

            rx_top = int(r["w"] * 0.60)
            ry_top = int(r["h"] * 0.25)
            crop_tr = scr_poll[:ry_top, rx_top:]
            b_tr = crop_tr[:, :, 0].astype(int)
            g_tr = crop_tr[:, :, 1].astype(int)
            r_tr = crop_tr[:, :, 2].astype(int)
            gold_bar = np.sum((r_tr > 200) & (g_tr > 170) & (b_tr < 80))
            if gold_bar > 150:
                village_loaded = True
                self._log("✅ Village resource bars detected! Clash of Clans village is fully loaded.")
                break

        if village_loaded:
            self._log("🎉 Clean Game Restart Complete! Game session refreshed & camera centered in Stage 1.")
            return True
        else:
            self._log("⚠️ Game launch timeout reached. If village is loaded, you may proceed.")
            return False

    # ═══════════════════════════════════════════════════════════════════
    #  FULL AUTOMATED WALL DUMP ROUTINE
    # ═══════════════════════════════════════════════════════════════════

    def run_single_dump_pass(self, res_override=None, dry_run=False) -> bool:
        res_type = res_override if res_override in ("Gold", "Elixir") else "Gold"

        if not self.open_builder_menu():
            return False
        if not self._sleep_interruptible(0.6):
            return False

        if not self.scroll_to_walls():
            return False
        if not self._sleep_interruptible(0.6):
            return False

        if not self.select_cheapest_wall(res_override=res_type):
            return False
        if not self._sleep_interruptible(0.8):
            return False

        has_batch = self.open_batch_mode()
        if not self._sleep_interruptible(0.6):
            return False

        if has_batch:
            return self.tune_batch_amount(res_override=res_type, dry_run=dry_run)

        self._log(f"ℹ️ Checking single wall piece upgrade for {res_type}...")
        r = self._get_rect()
        if not r:
            return False
        screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if screen is None:
            return False

        half_h = int(r["h"] * 0.20)
        base_scale = self._get_base_scale(r)
        upg_buttons = self._find_upgrade_buttons(screen[half_h:, :], base_scale=base_scale)
        if not upg_buttons:
            self._log("⚠️ Could not detect single Upgrade button.")
            return False

        if res_type == "Elixir" and len(upg_buttons) < 2:
            self._log("⚠️ Selected single wall does not support Elixir upgrade. Aborting pass.")
            return False

        btn = upg_buttons[-1] if (res_type == "Elixir" and len(upg_buttons) > 1) else upg_buttons[0]
        upg_x = r["x"] + btn["click_x"]
        upg_y = r["y"] + half_h + btn["click_y"]
        is_red, r_cnt, _, _ = self._get_price_status(screen[half_h:, :], btn)
        if is_red:
            self._log(f"❌ Single wall upgrade is RED ({r_cnt} red pixels). {res_type} loot insufficient!")
            return False
        elif dry_run:
            self._log(f"🛡️ DRY-RUN: Single wall upgrade ({res_type}) at ({upg_x}, {upg_y}) verified WHITE. Skipping click.")
            return True
        else:
            self._log(f"🖱 Upgrading single wall piece ({res_type}) at ({upg_x}, {upg_y})...")
            send_click(upg_x, upg_y)
            if not self._sleep_interruptible(0.8):
                return False
            self.confirm_upgrade_dialog(timeout=3.0)
            return True

    def run_full_wall_dump(self, mode="Both", dry_run=False, max_passes=1, timeout_sec=300.0) -> bool:
        """
        Executes complete Wall Dump Routine with 5-minute Emergency Watchdog:
        :param mode: "Both" (Gold then Elixir), "Gold", or "Elixir".
        :param dry_run: If True, tunes amounts but skips final upgrade click.
        :param max_passes: Number of times to repeat if a wall tier runs out (1..3).
        :param timeout_sec: Max allowed time for wall dumping before emergency restart (default: 300s / 5 min).
        :return: True if completed successfully, False otherwise.
        """
        self.reset_stop()
        self._log("🚀 Starting Automated Wall Dump Routine...")
        start_dump_t = time.time()

        if mode == "Both":
            dump_stages = ["Gold", "Elixir"]
            self._log("🔄 Mode: Automatic Dual Dump (Phase 1: 🪙 Gold -> Phase 2: 🧪 Elixir)")
        else:
            dump_stages = [mode]
            self._log(f"🎯 Mode: Single Resource Dump ({mode} only)")

        any_success = False

        for stage_res in dump_stages:
            if self.is_stopped():
                break

            # Emergency watchdog check for resource drain
            if (time.time() - start_dump_t) >= timeout_sec:
                self._log(f"🚨 [EMERGENCY WATCHDOG] Resource drain stuck for {int(time.time() - start_dump_t)}s (>= {int(timeout_sec/60)} min) straight!")
                self._log("🔄 Forcing Emergency Clean Game Restart...")
                self.clean_game_restart()
                return False

            self._log(f"\n{'='*55}")
            self._log(f"🌟 Starting {stage_res} Wall Dump Phase...")
            self._log(f"{'='*55}")

            for p in range(1, max_passes + 1):
                if self.is_stopped():
                    break

                if (time.time() - start_dump_t) >= timeout_sec:
                    self._log(f"🚨 [EMERGENCY WATCHDOG] Resource drain stuck for {int(time.time() - start_dump_t)}s (>= {int(timeout_sec/60)} min) straight!")
                    self._log("🔄 Forcing Emergency Clean Game Restart...")
                    self.clean_game_restart()
                    return False

                if max_passes > 1:
                    self._log(f"🔄 --- {stage_res} Pass {p}/{max_passes} ---")
                success = self.run_single_dump_pass(res_override=stage_res, dry_run=dry_run)
                if not success:
                    self._log(f"ℹ️ {stage_res} dump phase ended (no more affordable walls for {stage_res}).")
                    break
                any_success = True
                if p < max_passes:
                    self._sleep_interruptible(1.0)

            if stage_res == "Gold" and "Elixir" in dump_stages and not self.is_stopped():
                self._log("⏳ Gold phase complete. Moving to Elixir phase in 1.2s...")
                self._sleep_interruptible(1.2)

        if not self.is_stopped():
            self._sleep_interruptible(0.8)
            restart_ok = self.clean_game_restart()
            self._log("🎉 Automated Wall Dump Routine Finished! (Game session refreshed, camera centered)")
            return restart_ok

        return False
