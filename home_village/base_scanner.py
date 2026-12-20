"""
base_scanner.py — Home Village Base Layout & Outer Collector Scanner (Dual 75/25 System)
========================================================================================
Analyzes the enemy base battlefield layout using a hybrid dual scoring system:
1. 75% New Border Band System (Proposed by user):
   - Measures Warm Gold (yellow) and Elixir (magenta) color density in the outer perimeter
     band (ring r in [0.45, 0.88] around the village).
   - Scans spatial clusters within the outer border to count outer mines & collectors.
   - Completely immune to central Town Hall / core defense color interference.
2. 25% Fixed Structural System:
   - Full-village building candidate extraction with realistic size filtering (60 to 1,500 px),
     preventing massive core Town Hall / Eagle Artillery blobs from drowning out collectors.
   - Core wall enclosure density and radial distance evaluation.
3. Nearest-Neighbor Electro Dragon Chain Lightning Density:
   - Evaluates compactness based on nearest-neighbor building distances (< 40px dense, > 80px sparse).
"""

import cv2
import numpy as np
from typing import Dict, Any, Tuple, List, Optional
from resource_tracker import capture_screen_rect


class BaseLayoutScanner:
    """Computer vision engine that scans base layout before committing an attack."""

    def __init__(self):
        # Center battlefield ROI relative to BlueStacks window
        self.field_x = 0.08
        self.field_y = 0.10
        self.field_w = 0.84
        self.field_h = 0.72

    def capture_battlefield(self, win_rect: dict) -> Optional[np.ndarray]:
        """Captures the central base layout from BlueStacks window."""
        if not win_rect:
            return None
        wx, wy = win_rect["x"], win_rect["y"]
        ww, wh = win_rect["w"], win_rect["h"]

        roi_x = int(wx + ww * self.field_x)
        roi_y = int(wy + wh * self.field_y)
        roi_w = int(ww * self.field_w)
        roi_h = int(wh * self.field_h)

        return capture_screen_rect(roi_x, roi_y, roi_w, roi_h)

    def scan_base(self, img_bgr: np.ndarray) -> Dict[str, Any]:
        """
        Analyzes the battlefield image using the Dual 75/25 System.
        """
        if img_bgr is None or img_bgr.size == 0:
            return {
                "success": False,
                "layout_score": 0.0,
                "outer_collector_count": 0,
                "total_collector_count": 0,
                "outer_ratio": 0.0,
                "border_density": 0,
                "wall_enclosure_density": 0.0,
                "chain_value": 0.0,
                "is_outer_collector_heavy": False,
                "summary": "Empty image"
            }

        H, W, _ = img_bgr.shape
        cx, cy = W / 2.0, H / 2.0
        y_idx, x_idx = np.indices((H, W))
        r = np.hypot((x_idx - cx) / (W / 2.0), (y_idx - cy) / (H / 2.0))

        # 1. Playable Village Diamond Mask (excludes BlueStacks top HUD and bottom troop tray)
        playable = (y_idx >= H * 0.12) & (y_idx <= H * 0.86) & (x_idx >= W * 0.08) & (x_idx <= W * 0.92) & (r <= 0.92)

        # Color Masks:
        hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
        # Elixir: vibrant purple / magenta
        elixir_mask = ((hsv[:, :, 0] >= 135) & (hsv[:, :, 0] <= 165) & (hsv[:, :, 1] >= 80) & (hsv[:, :, 2] >= 80) & (playable > 0))
        # Gold: warm bright yellow / gold
        gold_mask = ((hsv[:, :, 0] >= 16) & (hsv[:, :, 0] <= 38) & (hsv[:, :, 1] >= 105) & (hsv[:, :, 2] >= 140) & (playable > 0))
        loot_mask = elixir_mask | gold_mask

        # ══════════════════════════════════════════════════════════════
        # ── SYSTEM 1: NEW SYSTEM (75% Weight) ──
        # Outer Border Perimeter Band (Ring from r=0.45 to r=0.88)
        # ══════════════════════════════════════════════════════════════
        outer_band = playable & (r >= 0.45) & (r <= 0.88)
        core_band = playable & (r < 0.45)

        outer_px = np.sum(loot_mask & outer_band)
        core_px = np.sum(loot_mask & core_band)
        total_px = outer_px + core_px
        density_ratio = float(outer_px / total_px) if total_px > 0 else 0.0

        # Detect distinct outer collector clusters inside the border band
        k_border = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13))
        outer_clean = cv2.morphologyEx((loot_mask & outer_band).astype(np.uint8) * 255, cv2.MORPH_CLOSE, k_border)
        num_o, _, stats_o, centroids_o = cv2.connectedComponentsWithStats(outer_clean)

        outer_cand = []
        for i in range(1, num_o):
            area = stats_o[i, cv2.CC_STAT_AREA]
            if area >= 70:
                outer_cand.append((centroids_o[i][0], centroids_o[i][1], area))

        outer_cand.sort(key=lambda c: c[2], reverse=True)
        outer_kept = []
        for c in outer_cand:
            if not any(np.hypot(c[0] - k[0], c[1] - k[1]) < 38.0 for k in outer_kept):
                outer_kept.append(c)
                if len(outer_kept) >= 14:
                    break

        new_outer_count = len(outer_kept)
        new_ratio = max(new_outer_count / 14.0, density_ratio)

        # ══════════════════════════════════════════════════════════════
        # ── SYSTEM 2: FIXED OLD SYSTEM (25% Weight) ──
        # Whole-base building candidate extraction (Bounded area [60, 1500])
        # ══════════════════════════════════════════════════════════════
        k_bldg = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13))
        elixir_bldg = cv2.morphologyEx(elixir_mask.astype(np.uint8) * 255, cv2.MORPH_CLOSE, k_bldg)
        gold_bldg = cv2.morphologyEx(gold_mask.astype(np.uint8) * 255, cv2.MORPH_CLOSE, k_bldg)

        num_e, _, stats_e, centroids_e = cv2.connectedComponentsWithStats(elixir_bldg)
        num_g, _, stats_g, centroids_g = cv2.connectedComponentsWithStats(gold_bldg)

        # Filter by realistic collector area [60, 1500] (drops 20,000px Town Hall core blob)
        e_cand = [(centroids_e[i][0], centroids_e[i][1], stats_e[i, cv2.CC_STAT_AREA], "elixir")
                  for i in range(1, num_e) if 60 <= stats_e[i, cv2.CC_STAT_AREA] <= 1500]
        g_cand = [(centroids_g[i][0], centroids_g[i][1], stats_g[i, cv2.CC_STAT_AREA], "gold")
                  for i in range(1, num_g) if 60 <= stats_g[i, cv2.CC_STAT_AREA] <= 1500]

        def spatial_nms(candidates: List[Tuple[float, float, int, str]], min_dist: float = 38.0, max_count: int = 7):
            candidates.sort(key=lambda c: abs(c[2] - 300))
            kept = []
            for c in candidates:
                if not any(np.hypot(c[0] - k[0], c[1] - k[1]) < min_dist for k in kept):
                    kept.append(c)
                    if len(kept) >= max_count:
                        break
            return kept

        e_kept = spatial_nms(e_cand, min_dist=38.0, max_count=7)
        g_kept = spatial_nms(g_cand, min_dist=38.0, max_count=7)
        all_kept = e_kept + g_kept

        old_outer_count = sum(1 for c in all_kept if np.hypot((c[0] - cx) / (W / 2.0), (c[1] - cy) / (H / 2.0)) >= 0.50)
        old_ratio = (old_outer_count / float(len(all_kept))) if all_kept else 0.0

        # ══════════════════════════════════════════════════════════════
        # ── DUAL HYBRID COMBINATION (75% New + 25% Old) ──
        # ══════════════════════════════════════════════════════════════
        final_ratio = float(np.clip(0.75 * new_ratio + 0.25 * old_ratio, 0.0, 1.0))
        final_outer_count = int(round(final_ratio * 14))

        # Core Wall Edge Density Analysis
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 60, 160)
        core_mask_edge = (r < 0.45) & playable
        core_edge_pct = float(np.mean(edges[core_mask_edge] > 0)) * 100.0 if np.any(core_mask_edge) else 0.0
        wall_density_score = min(1.0, max(0.0, (core_edge_pct - 6.0) / 10.0))

        # Nearest-Neighbor Electro Dragon Chain Lightning Density
        if len(all_kept) >= 3:
            pts_arr = np.array([[c[0], c[1]] for c in all_kept])
            dists = []
            for i, pt in enumerate(pts_arr):
                d = np.sort(np.hypot(pts_arr[:, 0] - pt[0], pts_arr[:, 1] - pt[1]))
                if len(d) >= 3:
                    dists.append((d[1] + d[2]) / 2.0)
                elif len(d) >= 2:
                    dists.append(d[1])
            avg_nn_dist = float(np.mean(dists)) if dists else 50.0
            chain_val = float(np.clip(1.0 - (avg_nn_dist - 40.0) / 70.0, 0.15, 0.95))
        else:
            chain_val = 0.50

        # Base Layout Accessibility Score (50% Outer Ratio + 50% Edrag Clustering)
        collector_score = final_ratio * 50.0
        edrag_score = chain_val * 50.0
        layout_score = round(collector_score + edrag_score, 1)
        layout_score = max(0.0, min(100.0, layout_score))

        is_outer_heavy = (final_ratio >= 0.50) or (final_outer_count >= 5)

        summary = (
            f"Layout Score: {layout_score}/100 | Outer Collectors: {final_outer_count}/14 "
            f"({final_ratio*100:.0f}%) | Border Density: {int(density_ratio*100)}% | Chain Value: {chain_val*100:.0f}%"
        )

        return {
            "success": True,
            "layout_score": layout_score,
            "outer_collector_count": final_outer_count,
            "total_collector_count": 14,
            "outer_ratio": round(final_ratio, 2),
            "border_density": int(density_ratio * 100),
            "wall_enclosure_density": round(wall_density_score, 2),
            "chain_value": round(chain_val, 2),
            "is_outer_collector_heavy": is_outer_heavy,
            "summary": summary
        }
