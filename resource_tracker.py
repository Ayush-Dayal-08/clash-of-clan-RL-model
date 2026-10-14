"""
resource_tracker.py — Clash of Clans Live Resource & Loot Tracker
===================================================================
High-speed, zero-dependency OpenCV template & topological digit recognizer
for BlueStacks Clash of Clans Builder Base resource bars (Gold & Elixir).

Features:
- Sub-5ms screen capture via Windows GDI BitBlt
- Zero external OCR binaries needed (pure Python + OpenCV + NumPy)
- Auto-extracts Gold & Elixir numbers from top-right resource bars
- Calculates Net Loot Gained (Current - Starting), Farm Speed (Loot/hr),
  Run Duration, and Loop / Attack averages.
"""

import time
import ctypes
from ctypes import wintypes
import cv2
import numpy as np

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

# ─────────────────────────────────────────────────────────────────────────────
#  EMBEDDED CLASH OF CLANS DIGIT TEMPLATES (Supercell-Magic Font 0-9)
# ─────────────────────────────────────────────────────────────────────────────
# Normalized to height 17
_DIGIT_BITSTRINGS = {
    "0": [
        "0000011111111000",
        "0011111111111100",
        "0111111111111110",
        "1111111111111111",
        "1111111000111111",
        "1111110000011111",
        "1111100000011111",
        "1111100000011111",
        "1111100000011111",
        "1111100000011111",
        "1111100000011111",
        "1111100000011111",
        "1111100000011111",
        "1111110000111111",
        "0111111011111110",
        "0111111111111110",
        "0011111111111100",
    ],
    "1": [
        "011110",
        "111111",
        "111111",
        "001111",
        "001111",
        "001111",
        "001111",
        "001111",
        "001111",
        "001111",
        "001111",
        "001111",
        "001111",
        "001111",
        "001111",
        "001111",
        "001111",
    ],
    "2": [
        "000000011100",
        "011111111110",
        "011111111111",
        "111111111111",
        "000000011111",
        "000000001111",
        "000000011111",
        "000000111111",
        "000011111110",
        "001111111100",
        "011111110000",
        "111111000000",
        "111110000000",
        "111110000000",
        "111111000000",
        "111111111111",
        "111111111111",
    ],
    "3": [
        "00111000000",
        "01111111110",
        "01111111111",
        "00011111111",
        "00000011111",
        "00000011111",
        "00000011110",
        "00011111110",
        "00011111111",
        "00000011111",
        "00000001111",
        "00000001111",
        "00000001111",
        "00000011111",
        "01111111111",
        "11111111110",
        "00111110000",
    ],
    "4": [
        "0000011111111000",
        "0000111111111000",
        "0001111111111000",
        "0001111011111000",
        "0011110001111100",
        "0011110001111100",
        "0111100001111100",
        "0111100001111100",
        "1111100011111100",
        "1111111111111111",
        "1111111111111111",
        "0111111111111100",
        "0000000011111100",
        "0000000001111000",
        "0000000001111000",
        "0000000001111000",
        "0000000001111000",
    ],
    "5": [
        "0000111111111",
        "0000111111111",
        "0011111111111",
        "0011111100000",
        "0011111000000",
        "0011111000000",
        "1111111000000",
        "1111111100000",
        "1111111111111",
        "1111111111111",
        "0000111111111",
        "0000000011111",
        "0000000011111",
        "0000000011111",
        "0000001111111",
        "0011111111110",
        "0011111100000",
    ],
    "6": [
        "00000000001110",
        "00000001111111",
        "00000011111111",
        "00000111111000",
        "00001111100000",
        "00001111100000",
        "00001111100000",
        "01111111111111",
        "11111111111111",
        "11111111111111",
        "11111000011111",
        "11111000011111",
        "11110000011111",
        "11110000011111",
        "11111111111110",
        "01111111111110",
        "00011111111100",
    ],
    "7": [
        "1111111111110",
        "1111111111110",
        "0100011111110",
        "0000001111110",
        "0000001111100",
        "0000011111100",
        "0000011111000",
        "0000011111000",
        "0000111110000",
        "0000111110000",
        "0001111100000",
        "0001111100000",
        "0011111000000",
        "0011110000000",
        "0111110000000",
        "0111100000000",
        "0111100000000",
    ],
    "8": [
        "001111111111100",
        "011111111111110",
        "011111000111110",
        "011110000111110",
        "111110000111110",
        "011110000111100",
        "001111111111000",
        "001111111111000",
        "001111111111100",
        "001111111111110",
        "011110000011111",
        "111110000011111",
        "111110000011111",
        "111110000011111",
        "011111001111110",
        "011111111111100",
        "000000010000000",
    ],
    "9": [
        "00111111111100",
        "01111111111110",
        "01111111111110",
        "01111100011110",
        "11111000011110",
        "11111000011111",
        "11111000011111",
        "11111111111111",
        "11111111111111",
        "01111111111110",
        "00000000011111",
        "00000000011111",
        "00000000011111",
        "00000001111110",
        "00011111111100",
        "00111111110000",
        "00111000000000",
    ],
}

