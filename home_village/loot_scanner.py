"""
loot_scanner.py — Raid Available Loot OCR Scanner (Left Side)
=============================================================
High-speed, zero-dependency OpenCV template & topological digit recognizer
for Clash of Clans multiplayer attack matchmaking screen.

Reads:
- 🪙 Available Gold (e.g., 292,281)
- 🧪 Available Elixir (e.g., 313,982)
- 💧 Available Dark Elixir (e.g., 4,798)
"""

import time
import cv2
import numpy as np
from typing import Dict, Any, Optional, Tuple, List

# Re-use proven Supercell digit templates and structural tiebreakers
from resource_tracker import DIGIT_TEMPLATES, _structural_tiebreak, capture_screen_rect


def _resolve_0_9_6_topological(patch: np.ndarray) -> str:
    """
    Mathematically invariant topological hole centroid check.
    In Supercell font:
    - Digit '9' has internal hole in the upper third (hole_cy ~ 0.29 - 0.35).
    - Digit '0' has internal hole in the center (hole_cy ~ 0.48 - 0.53).
    - Digit '6' has internal hole in the lower third (hole_cy ~ 0.62 - 0.68).
    """
    pad = np.pad(patch, 1, mode="constant", constant_values=0)
    h_pad, w_pad = pad.shape
    inv = (pad == 0).astype(np.uint8)
    ff = inv.copy()
    mask_ff = np.zeros((h_pad + 2, w_pad + 2), np.uint8)
    cv2.floodFill(ff, mask_ff, (0, 0), 0)
    hole_y, _ = np.where(ff > 0)
    if len(hole_y):
        hole_cy = float(np.mean(hole_y)) / float(h_pad)
        if hole_cy < 0.42:
            return "9"
        elif hole_cy > 0.58:
            return "6"
        return "0"
    return "0"


def recognize_digit_patch(patch: np.ndarray) -> Tuple[str, float]:
    """Recognizes a single digit blob using composite template matching + structural tiebreak."""
    h, w = patch.shape
    if h < 6 or w < 3:
        return "", 0.0

    target_h = 17
    target_w = max(4, int(round(w * (target_h / float(h)))))
    resized = cv2.resize(patch, (target_w, target_h), interpolation=cv2.INTER_NEAREST)

    scores = {}
    for d, tmpl in DIGIT_TEMPLATES.items():
        t_resized = cv2.resize(tmpl, (target_w, target_h), interpolation=cv2.INTER_NEAREST)
        intersection = np.sum((resized > 128) & (t_resized > 128))
        union = np.sum((resized > 128) | (t_resized > 128))
        scores[d] = float(intersection / float(union)) if union > 0 else 0.0

    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    best_d, best_score = sorted_scores[0]
    second_d, second_score = sorted_scores[1]

    # Special check: '2' vs '7'
    # A true '2' MUST have a continuous horizontal baseline extending across the bottom right.
    # A '7' has a diagonal stem ending in the bottom left, with an empty bottom-right.
    if best_d in ("2", "7") or second_d in ("2", "7"):
        right_bot = patch[-3:, int(w * 0.55):max(int(w * 0.55) + 1, w - 1)]
        ratio_right_bot = np.mean(right_bot > 128) if right_bot.size > 0 else 0.0
        if ratio_right_bot < 0.25:
            best_d = "7"
        elif ratio_right_bot > 0.60 and best_d == "7":
            best_d = "2"

    # Special check: Digit '1'
    # Digit '1' in Supercell font is always narrow and tall (aspect ratio h/w >= 1.45).
    # Stray square or flat blobs (like pebbles or dots) cannot be '1'.
    if best_d == "1" and (float(h) / max(1.0, float(w))) < 1.45:
        best_d = second_d if second_score > 0.45 else ""

    # Resolve confusable pairs
    pair = tuple(sorted([best_d, second_d]))
    if (best_score - second_score) < 0.10:
        if pair in (("0", "9"), ("0", "6")):
            best_d = _resolve_0_9_6_topological(resized)
        elif pair != ("2", "7"):
            best_d = _structural_tiebreak(resized, best_d, second_d, best_score, second_score)

    return best_d, best_score


