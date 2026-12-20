"""
storage_reader.py — Home Village Top-Right Storage Bar OCR Scanner
==================================================================
Reads the 3 resource storage bars in the top-right corner of Clash of Clans:
- 🪙 Gold Storage
- 🧪 Elixir Storage
- 💧 Dark Elixir Storage

Uses zero external OCR binaries — fast OpenCV template & topological digit recognizer.
"""

import time
import cv2
import numpy as np
from typing import Dict, Any, Optional, Tuple, List
from resource_tracker import capture_screen_rect
from .loot_scanner import recognize_digit_patch


class HomeVillageStorageReader:
    """Extracts Gold, Elixir, and Dark Elixir from top-right HUD storage bars."""

    def __init__(self):
        # Top-right ROI relative to BlueStacks window
        self.rel_x = 0.70
        self.rel_y = 0.0
        self.rel_w = 0.30
        self.rel_h = 0.32

    def capture_storage_roi(self, win_rect: dict) -> Optional[np.ndarray]:
        """Captures the top-right storage area from BlueStacks window."""
        if not win_rect:
            return None
        wx, wy = win_rect["x"], win_rect["y"]
        ww, wh = win_rect["w"], win_rect["h"]

        roi_x = int(wx + ww * self.rel_x)
        roi_y = int(wy + wh * self.rel_y)
        roi_w = int(ww * self.rel_w)
        roi_h = int(wh * self.rel_h)

        return capture_screen_rect(roi_x, roi_y, roi_w, roi_h)

    def scan_image(self, img_bgr: np.ndarray, is_roi: bool = False) -> Dict[str, Any]:
        """
        Parses Gold, Elixir, and Dark Elixir from a top-right crop or full frame.
        """
        if img_bgr is None or img_bgr.size == 0:
            return {
                "success": False, "gold": None, "elixir": None, "dark_elixir": None,
                "gold_str": "", "elixir_str": "", "de_str": "",
                "raw_gold": "", "raw_elixir": "", "raw_dark": "",
                "crop": None, "total": 0,
                "error": "Empty image"
            }

        # If full frame passed, slice top-right ROI (aspect ratio >= 1.25 indicates full game window)
        H, W = img_bgr.shape[:2]
        if not is_roi and W >= 640 and H >= 400 and (W / float(H)) >= 1.25:
            crop = img_bgr[0:int(H * 0.35), int(W * 0.70):W]
        else:
            crop = img_bgr

        # White Supercell digits in storage bars
        if len(crop.shape) == 3:
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
            # White Supercell font: Saturation < 45 (nearly colorless white), Value > 200 (bright)
            # Filters out colored highlights from resource icons (e.g. gold icon rim with Sat ~ 145)
            white_mask = (hsv[:, :, 1] < 45) & (hsv[:, :, 2] > 200)
            thresh = white_mask.astype(np.uint8) * 255
        else:
            gray = crop
            hsv = None
            thresh = (gray > 200).astype(np.uint8) * 255

        crop_w = crop.shape[1]
        num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(thresh)
        boxes = []
        for i in range(1, num_labels):
            bx, by, bw, bh, area = stats[i]
            # Digits in top right: bh 8-26, bw 3-22, area >= 12, and must be to the left of the resource icons (0.93)
            # Exclude large icon blobs (bw > 22 or bh > 25 or area > 350)
            if 8 <= bh <= 26 and 3 <= bw <= 22 and area >= 12 and area <= 350 and (bx + bw) < crop_w * 0.93:
                # Per-component saturation check: reject colored highlights/artifacts
                if hsv is not None:
                    comp_mask = (labels[by:by+bh, bx:bx+bw] == i)
                    if np.any(comp_mask):
                        sat_mean = np.mean(hsv[by:by+bh, bx:bx+bw, 1][comp_mask])
                        if sat_mean > 40:
                            continue
                boxes.append((bx, by, bw, bh))

        if len(boxes) < 3:
            return {
                "success": False, "gold": None, "elixir": None, "dark_elixir": None,
                "gold_str": "", "elixir_str": "", "de_str": "",
                "raw_gold": "", "raw_elixir": "", "raw_dark": "",
                "crop": crop, "total": 0,
                "error": "Insufficient digits found in storage area"
            }

        def _match_storage_digit(patch: np.ndarray) -> str:
            bh, bw = patch.shape
            padded = np.pad(patch, 1, mode="constant", constant_values=0)
            contours, hierarchy = cv2.findContours(padded, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
            holes = 0
            if hierarchy is not None:
                for h_info in hierarchy[0]:
                    if h_info[3] != -1:
                        holes += 1

            if holes >= 2:
                allowed = {"8"}
            elif holes == 1:
                allowed = {"0", "4", "6", "9"}
            else:
                allowed = {"1", "2", "3", "5", "7"}

            from resource_tracker import DIGIT_TEMPLATES, _structural_tiebreak
            best_score = -1.0
            best_d = "?"
            second_score = -1.0
            second_d = "?"
            for d in allowed:
                tmpl = DIGIT_TEMPLATES[d]
                th, tw = tmpl.shape
                scaled_tw = max(1, int(round(tw * (bh / float(th)))))
                scaled_tmpl = cv2.resize(tmpl, (scaled_tw, bh), interpolation=cv2.INTER_NEAREST)
                canvas_w = max(bw, scaled_tw) + 4
                canvas_h = bh + 4
                p_char = np.zeros((canvas_h, canvas_w), dtype=np.uint8)
                p_tmpl = np.zeros((canvas_h, canvas_w), dtype=np.uint8)
                p_char[2:2+bh, (canvas_w-bw)//2:(canvas_w-bw)//2+bw] = patch
                p_tmpl[2:2+bh, (canvas_w-scaled_tw)//2:(canvas_w-scaled_tw)//2+scaled_tw] = scaled_tmpl
                intersection = np.sum((p_char > 128) & (p_tmpl > 128))
                union = np.sum((p_char > 128) | (p_tmpl > 128))
                iou = intersection / float(union) if union > 0 else 0.0
                res_ncc = cv2.matchTemplate(p_char.astype(np.float32), p_tmpl.astype(np.float32), cv2.TM_CCOEFF_NORMED)
                ncc = float(np.max(res_ncc)) if res_ncc.size > 0 else 0.0
                score = 0.5 * iou + 0.5 * max(0.0, ncc)
                if score > best_score:
                    second_score, second_d = best_score, best_d
                    best_score, best_d = score, d
                elif score > second_score:
                    second_score, second_d = score, d

            if best_score < 0.38:
                return ""

            if (best_score - second_score) < 0.12:
                best_d = _structural_tiebreak(patch, best_d, second_d, best_score, second_score)

            if holes == 1 and best_d == "9":
                third = max(1, bh // 3)
                half_w = max(1, bw // 2)
                bot_rows = max(2, int(bh * 0.22))
                bot_base = float(np.mean(patch[-bot_rows:, :] > 128))
                bot_left = float(np.mean(patch[-third:, :half_w] > 128))
                if bot_base > 0.60 and bot_left > 0.55:
                    best_d = "0"

            return best_d

        # Group components into horizontal rows (Gold = Row 0, Elixir = Row 1, DE = Row 2)
        boxes.sort(key=lambda b: b[1])
        rows: List[List[Tuple[int, int, int, int]]] = []
        for b in boxes:
            bx, by, bw, bh = b
            cy = by + bh / 2.0
            placed = False
            for r in rows:
                rcy = np.mean([x[1] + x[3] / 2.0 for x in r])
                if abs(cy - rcy) <= 8.0:
                    r.append(b)
                    placed = True
                    break
            if not placed:
                rows.append([b])

        rows.sort(key=lambda r: np.mean([b[1] for b in r]))

        parsed_rows = []
        for r in rows:
            r.sort(key=lambda b: b[0])
            # Right-aligned continuous cluster filter:
            # Isolate genuine digits and eliminate stray HUD icons/plus buttons on the left
            clean_r = []
            for b in reversed(r):
                if not clean_r:
                    clean_r.append(b)
                else:
                    prev = clean_r[-1]
                    if (prev[0] - (b[0] + b[2])) <= 25:
                        clean_r.append(b)
                    else:
                        break
            clean_r.reverse()

            digits = []
            for bx, by, bw, bh in clean_r:
                patch = thresh[by:by+bh, bx:bx+bw]
                d = _match_storage_digit(patch)
                if d and d != "?":
                    digits.append(d)
            if digits:
                num_str = "".join(digits)
                # Filter out single digits that might be gems or builder count
                try:
                    num_val = int(num_str)
                    if len(digits) >= 2 or num_val > 9:
                        parsed_rows.append((num_val, num_str))
                except ValueError:
                    pass

        gold = None
        elixir = None
        dark_elixir = None
        gems = None
        gold_str = ""
        elixir_str = ""
        de_str = ""
        gems_str = ""

        if len(parsed_rows) >= 4:
            gold, gold_str = parsed_rows[0]
            elixir, elixir_str = parsed_rows[1]
            dark_elixir, de_str = parsed_rows[2]
            gems, gems_str = parsed_rows[3]
        elif len(parsed_rows) >= 3:
            gold, gold_str = parsed_rows[0]
            elixir, elixir_str = parsed_rows[1]
            dark_elixir, de_str = parsed_rows[2]
        elif len(parsed_rows) == 2:
            gold, gold_str = parsed_rows[0]
            elixir, elixir_str = parsed_rows[1]
        elif len(parsed_rows) == 1:
            gold, gold_str = parsed_rows[0]

        success = (gold is not None) or (elixir is not None)
        total = (gold or 0) + (elixir or 0) + (dark_elixir or 0)

        return {
            "success": success,
            "gold": gold,
            "elixir": elixir,
            "dark_elixir": dark_elixir,
            "gems": gems,
            "gold_str": gold_str,
            "elixir_str": elixir_str,
            "de_str": de_str,
            "gems_str": gems_str,
            "raw_gold": gold_str,
            "raw_elixir": elixir_str,
            "raw_dark": de_str,
            "crop": crop,
            "total": total,
            "error": "" if success else "Could not resolve storage bars"
        }

    def scan_window(self, win_rect: dict, samples: int = 2) -> Dict[str, Any]:
        """Scans the active BlueStacks window with multi-frame consistency."""
        best_res = None
        last_crop = None
        for _ in range(samples):
            crop = self.capture_storage_roi(win_rect)
            if crop is not None and crop.size > 0:
                last_crop = crop
                res = self.scan_image(crop, is_roi=True)
                if res.get("success"):
                    res["crop"] = crop
                    return res
                best_res = res
            time.sleep(0.04)

        if best_res is not None:
            if last_crop is not None and ("crop" not in best_res or best_res["crop"] is None):
                best_res["crop"] = last_crop
            return best_res

        return {
            "success": False, "gold": None, "elixir": None, "dark_elixir": None,
            "gold_str": "", "elixir_str": "", "de_str": "",
            "raw_gold": "", "raw_elixir": "", "raw_dark": "",
            "crop": last_crop, "total": 0,
            "error": "Failed to capture storage ROI"
        }