DIGIT_TEMPLATES = {}
for _k, _rows in _DIGIT_BITSTRINGS.items():
    _arr = np.array([[255 if c == "1" else 0 for c in r] for r in _rows], dtype=np.uint8)
    DIGIT_TEMPLATES[_k] = _arr


# ─────────────────────────────────────────────────────────────────────────────
#  ULTRA-FAST SCREEN CAPTURE VIA GDI BitBlt (1ms overhead)
# ─────────────────────────────────────────────────────────────────────────────

def capture_screen_rect(x: int, y: int, w: int, h: int) -> np.ndarray:
    """Capture a rectangle from the desktop screen directly into a BGR numpy array."""
    if w <= 0 or h <= 0:
        return np.zeros((1, 1, 3), dtype=np.uint8)

    hwnd = 0  # Desktop DC
    h_dc = user32.GetDC(hwnd)
    mem_dc = gdi32.CreateCompatibleDC(h_dc)
    bitmap = gdi32.CreateCompatibleBitmap(h_dc, w, h)
    gdi32.SelectObject(mem_dc, bitmap)

    SRCCOPY = 0x00CC0020
    gdi32.BitBlt(mem_dc, 0, 0, w, h, h_dc, x, y, SRCCOPY)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h  # Negative for top-down bitmap
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0

    buf = (ctypes.c_ubyte * (w * h * 4))()
    gdi32.GetDIBits(mem_dc, bitmap, 0, h, ctypes.byref(buf), ctypes.byref(bmi), 0)

    # Clean up GDI objects
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(mem_dc)
    user32.ReleaseDC(hwnd, h_dc)

    arr = np.frombuffer(buf, dtype=np.uint8).reshape((h, w, 4))
    return arr[:, :, :3].copy()  # Return BGR 3-channel


# ─────────────────────────────────────────────────────────────────────────────
#  DIGIT PARSING & RESOURCE RECOGNITION
# ─────────────────────────────────────────────────────────────────────────────