def _prune_thousands_syntax(boxes: List[Tuple[int, int, int, int]], digits: List[str]) -> List[str]:
    """
    Validates and prunes digit strings according to Clash of Clans thousands-group syntax.
    In Clash of Clans, spaces separate thousands:
    - 4 digits: [1, 3] (e.g. 5 160)
    - 5 digits: [2, 3] (e.g. 50 160)
    - 6 digits: [3, 3] (e.g. 467 688, 447 539)
    - 7 digits: [1, 3, 3] (e.g. 1 582 353)

    If trailing noise (e.g., ground pebble) formed an impossible group pattern like [3, 3, 1] or [3, 4],
    this prunes the stray trailing noise.
    """
    if len(digits) <= 3 or len(boxes) != len(digits):
        return digits

    gaps = []
    for i in range(len(boxes) - 1):
        g = boxes[i + 1][0] - (boxes[i][0] + boxes[i][2])
        gaps.append(g)

    small_gaps = [g for g in gaps if g < 5]
    med_digit_gap = np.median(small_gaps) if small_gaps else 1.0
    space_threshold = max(5.0, med_digit_gap * 2.2)

    groups: List[List[str]] = []
    curr = [digits[0]]
    for i in range(len(gaps)):
        if gaps[i] >= space_threshold:
            groups.append(curr)
            curr = [digits[i + 1]]
        else:
            curr.append(digits[i + 1])
    groups.append(curr)

    group_lens = [len(g) for g in groups]

    # If trailing group has 4 digits after a 3-digit group (e.g. [3, 4] from a merged speck)
    # The last digit is trailing debris
    if len(groups) >= 2 and group_lens[-1] == 4 and group_lens[-2] == 3:
        groups[-1] = groups[-1][:3]
    elif group_lens == [3, 3, 1]:
        groups = groups[:2]
    elif group_lens == [1, 3, 3, 1]:
        groups = groups[:3]
    elif group_lens == [1, 3, 1]:
        groups = groups[:2]

    return [ch for g in groups for ch in g]


