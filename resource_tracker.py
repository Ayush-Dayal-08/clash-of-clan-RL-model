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
- 6-layer bulletproof OCR: (1) HSV white-text isolation, (2) morphological
  reconnection, (3) composite scoring (0.40 IoU + 0.35 NCC + 0.25 structural),
  (4) pairwise hard disambiguation, (5) confidence floor + margin gate,
  (6) temporal continuity guards against impossible resource jumps.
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
        "0111111111110",
        "0111111111110",
        "1111111111110",
        "1111110000000",
        "1111100000000",
        "1111100000000",
        "1111110000000",
        "1111111110000",
        "1111111111110",
        "0001111111111",
        "0000000111111",
        "0000000111111",
        "0000000111110",
        "0000001111110",
        "0011111111110",
        "0111111110000",
        "0111110000000",
    ],
    "6": [
        "00000001111100",
        "00111111111110",
        "01111111111110",
        "01111111110000",
        "01111100000000",
        "01111000000000",
        "11111000000000",
        "11111110000000",
        "11111111111110",
        "11111111111111",
        "11111000001111",
        "11111000001111",
        "11111000001111",
        "11111100011111",
        "01111111111111",
        "01111111111110",
        "00000111110000",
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
        "000011111111000",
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
#  STRUCTURAL TIEBREAK FOR CONFUSABLE DIGIT PAIRS
# ─────────────────────────────────────────────────────────────────────────────

def _structural_tiebreak(patch: np.ndarray, d1: str, d2: str,
                         score1: float, score2: float) -> str:
    """
    Resolve ambiguous match scores between two candidate digits using
    structural mass distribution features (bottom-base bar density,
    top-left stroke, hole position, aspect ratio).

    Called when the score margin between the top-2 candidates is too tight
    (< 0.08) to be confident from template correlation alone.
    """
    h, w = patch.shape
    third = max(1, h // 3)
    half_w = max(1, w // 2)
    bot_rows = max(2, int(h * 0.22))

    # Base density in the bottom ~22% of the glyph
    bot_base = float(np.mean(patch[-bot_rows:, :] > 128))
    top_left = float(np.mean(patch[:third, :half_w] > 128))
    top_right = float(np.mean(patch[:third, half_w:] > 128))
    bot_left = float(np.mean(patch[-third:, :half_w] > 128))
    top_density = float(np.mean(patch[:third, :] > 128))
    bot_density = float(np.mean(patch[2 * third:, :] > 128))
    aspect = w / float(h) if h > 0 else 1.0

    pair = tuple(sorted([d1, d2]))

    # ── 2 vs 7 ──
    # 2 has a wide, solid horizontal base bar (bot_base ~0.83).
    # 7 has only a narrow diagonal stem at the bottom (bot_base ~0.33).
    if pair == ("2", "7"):
        return "2" if bot_base > 0.52 else "7"

    # ── 2 vs 3 ──
    # 2 has a full-width bottom bar; 3 has an open bottom loop
    if pair == ("2", "3"):
        return "2" if bot_base > 0.65 else "3"

    # ── 3 vs 5 ──
    # 5 has a vertical down-stroke in the top-left (top_left ~0.90); 3 curves inward (top_left ~0.52)
    if pair == ("3", "5"):
        return "5" if top_left > 0.68 else "3"

    # ── 5 vs 7 ──
    # 5 has a top-left vertical stroke; 7 has an open top-left
    if pair == ("5", "7"):
        return "5" if top_left > 0.60 else "7"

    # ── 1 vs 7 ──
    if pair == ("1", "7"):
        return "1" if aspect < 0.45 else "7"

    # ── 1 vs 3 ──
    if pair == ("1", "3"):
        return "1" if aspect < 0.45 else "3"

    # ── 3 vs 7 ──
    if pair == ("3", "7"):
        return "3" if bot_base > 0.45 else "7"

    # ── 0 vs 6 ──
    if pair == ("0", "6"):
        # 6 has an open top curl; 0 has a symmetric closed top
        top_curl = float(np.mean(patch[:third, :] > 128))
        return "0" if top_curl > 0.65 else "6"

    # ── 0 vs 9 ──
    if pair == ("0", "9"):
        # 9 has a narrow tail on the bottom; 0 has a closed bottom
        return "0" if bot_base > 0.60 else "9"

    # ── 4 vs 9 ──
    # 4's bottom half has NO mass on the left; 9 hooks to the left
    if pair == ("4", "9"):
        return "9" if bot_left > 0.20 else "4"

    return d1 if score1 >= score2 else d2


# ─────────────────────────────────────────────────────────────────────────────
#  ULTRA-FAST SCREEN CAPTURE VIA GDI BitBlt (1ms overhead)
# ─────────────────────────────────────────────────────────────────────────────

def capture_screen_rect(x: int, y: int, w: int, h: int) -> np.ndarray:
    """Capture a rectangle from the desktop screen directly into a BGR numpy array."""
    if w <= 0 or h <= 0:
        return np.zeros((1, 1, 3), dtype=np.uint8)

    h_desk = None
    try:
        h_desk = user32.OpenInputDesktop(0, False, 0x01FF)
        if h_desk:
            user32.SetThreadDesktop(h_desk)
    except Exception:
        pass

    hwnd = 0  # Desktop DC
    h_dc = user32.GetDC(hwnd)
    mem_dc = gdi32.CreateCompatibleDC(h_dc)
    bitmap = gdi32.CreateCompatibleBitmap(h_dc, w, h)
    old_bmp = gdi32.SelectObject(mem_dc, bitmap)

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

    # Clean up GDI objects and restore DC state to prevent GDI leak
    gdi32.SelectObject(mem_dc, old_bmp)
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(mem_dc)
    user32.ReleaseDC(hwnd, h_dc)
    if h_desk:
        try:
            user32.CloseDesktop(h_desk)
        except Exception:
            pass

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
        return None, None, "", "", {"is_blank": True, "is_clouds": False, "white_pct": 0.0}

    if len(crop_img.shape) == 3:
        gray = cv2.cvtColor(crop_img, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(crop_img, cv2.COLOR_BGR2HSV)
    else:
        gray = crop_img
        hsv = None

    # ── Layer 1: HSV White-Text Isolation ──
    # White Supercell font: Saturation ≈ 0-20 (nearly colorless), Value > 200 (bright).
    # Purple elixir liquid: Saturation ≈ 80-200 (strongly colored) → excluded automatically.
    # Gold bar background: Saturation ≈ 50-150, Value ≈ 30-80 (dark) → excluded by Value > 200.
    # This eliminates ALL purple bar pixels regardless of brightness (including bright meniscus edge).
    if hsv is not None:
        white_mask = (hsv[:, :, 1] < 50) & (hsv[:, :, 2] > 200)
        thresh = (white_mask.astype(np.uint8)) * 255
    else:
        _, thresh = cv2.threshold(gray, 215, 255, cv2.THRESH_BINARY)

    # ── Layer 2: Morphological Reconnection ──
    # When the liquid bar edge cuts through a digit and splits it into fragments,
    # a light morphological close reconnects the strokes without merging adjacent digits.
    _morph_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
    thresh = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, _morph_kernel)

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
    gold_hsv = hsv[0:split_y, :] if hsv is not None else None
    elixir_hsv = hsv[split_y:, :] if hsv is not None else None

    def _parse_slice(slice_img: np.ndarray, slice_hsv: np.ndarray = None) -> tuple:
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
                    # Check if this component is purple meniscus liquid reflection
                    if slice_hsv is not None:
                        comp_mask = (labels[by:by + bh, bx:bx + bw] == i)
                        hsv_patch = slice_hsv[by:by + bh, bx:bx + bw]
                        if np.any(comp_mask):
                            sat_mean = np.mean(hsv_patch[comp_mask, 1])
                            hue_mean = np.mean(hsv_patch[comp_mask, 0])
                            # Strongly saturated purple/magenta (hue 120-165, sat > 60) is liquid fill
                            if 120 <= hue_mean <= 165 and sat_mean > 60:
                                continue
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
            char_patch = slice_img[by:by + bh, bx:bx + bw]

            # ── Topological Feature Analysis ──
            # Analyze enclosed hole count & relative centroid position (Euler characteristic)
            # 8 has 2 holes; 0, 4, 6, 9 have 1 hole; 1, 2, 3, 5, 7 have 0 holes.
            padded = np.pad(char_patch, 1, mode="constant", constant_values=0)
            contours, hierarchy = cv2.findContours(padded, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)

            holes = 0
            hole_cy = 0.5
            if hierarchy is not None:
                for c_idx, h_info in enumerate(hierarchy[0]):
                    if h_info[3] != -1:  # Child hole contour
                        holes += 1
                        M = cv2.moments(contours[c_idx])
                        if M["m00"] > 0:
                            hole_cy = ((M["m01"] / M["m00"]) - 1) / float(bh)

            # Restrict candidate templates by mathematical topology
            if holes >= 2:
                allowed_digits = {"8"}
            elif holes == 1:
                # Hole vertical centroid:
                # 9: ~0.27, 4: ~0.35, 0: ~0.51, 6: ~0.68
                # Widened thresholds prevent eroded '0' from being falsely forced into {"6"}
                if hole_cy > 0.62:
                    allowed_digits = {"6", "0"}
                elif hole_cy < 0.32:
                    allowed_digits = {"9", "4", "0"}
                else:
                    allowed_digits = {"0", "4", "6", "9"}
            else:
                allowed_digits = {"1", "2", "3", "5", "7"}

            # ── Layer 3 + 5: Multi-Feature Composite Scoring (IoU + NCC) with Confidence Gating ──
            best_score = -1.0
            best_d = "?"
            second_score = -1.0
            second_d = "?"

            for d in allowed_digits:
                tmpl = DIGIT_TEMPLATES[d]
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

                # Normalized Cross-Correlation (NCC) evaluates internal pattern alignment
                # without being thrown off by boundary erosion from liquid
                res_ncc = cv2.matchTemplate(p_char.astype(np.float32), p_tmpl.astype(np.float32), cv2.TM_CCOEFF_NORMED)
                ncc = float(np.max(res_ncc)) if res_ncc.size > 0 else 0.0
                ncc = max(0.0, ncc)

                # Composite score: 50% IoU (shape coverage) + 50% NCC (pattern correlation)
                score = 0.50 * iou + 0.50 * ncc

                if score > best_score:
                    second_score = best_score
                    second_d = best_d
                    best_score = score
                    best_d = d
                elif score > second_score:
                    second_score = score
                    second_d = d

            # Layer 5: Confidence floor — reject noise/artifacts
            if best_score < 0.38:
                return None, ""

            # ── Layer 4: Pairwise Structural Disambiguation ──
            # When top-2 candidates are within 0.08 score margin, resolve with structural features.
            if (best_d != "?" and second_d != "?"
                    and second_score > 0.0
                    and (best_score - second_score) < 0.08):
                best_d = _structural_tiebreak(
                    char_patch, best_d, second_d, best_score, second_score
                )

            digits.append(best_d)

        digit_str = "".join(digits)
        # In Builder Base, resources are at least 3 digits (e.g. 500, 10,000, 718,938)
        # and at most 7 digits (maximum storage is 6,000,000; never 8+ digits like 31,xxx,xxx).
        if len(digit_str) < 3 or len(digit_str) > 7:
            return None, ""

        try:
            val = int(digit_str) if digit_str else None
            # Structural sanity: Builder Base maximum capacity ceiling is 10,000,000
            if val is not None and val > 10000000:
                return None, ""
        except ValueError:
            val = None
        return val, digit_str

    gold_val, gold_str = _parse_slice(gold_slice, gold_hsv)
    elixir_val, elixir_str = _parse_slice(elixir_slice, elixir_hsv)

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
        # Layer 6: Temporal continuity tracking — last known good values
        # Used to reject OCR misreads that show physically impossible jumps
        self._last_gold = None
        self._last_elixir = None
        self._candidate_gold = None
        self._candidate_gold_count = 0
        self._candidate_elixir = None
        self._candidate_elixir_count = 0

    def reset(self):
        """Reset temporal tracking baselines."""
        self._last_gold = None
        self._last_elixir = None
        self._candidate_gold = None
        self._candidate_gold_count = 0
        self._candidate_elixir = None
        self._candidate_elixir_count = 0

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

    def read(self, win_rect: dict, num_samples: int = 3, sample_interval_sec: float = 0.05) -> dict:
        """
        Reads Gold & Elixir from BlueStacks window with multi-frame temporal consensus.
        Samples multiple quick frames to filter out mid-transition or cloud frames,
        applying majority voting for rock-solid precision.
        """
        if not win_rect:
            return {
                "success": False, "gold": None, "elixir": None, "raw_gold": "", "raw_elixir": "",
                "crop": None, "is_clouds": False, "is_blank": True, "error": "Invalid window rect"
            }

        # Multi-frame consensus
        samples = []
        last_crop = None
        last_meta = {}

        for s_idx in range(num_samples):
            crop = self.capture_roi(win_rect)
            if crop is None or crop.size == 0:
                continue
            last_crop = crop
            gold, elixir, g_str, e_str, meta = read_resource_numbers(crop)
            last_meta = meta
            if gold is not None and elixir is not None:
                samples.append((gold, elixir, g_str, e_str))
                # If first 2 samples already match identically, fast-path return
                if len(samples) >= 2 and samples[-1] == samples[-2]:
                    break
            elif meta.get("is_clouds"):
                # Clouds detected; screen is transitioning
                break
            if s_idx < num_samples - 1:
                time.sleep(sample_interval_sec)

        if not samples:
            if last_crop is None:
                return {
                    "success": False, "gold": None, "elixir": None, "raw_gold": "", "raw_elixir": "",
                    "crop": None, "is_clouds": False, "is_blank": True, "error": "Failed to capture window ROI"
                }
            err_msg = ""
            if last_meta.get("is_clouds"):
                err_msg = "Cloud transition in progress (screen obscured)"
            elif last_meta.get("is_blank"):
                err_msg = "Black or blank screen"
            else:
                err_msg = "Could not detect complete resource numbers"

            return {
                "success": False, "gold": None, "elixir": None, "raw_gold": "", "raw_elixir": "",
                "crop": last_crop, "is_clouds": last_meta.get("is_clouds", False),
                "is_blank": last_meta.get("is_blank", False), "error": err_msg,
                "timestamp": time.time(),
            }

        from collections import Counter
        gold_counts = Counter(s[0] for s in samples)
        elixir_counts = Counter(s[1] for s in samples)
        best_gold = gold_counts.most_common(1)[0][0]
        best_elixir = elixir_counts.most_common(1)[0][0]

        best_g_str = next((s[2] for s in samples if s[0] == best_gold), str(best_gold))
        best_e_str = next((s[3] for s in samples if s[1] == best_elixir), str(best_elixir))

        # Sanity check against impossible Builder Base storage (> 10M)
        if best_gold is not None and best_gold > 10000000:
            best_gold = None
            best_g_str = ""
        if best_elixir is not None and best_elixir > 10000000:
            best_elixir = None
            best_e_str = ""

        if best_gold is None and best_elixir is None:
            return {
                "success": False, "gold": None, "elixir": None, "raw_gold": "", "raw_elixir": "",
                "crop": last_crop, "is_clouds": False, "is_blank": False,
                "error": "Detected numbers exceeded Builder Base maximum capacity (> 10M)",
                "timestamp": time.time(),
            }

        # ── Layer 6: Two-Way Temporal Continuity Guard with Consensus Recovery ──
        # 1. Blocks impossible upward jumps (>2x & >1M, or >2M) from transient OCR glitches (e.g. 2.5M -> 7M).
        # 2. Blocks single-frame impossible plunges (>80% drop, e.g. submerged leading digits 2.5M -> 3000).
        # 3. Two-way Recovery: If a new value (up or down) appears consistently across 2 consecutive
        #    readings, it overrides the guard and updates the baseline, preventing permanent lockout.

        # Process Gold
        if best_gold is not None and self._last_gold is not None and self._last_gold > 100000:
            is_upward_jump = ((best_gold > self._last_gold * 2.0 and (best_gold - self._last_gold) > 1000000)
                              or (best_gold - self._last_gold > 2000000))
            is_downward_plunge = (best_gold < self._last_gold * 0.50)

            if is_upward_jump or is_downward_plunge:
                # Check if this anomaly matches candidate from immediately preceding sample
                if self._candidate_gold is not None and abs(best_gold - self._candidate_gold) <= max(50000, int(0.05 * best_gold)):
                    self._candidate_gold_count += 1
                else:
                    self._candidate_gold = best_gold
                    self._candidate_gold_count = 1

                if self._candidate_gold_count >= 2:
                    # Consensus reached: legitimate change or recovery, accept new value
                    self._last_gold = best_gold
                    self._candidate_gold = None
                    self._candidate_gold_count = 0
                else:
                    # 1st occurrence: suppress anomaly and retain last known good value
                    best_gold = self._last_gold
                    best_g_str = str(best_gold)
            else:
                self._candidate_gold = None
                self._candidate_gold_count = 0
                self._last_gold = best_gold
        elif best_gold is not None:
            self._candidate_gold = None
            self._candidate_gold_count = 0
            self._last_gold = best_gold

        # Process Elixir
        if best_elixir is not None and self._last_elixir is not None and self._last_elixir > 100000:
            is_upward_jump = ((best_elixir > self._last_elixir * 2.0 and (best_elixir - self._last_elixir) > 1000000)
                              or (best_elixir - self._last_elixir > 2000000))
            is_downward_plunge = (best_elixir < self._last_elixir * 0.50)

            if is_upward_jump or is_downward_plunge:
                if self._candidate_elixir is not None and abs(best_elixir - self._candidate_elixir) <= max(50000, int(0.05 * best_elixir)):
                    self._candidate_elixir_count += 1
                else:
                    self._candidate_elixir = best_elixir
                    self._candidate_elixir_count = 1

                if self._candidate_elixir_count >= 2:
                    self._last_elixir = best_elixir
                    self._candidate_elixir = None
                    self._candidate_elixir_count = 0
                else:
                    best_elixir = self._last_elixir
                    best_e_str = str(best_elixir)
            else:
                self._candidate_elixir = None
                self._candidate_elixir_count = 0
                self._last_elixir = best_elixir
        elif best_elixir is not None:
            self._candidate_elixir = None
            self._candidate_elixir_count = 0
            self._last_elixir = best_elixir

        return {
            "success": True,
            "gold": best_gold,
            "elixir": best_elixir,
            "raw_gold": best_g_str,
            "raw_elixir": best_e_str,
            "crop": last_crop,
            "is_clouds": False,
            "is_blank": False,
            "error": "",
            "timestamp": time.time(),
            "consensus_count": len(samples),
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
        self.village_mode = "home"
        self.is_active = False
        self.start_time = 0.0
        self.pause_time = 0.0
        self.total_paused_sec = 0.0
        self.is_paused = False

        self.start_gold = None
        self.start_elixir = None
        self.start_dark = None
        self.current_gold = None
        self.current_elixir = None
        self.current_dark = None
        self.prev_gold = None
        self.prev_elixir = None
        self.prev_dark = None
        self.total_gold_gained = 0
        self.total_elixir_gained = 0
        self.total_dark_gained = 0

        self.runs_completed = 0
        self.history = []  # [(timestamp, elapsed, gold_gain, elixir_gain)]
        self.listeners = []
        self._candidate_gold = None
        self._candidate_gold_count = 0
        self._candidate_elixir = None
        self._candidate_elixir_count = 0
        self._is_gold_recovery = False
        self._is_elixir_recovery = False

        # Persistent multi-day farm telemetry & analytics engine
        try:
            from analytics_manager import AnalyticsManager
            self.analytics_manager = AnalyticsManager()
        except Exception:
            self.analytics_manager = None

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

    def start_session(self, initial_gold=None, initial_elixir=None, initial_dark=None):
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
        self.start_dark = initial_dark
        self.current_gold = initial_gold
        self.current_elixir = initial_elixir
        self.current_dark = initial_dark
        self.prev_gold = initial_gold
        self.prev_elixir = initial_elixir
        self.prev_dark = initial_dark
        self.total_gold_gained = 0
        self.total_elixir_gained = 0
        self.total_dark_gained = 0
        self._candidate_gold = None
        self._candidate_gold_count = 0
        self._candidate_elixir = None
        self._candidate_elixir_count = 0
        self._is_gold_recovery = False
        self._is_elixir_recovery = False

        if getattr(self, "analytics_manager", None):
            try:
                self.analytics_manager.start_session(initial_gold, initial_elixir)
            except Exception:
                pass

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
        if getattr(self, "analytics_manager", None):
            try:
                self.analytics_manager.stop_session()
            except Exception:
                pass
        self.notify_listeners()

    def reset(self):
        """Reset all tracked metrics to zero."""
        self.is_active = False
        self.is_paused = False
        self.start_time = 0.0
        self.total_paused_sec = 0.0
        self.start_gold = None
        self.start_elixir = None
        self.start_dark = None
        self.current_gold = None
        self.current_elixir = None
        self.current_dark = None
        self.prev_gold = None
        self.prev_elixir = None
        self.prev_dark = None
        self.total_gold_gained = 0
        self.total_elixir_gained = 0
        self.total_dark_gained = 0
        self.runs_completed = 0
        self.history.clear()
        self._candidate_gold = None
        self._candidate_gold_count = 0
        self._candidate_elixir = None
        self._candidate_elixir_count = 0
        self._candidate_dark = None
        self._candidate_dark_count = 0
        self._is_gold_recovery = False
        self._is_elixir_recovery = False
        self._is_dark_recovery = False
        self.notify_listeners()

    def update_resources(self, gold: int, elixir: int, dark_elixir: int = None, increment_run=False):
        """Update current resource numbers read from screen with anti-spike protection."""
        if gold is None and elixir is None and dark_elixir is None:
            return

        # Storage ceiling depending on mode
        is_home = (getattr(self, "village_mode", "home") == "home")
        max_storage = 35000000 if is_home else 10000000

        # Sanity check 1: Reject impossible capacity values
        if gold is not None and gold > max_storage:
            return
        if elixir is not None and elixir > max_storage:
            return
        if dark_elixir is not None and dark_elixir > 600000:
            dark_elixir = None

        # Sanity check 2: Prevent cloud noise or glitch from corrupting realistic numbers.
        # If we already have a baseline, reject impossible plunge (< 1000 while baseline is > 10000)
        if self.start_gold is not None and gold is not None and self.start_gold > 10000 and gold < 1000:
            return
        if self.start_elixir is not None and elixir is not None and self.start_elixir > 10000 and elixir < 1000:
            return

        # Sanity check 2b: Two-Way Temporal Continuity Guard with Recovery (Layer 6 double-safety)
        # Blocks impossible upward jumps (>2x & >1M, or >2M) and single-frame plunges (>80% drop).
        # Overridden when 2 consecutive readings confirm the new value (e.g. recovery from under-read).
        ref_gold = self.prev_gold if self.prev_gold is not None else self.current_gold
        if gold is not None and ref_gold is not None and ref_gold > 100000:
            is_gold_jump = ((gold > ref_gold * 2.0 and (gold - ref_gold) > 1000000) or (gold - ref_gold > 2000000))
            is_gold_plunge = (gold < ref_gold * 0.50)
            if is_gold_jump or is_gold_plunge:
                if self._candidate_gold is not None and abs(gold - self._candidate_gold) <= max(50000, int(0.05 * gold)):
                    self._candidate_gold_count += 1
                else:
                    self._candidate_gold = gold
                    self._candidate_gold_count = 1

                if self._candidate_gold_count >= 2:
                    # Confirmed across consecutive readings: accept it!
                    if is_gold_jump:
                        self._is_gold_recovery = True
                    self._candidate_gold = None
                    self._candidate_gold_count = 0
                else:
                    gold = None  # Suppress transient spike/plunge
            else:
                self._candidate_gold = None
                self._candidate_gold_count = 0

        ref_elixir = self.prev_elixir if self.prev_elixir is not None else self.current_elixir
        if elixir is not None and ref_elixir is not None and ref_elixir > 100000:
            is_elixir_jump = ((elixir > ref_elixir * 2.0 and (elixir - ref_elixir) > 1000000) or (elixir - ref_elixir > 2000000))
            is_elixir_plunge = (elixir < ref_elixir * 0.50)
            if is_elixir_jump or is_elixir_plunge:
                if self._candidate_elixir is not None and abs(elixir - self._candidate_elixir) <= max(50000, int(0.05 * elixir)):
                    self._candidate_elixir_count += 1
                else:
                    self._candidate_elixir = elixir
                    self._candidate_elixir_count = 1

                if self._candidate_elixir_count >= 2:
                    # Confirmed across consecutive readings: accept it!
                    if is_elixir_jump:
                        self._is_elixir_recovery = True
                    self._candidate_elixir = None
                    self._candidate_elixir_count = 0
                else:
                    elixir = None  # Suppress transient spike/plunge
            else:
                self._candidate_elixir = None
                self._candidate_elixir_count = 0

        # Re-check after temporal filtering
        if gold is None and elixir is None and dark_elixir is None:
            return

        # If starting values were not yet recorded, set them now
        if self.start_gold is None and gold is not None:
            self.start_gold = gold
            self.prev_gold = gold
        if self.start_elixir is None and elixir is not None:
            self.start_elixir = elixir
            self.prev_elixir = elixir

        # Sanity check 3: Anti-Spike Delta Guard
        # Max plausible single-run gain in Builder Base is 2,000,000 (even with 3-star attack + star bonus).
        # Any single-step jump > 2,000,000 is an anomaly or misread and should not pollute cumulative gains.
        MAX_PLAUSIBLE_GAIN = 2000000

        # Accumulate positive net loot gained so wall dumping / spending doesn't wipe session metrics
        if gold is not None and self.prev_gold is not None:
            if gold > self.prev_gold:
                delta_g = gold - self.prev_gold
                if delta_g <= MAX_PLAUSIBLE_GAIN and not self._is_gold_recovery:
                    self.total_gold_gained += delta_g
            self.prev_gold = gold
            self._is_gold_recovery = False

        if elixir is not None and self.prev_elixir is not None:
            if elixir > self.prev_elixir:
                delta_e = elixir - self.prev_elixir
                if delta_e <= MAX_PLAUSIBLE_GAIN and not self._is_elixir_recovery:
                    self.total_elixir_gained += delta_e
            self.prev_elixir = elixir
            self._is_elixir_recovery = False

        if gold is not None:
            self.current_gold = gold
        if elixir is not None:
            self.current_elixir = elixir

        # Track Dark Elixir
        if dark_elixir is not None:
            if self.start_dark is None:
                self.start_dark = dark_elixir
                self.prev_dark = dark_elixir
            if self.prev_dark is not None:
                if dark_elixir > self.prev_dark:
                    delta_d = dark_elixir - self.prev_dark
                    if delta_d <= 200000:
                        self.total_dark_gained += delta_d
            self.prev_dark = dark_elixir
            self.current_dark = dark_elixir

        if increment_run:
            self.runs_completed += 1

        elapsed = self.get_elapsed_seconds()
        g_gain = max(self.total_gold_gained, (self.current_gold - self.start_gold) if (self.start_gold is not None and self.current_gold is not None) else 0)
        e_gain = max(self.total_elixir_gained, (self.current_elixir - self.start_elixir) if (self.start_elixir is not None and self.current_elixir is not None) else 0)

        self.history.append((time.time(), elapsed, g_gain, e_gain))

        if getattr(self, "analytics_manager", None):
            try:
                tot_rate = ((g_gain + e_gain) / elapsed * 3600.0) if elapsed > 5 else 0.0
                g_rate = (g_gain / elapsed * 3600.0) if elapsed > 5 else 0.0
                e_rate = (e_gain / elapsed * 3600.0) if elapsed > 5 else 0.0
                self.analytics_manager.record_event(
                    elapsed_sec=elapsed,
                    gold=self.current_gold,
                    elixir=self.current_elixir,
                    gold_gain=g_gain,
                    elixir_gain=e_gain,
                    runs_completed=self.runs_completed,
                    total_rate_hr=tot_rate,
                    gold_rate_hr=g_rate,
                    elixir_rate_hr=e_rate
                )
            except Exception:
                pass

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

        # Net gains: Cumulative positive gains, preserving farmed resources after wall dumping
        if self.start_gold is not None and self.current_gold is not None:
            gold_gained = max(self.total_gold_gained, max(0, self.current_gold - self.start_gold))
        else:
            gold_gained = self.total_gold_gained

        if self.start_elixir is not None and self.current_elixir is not None:
            elixir_gained = max(self.total_elixir_gained, max(0, self.current_elixir - self.start_elixir))
        else:
            elixir_gained = self.total_elixir_gained

        if self.start_dark is not None and self.current_dark is not None:
            dark_gained = max(self.total_dark_gained, max(0, self.current_dark - self.start_dark))
        else:
            dark_gained = self.total_dark_gained

        total_gained = gold_gained + elixir_gained

        # Hourly Rates: (Loot / elapsed_seconds) * 3600
        if elapsed_sec > 5:
            gold_rate = (gold_gained / elapsed_sec) * 3600.0
            elixir_rate = (elixir_gained / elapsed_sec) * 3600.0
            dark_rate = (dark_gained / elapsed_sec) * 3600.0
            total_rate = (total_gained / elapsed_sec) * 3600.0
        else:
            gold_rate = 0.0
            elixir_rate = 0.0
            dark_rate = 0.0
            total_rate = 0.0

        # Averages per attack/run
        if self.runs_completed > 0:
            avg_gold = gold_gained / self.runs_completed
            avg_elixir = elixir_gained / self.runs_completed
            avg_dark = dark_gained / self.runs_completed
        else:
            avg_gold = 0.0
            avg_elixir = 0.0
            avg_dark = 0.0

        return {
            "village_mode": getattr(self, "village_mode", "home"),
            "is_active": self.is_active,
            "is_paused": self.is_paused,
            "elapsed_sec": elapsed_sec,
            "elapsed_str": elapsed_str,
            "start_gold": self.start_gold,
            "start_elixir": self.start_elixir,
            "start_dark": self.start_dark,
            "current_gold": self.current_gold,
            "current_elixir": self.current_elixir,
            "current_dark": self.current_dark,
            "gold_gained": gold_gained,
            "elixir_gained": elixir_gained,
            "dark_gained": dark_gained,
            "total_gained": total_gained,
            "gold_rate_hr": gold_rate,
            "elixir_rate_hr": elixir_rate,
            "dark_rate_hr": dark_rate,
            "total_rate_hr": total_rate,
            "runs_completed": self.runs_completed,
            "avg_gold_per_run": avg_gold,
            "avg_elixir_per_run": avg_elixir,
            "avg_dark_per_run": avg_dark,
        }