def read_resource_numbers(crop_img: np.ndarray) -> tuple:
    """
    Parses Gold and Elixir numbers from a cropped image containing the top-right
    Clash of Clans resource bars.

    Returns:
        (gold_val: int|None, elixir_val: int|None, gold_str: str, elixir_str: str)
    """
    if crop_img is None or crop_img.size == 0:
        return None, None, "", ""

    if len(crop_img.shape) == 3:
        gray = cv2.cvtColor(crop_img, cv2.COLOR_BGR2GRAY)
    else:
        gray = crop_img

    # High-contrast threshold: CoC numbers are bright white (>215)
    _, thresh = cv2.threshold(gray, 215, 255, cv2.THRESH_BINARY)
    h, w = thresh.shape

    # ── Cloud and Loading Screen Detection ──
    # Normal Clash of Clans resource bar crop is dark pill background with 4-15% white pixels.
    # Cloud transitions cover the screen with massive white cloud sweeps (25%-90% white).
    white_pct = float(np.mean(gray > 215) * 100)
    meta = {"white_pct": white_pct, "is_clouds": False, "is_blank": False}
    if white_pct > 25.0:
        meta["is_clouds"] = True
        return None, None, "", "", meta
    if white_pct < 1.0:
        meta["is_blank"] = True
        return None, None, "", "", meta

    # Split into Gold (top ~50%) and Elixir (bottom ~50%)
    split_y = int(h * 0.50)
    gold_slice = thresh[0:split_y, :]
    elixir_slice = thresh[split_y:, :]

    def _parse_slice(slice_img: np.ndarray) -> tuple:
        sh, sw = slice_img.shape
        num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(slice_img)

        # Collect candidate digit bounding boxes
        boxes = []
        for i in range(1, num_labels):
            bx, by, bw, bh, area = stats[i]
            # Ignore border-touching artifacts (such as left pill rim edge)
            if bx <= 4 or bx + bw >= sw - 3:
                continue
            # Ignore right icons if far out
            if bx > sw * 0.88:
                continue
            # Filter noise, large background banners, and oversized icon pieces
            if bh >= 8 and bh <= 35 and bw >= 2 and bw <= 25 and area >= 12 and area <= 280:
                if bw / float(bh) <= 1.4:
                    boxes.append((bx, by, bw, bh))

        if not boxes:
            return None, ""

        # Filter out height outliers based on median height
        med_h = np.median([b[3] for b in boxes])
        boxes = [b for b in boxes if 0.65 * med_h <= b[3] <= 1.35 * med_h]
        if not boxes:
            return None, ""

        # Sort strictly left to right
        boxes.sort(key=lambda b: b[0])

        # Cluster boxes by horizontal proximity (digits in a number have max gap <= 24px)
        clusters = []
        curr_cluster = [boxes[0]]
        for b in boxes[1:]:
            last_b = curr_cluster[-1]
            gap = b[0] - (last_b[0] + last_b[2])
            if gap <= 24:
                curr_cluster.append(b)
            else:
                clusters.append(curr_cluster)
                curr_cluster = [b]
        clusters.append(curr_cluster)

        # Select the main digit cluster (the actual resource number)
        main_cluster = max(clusters, key=len)

        # Baseline Y consistency check: all digits in a line share the same Y baseline
        med_y = np.median([b[1] for b in main_cluster])
        main_cluster = [b for b in main_cluster if abs(b[1] - med_y) <= 5]

        # Merge overlapping/fragmented components
        merged = []
        for b in main_cluster:
            if not merged:
                merged.append(b)
            else:
                lx, ly, lw, lh = merged[-1]
                if b[0] < lx + lw - 2:  # Overlap in X
                    nx = min(lx, b[0])
                    ny = min(ly, b[1])
                    nw = max(lx + lw, b[0] + b[2]) - nx
                    nh = max(ly + lh, b[1] + b[3]) - ny
                    merged[-1] = (nx, ny, nw, nh)
                else:
                    merged.append(b)

        digits = []
        for bx, by, bw, bh in merged:
            aspect = bw / float(bh)
            # In CoC font, digit '1' is exceptionally narrow (aspect < 0.52)
            if aspect < 0.52:
                digits.append("1")
                continue

            char_patch = slice_img[by:by + bh, bx:bx + bw]

            # Match against scaled templates using IoU (Intersection over Union)
            best_iou = -1.0
            best_d = "?"

            for d, tmpl in DIGIT_TEMPLATES.items():
                th, tw = tmpl.shape
                # Scale template width proportionally to match candidate height bh
                scaled_tw = max(1, int(round(tw * (bh / float(th)))))
                scaled_tmpl = cv2.resize(tmpl, (scaled_tw, bh), interpolation=cv2.INTER_NEAREST)

                # Center-pad both onto a shared canvas
                canvas_w = max(bw, scaled_tw) + 4
                canvas_h = bh + 4
                p_char = np.zeros((canvas_h, canvas_w), dtype=np.uint8)
                p_tmpl = np.zeros((canvas_h, canvas_w), dtype=np.uint8)

                p_char[2:2 + bh, (canvas_w - bw) // 2:(canvas_w - bw) // 2 + bw] = char_patch
                p_tmpl[2:2 + bh, (canvas_w - scaled_tw) // 2:(canvas_w - scaled_tw) // 2 + scaled_tw] = scaled_tmpl

                intersection = np.sum((p_char > 128) & (p_tmpl > 128))
                union = np.sum((p_char > 128) | (p_tmpl > 128))
                iou = intersection / float(union) if union > 0 else 0.0

                if iou > best_iou:
                    best_iou = iou
                    best_d = d

            # Reject noise specks or clouds that don't match Supercell font
            if best_iou < 0.30:
                return None, ""

            digits.append(best_d)

        digit_str = "".join(digits)
        # In Builder Base, resources are at least 3 digits (e.g. 500, 10,000, 718,938).
        # Cloud or noise fragments typically have only 1 or 2 stray characters.
        if len(digit_str) < 3:
            return None, ""

        try:
            val = int(digit_str) if digit_str else None
        except ValueError:
            val = None
        return val, digit_str

    gold_val, gold_str = _parse_slice(gold_slice)
    elixir_val, elixir_str = _parse_slice(elixir_slice)

    return gold_val, elixir_val, gold_str, elixir_str, meta


# ─────────────────────────────────────────────────────────────────────────────
#  BLUESTACKS WINDOW RESOURCE READER
# ─────────────────────────────────────────────────────────────────────────────

class BlueStacksResourceReader:
    """Manages ROI capture and reading for BlueStacks window."""

    def __init__(self):
        # Default relative ROI within BlueStacks window:
        # X: 73.5% -> 98% (top right), Y: 3.8% -> 16.8% (Gold & Elixir bars only, excludes Gems)
        self.rel_x = 0.735
        self.rel_y = 0.038
        self.rel_w = 0.245
        self.rel_h = 0.130

    def capture_roi(self, win_rect: dict) -> np.ndarray:
        """
        Captures the resource bar area from the BlueStacks window.
        win_rect must have keys 'x', 'y', 'w', 'h'.
        """
        if not win_rect:
            return None

        wx, wy = win_rect["x"], win_rect["y"]
        ww, wh = win_rect["w"], win_rect["h"]

        roi_x = int(wx + ww * self.rel_x)
        roi_y = int(wy + wh * self.rel_y)
        roi_w = int(ww * self.rel_w)
        roi_h = int(wh * self.rel_h)

        return capture_screen_rect(roi_x, roi_y, roi_w, roi_h)

    def read(self, win_rect: dict) -> dict:
        """
        Reads Gold & Elixir from BlueStacks window.
        Returns dict with parsed values, strings, crop, and success flag.
        """
        crop = self.capture_roi(win_rect)
        if crop is None or crop.size == 0:
            return {
                "success": False,
                "gold": None,
                "elixir": None,
                "raw_gold": "",
                "raw_elixir": "",
                "crop": None,
                "is_clouds": False,
                "is_blank": True,
                "error": "Failed to capture window ROI"
            }

        gold, elixir, g_str, e_str, meta = read_resource_numbers(crop)
        success = (gold is not None) and (elixir is not None)

        err_msg = ""
        if not success:
            if meta.get("is_clouds"):
                err_msg = "Cloud transition in progress (screen obscured)"
            elif meta.get("is_blank"):
                err_msg = "Black or blank screen"
            else:
                err_msg = "Could not detect complete resource numbers"

        return {
            "success": success,
            "gold": gold,
            "elixir": elixir,
            "raw_gold": g_str,
            "raw_elixir": e_str,
            "crop": crop,
            "is_clouds": meta.get("is_clouds", False),
            "is_blank": meta.get("is_blank", False),
            "error": err_msg,
            "timestamp": time.time(),
        }


# ─────────────────────────────────────────────────────────────────────────────
#  LOOT SESSION TRACKER & ANALYTICS
# ─────────────────────────────────────────────────────────────────────────────

class LootSessionTracker:
    """
    Tracks farming session metrics:
    - Starting vs Current Resources
    - Net Loot Gained: (Current - Starting)
    - Loot Speed: (Loot Gained / Run Time) * 3600 -> Loot/hr
    - Attacks / Runs Completed
    - History data points for graphing or analysis
    """

    def __init__(self):
        self.is_active = False
        self.start_time = 0.0
        self.pause_time = 0.0
        self.total_paused_sec = 0.0
        self.is_paused = False

        self.start_gold = None
        self.start_elixir = None
        self.current_gold = None
        self.current_elixir = None

        self.runs_completed = 0
        self.history = []  # [(timestamp, elapsed, gold_gain, elixir_gain)]
        self.listeners = []

    def add_listener(self, callback):
        """Add a callback to receive updates: callback(metrics_dict)."""
        if callback not in self.listeners:
            self.listeners.append(callback)

    def notify_listeners(self):
        metrics = self.get_metrics()
        for cb in self.listeners:
            try:
                cb(metrics)
            except Exception:
                pass

    def start_session(self, initial_gold=None, initial_elixir=None):
        """Start a new farming session."""
        self.is_active = True
        self.is_paused = False
        self.start_time = time.time()
        self.total_paused_sec = 0.0
        self.pause_time = 0.0
        self.runs_completed = 0
        self.history.clear()

        self.start_gold = initial_gold
        self.start_elixir = initial_elixir
        self.current_gold = initial_gold
        self.current_elixir = initial_elixir

        self.notify_listeners()

    def set_paused(self, paused: bool):
        if not self.is_active:
            return
        if paused and not self.is_paused:
            self.is_paused = True
            self.pause_time = time.time()
        elif not paused and self.is_paused:
            self.is_paused = False
            self.total_paused_sec += time.time() - self.pause_time
            self.pause_time = 0.0
        self.notify_listeners()

    def stop_session(self):
        """Stop tracking session."""
        self.is_active = False
        self.is_paused = False
        self.notify_listeners()

    def reset(self):
        """Reset all tracked metrics to zero."""
        self.is_active = False
        self.is_paused = False
        self.start_time = 0.0
        self.total_paused_sec = 0.0
        self.start_gold = None
        self.start_elixir = None
        self.current_gold = None
        self.current_elixir = None
        self.runs_completed = 0
        self.history.clear()
        self.notify_listeners()

    def update_resources(self, gold: int, elixir: int, increment_run=False):
        """Update current resource numbers read from screen."""
        if gold is None and elixir is None:
            return

        # Sanity check: prevent cloud noise or glitch from corrupting realistic numbers.
        # If we already have a baseline, reject impossible plunge (< 1000 while baseline is > 10000)
        if self.start_gold is not None and gold is not None and self.start_gold > 10000 and gold < 1000:
            return
        if self.start_elixir is not None and elixir is not None and self.start_elixir > 10000 and elixir < 1000:
            return

        # If starting values were not yet recorded, set them now
        if self.start_gold is None and gold is not None:
            self.start_gold = gold
        if self.start_elixir is None and elixir is not None:
            self.start_elixir = elixir

        if gold is not None:
            self.current_gold = gold
        if elixir is not None:
            self.current_elixir = elixir

        if increment_run:
            self.runs_completed += 1

        elapsed = self.get_elapsed_seconds()
        g_gain = (self.current_gold - self.start_gold) if (self.start_gold is not None and self.current_gold is not None) else 0
        e_gain = (self.current_elixir - self.start_elixir) if (self.start_elixir is not None and self.current_elixir is not None) else 0

        self.history.append((time.time(), elapsed, g_gain, e_gain))
        self.notify_listeners()

    def get_elapsed_seconds(self) -> float:
        if not self.is_active or self.start_time == 0.0:
            return 0.0
        now = self.pause_time if self.is_paused else time.time()
        return max(0.0, now - self.start_time - self.total_paused_sec)

    def get_metrics(self) -> dict:
        """Calculates and returns all analytics metrics formatted for UI display."""
        elapsed_sec = self.get_elapsed_seconds()

        # Format elapsed time as HH:MM:SS
        hours = int(elapsed_sec // 3600)
        minutes = int((elapsed_sec % 3600) // 60)
        seconds = int(elapsed_sec % 60)
        elapsed_str = f"{hours:02d}h {minutes:02d}m {seconds:02d}s"

        # Net gains: Current - Starting
        if self.start_gold is not None and self.current_gold is not None:
            gold_gained = max(0, self.current_gold - self.start_gold)
        else:
            gold_gained = 0

        if self.start_elixir is not None and self.current_elixir is not None:
            elixir_gained = max(0, self.current_elixir - self.start_elixir)
        else:
            elixir_gained = 0

        total_gained = gold_gained + elixir_gained

        # Hourly Rates: (Loot / elapsed_seconds) * 3600
        if elapsed_sec > 5:
            gold_rate = (gold_gained / elapsed_sec) * 3600.0
            elixir_rate = (elixir_gained / elapsed_sec) * 3600.0
            total_rate = (total_gained / elapsed_sec) * 3600.0
        else:
            gold_rate = 0.0
            elixir_rate = 0.0
            total_rate = 0.0

        # Averages per attack/run
        if self.runs_completed > 0:
            avg_gold = gold_gained / self.runs_completed
            avg_elixir = elixir_gained / self.runs_completed
        else:
            avg_gold = 0.0
            avg_elixir = 0.0

        return {
            "is_active": self.is_active,
            "is_paused": self.is_paused,
            "elapsed_sec": elapsed_sec,
            "elapsed_str": elapsed_str,
            "start_gold": self.start_gold,
            "start_elixir": self.start_elixir,
            "current_gold": self.current_gold,
            "current_elixir": self.current_elixir,
            "gold_gained": gold_gained,
            "elixir_gained": elixir_gained,
            "total_gained": total_gained,
            "gold_rate_hr": gold_rate,
            "elixir_rate_hr": elixir_rate,
            "total_rate_hr": total_rate,
            "runs_completed": self.runs_completed,
            "avg_gold_per_run": avg_gold,
            "avg_elixir_per_run": avg_elixir,
        }