class RaidLootScanner:
    """Scans and extracts available raid loot from the left side during scouting."""

    def __init__(self):
        # Relative coordinates of the left Available Loot area in BlueStacks window
        self.rel_x = 0.02
        self.rel_y = 0.06
        self.rel_w = 0.24
        self.rel_h = 0.32

    def capture_raid_roi(self, win_rect: dict) -> Optional[np.ndarray]:
        """Captures the left-hand available loot area from BlueStacks window."""
        if not win_rect:
            return None
        wx, wy = win_rect["x"], win_rect["y"]
        ww, wh = win_rect["w"], win_rect["h"]

        roi_x = int(wx + ww * self.rel_x)
        roi_y = int(wy + wh * self.rel_y)
        roi_w = int(ww * self.rel_w)
        roi_h = int(wh * self.rel_h)

        return capture_screen_rect(roi_x, roi_y, roi_w, roi_h)

    def scan_image(self, img_bgr: np.ndarray) -> Dict[str, Any]:
        """
        Parses available Gold, Elixir, and Dark Elixir from an image/crop.
        Supports both full-window screenshots and dedicated loot crops.
        """
        if img_bgr is None or img_bgr.size == 0:
            return {
                "success": False, "gold": None, "elixir": None, "dark_elixir": None,
                "total_loot": 0, "gold_str": "", "elixir_str": "", "de_str": "",
                "error": "Empty image"
            }

        H, W = img_bgr.shape[:2]
        # If full screen passed, extract exact loot ROI with safe margins
        if W > 500 and H > 350:
            crop = img_bgr[int(H * 0.06):int(H * 0.38), int(W * 0.02):int(W * 0.26)]
        else:
            crop = img_bgr[:, :min(W, 300)]

        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)

        # White Supercell font: high brightness (V > 180) and low-to-mid saturation (S < 80)
        white_mask = (hsv[:, :, 2] > 180) & (hsv[:, :, 1] < 80)
        thresh = white_mask.astype(np.uint8) * 255

        num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(thresh)
        boxes = []
        crop_h = crop.shape[0]
        for i in range(1, num_labels):
            bx, by, bw, bh, area = stats[i]
            if 9 <= bh <= 25 and area >= 15:
                # If tall crop including header, skip player/clan names
                if crop_h > 200 and by < crop_h * 0.30:
                    continue
                boxes.append((bx, by, bw, bh))

        if len(boxes) < 3:
            return {
                "success": False, "gold": None, "elixir": None, "dark_elixir": None,
                "total_loot": 0, "gold_str": "", "elixir_str": "", "de_str": "",
                "error": "Insufficient digits detected on screen"
            }

        # Cluster boxes into vertical rows
        boxes.sort(key=lambda b: b[1])
        row_groups: List[List[Tuple[int, int, int, int]]] = []

        for box in boxes:
            placed = False
            bx, by, bw, bh = box
            box_cy = by + bh / 2.0
            for group in row_groups:
                group_cy = np.mean([b[1] + b[3] / 2.0 for b in group])
                if abs(box_cy - group_cy) <= 8.0:
                    group.append(box)
                    placed = True
                    break
            if not placed:
                row_groups.append([box])

        # Sort row groups vertically (top to bottom)
        row_groups.sort(key=lambda g: np.mean([b[1] for b in g]))

        parsed_rows = []
        for group in row_groups:
            if len(group) < 3:
                continue
            group.sort(key=lambda b: b[0])

            med_h = np.median([b[3] for b in group])
            med_y = np.median([b[1] for b in group])

            # 1. Filter out outlier boxes in height and vertical alignment (rejects ground pebbles, bushes, etc.)
            valid_b = []
            for b in group:
                bx, by, bw, bh = b
                is_h_ok = (0.75 * med_h <= bh <= 1.35 * med_h)
                is_y_ok = abs(by - med_y) <= max(3.5, 0.25 * med_h)
                if is_h_ok and is_y_ok:
                    valid_b.append(b)

            if len(valid_b) < 3:
                continue

            # 2. Filter trailing noise (gap > 16px between consecutive digits)
            filtered_b = []
            for b in valid_b:
                if not filtered_b or (b[0] - (filtered_b[-1][0] + filtered_b[-1][2])) <= 16:
                    filtered_b.append(b)
                else:
                    break

            # 3. Recognize digits with structural validation
            row_digits = []
            final_boxes = []
            for bx, by, bw, bh in filtered_b:
                patch = thresh[by:by+bh, bx:bx+bw]
                digit_char, conf = recognize_digit_patch(patch)
                if digit_char and conf >= 0.45:
                    row_digits.append(digit_char)
                    final_boxes.append((bx, by, bw, bh))

            # 4. Prune impossible group structure (e.g. thousands spacing anomalies like 3+3+1 or trailing 4-digit groups)
            if len(row_digits) >= 4 and len(final_boxes) == len(row_digits):
                row_digits = _prune_thousands_syntax(final_boxes, row_digits)

            if len(row_digits) >= 3:
                num_str = "".join(row_digits)
                try:
                    num_val = int(num_str)
                    parsed_rows.append((num_val, num_str, np.mean([b[1] for b in filtered_b]), len(row_digits)))
                except ValueError:
                    pass

        # Select the best triplet of rows with roughly equal vertical spacing (Gold, Elixir, Dark Elixir)
        if len(parsed_rows) >= 3:
            best_triplet = None
            min_diff = 999.0
            for i in range(len(parsed_rows) - 2):
                r1, r2, r3 = parsed_rows[i], parsed_rows[i+1], parsed_rows[i+2]
                dy1 = r2[2] - r1[2]
                dy2 = r3[2] - r2[2]
                diff = abs(dy1 - dy2)
                if diff < min_diff and 18.0 <= dy1 <= 65.0 and 18.0 <= dy2 <= 65.0:
                    min_diff = diff
                    best_triplet = (r1, r2, r3)
            if best_triplet:
                resource_rows = [best_triplet[0], best_triplet[1], best_triplet[2]]
            else:
                resource_rows = parsed_rows[-3:]
        else:
            resource_rows = parsed_rows

        gold = None
        elixir = None
        dark_elixir = None
        gold_str = ""
        elixir_str = ""
        de_str = ""

        if len(resource_rows) >= 3:
            gold, gold_str, _, _ = resource_rows[0]
            elixir, elixir_str, _, _ = resource_rows[1]
            dark_elixir, de_str, _, _ = resource_rows[2]
        elif len(resource_rows) == 2:
            gold, gold_str, _, _ = resource_rows[0]
            elixir, elixir_str, _, _ = resource_rows[1]
        elif len(resource_rows) == 1:
            gold, gold_str, _, _ = resource_rows[0]

        total = (gold or 0) + (elixir or 0) + (dark_elixir or 0)
        success = (gold is not None) or (elixir is not None)

        return {
            "success": success,
            "gold": gold,
            "elixir": elixir,
            "dark_elixir": dark_elixir,
            "total_loot": total,
            "gold_str": gold_str,
            "elixir_str": elixir_str,
            "de_str": de_str,
            "error": "" if success else "Could not resolve resource rows"
        }

    def scan_window(self, win_rect: dict, samples: int = 2) -> Dict[str, Any]:
        """Scans the active BlueStacks window with multi-frame consistency."""
        best_res = None
        for _ in range(samples):
            crop = self.capture_raid_roi(win_rect)
            if crop is not None:
                res = self.scan_image(crop)
                if res.get("success"):
                    return res
                best_res = res
            time.sleep(0.04)

        return best_res or {
            "success": False, "gold": None, "elixir": None, "dark_elixir": None,
            "total_loot": 0, "gold_str": "", "elixir_str": "", "de_str": "",
            "error": "Failed to capture window"
        }
