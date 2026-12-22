"""Phase 2: 4-corner grass-diamond calibration — pixel <-> tile homography.

Ported from `Matiky/coc-attack-planner` `live/calibrate.py` (click order:
``TOP, RIGHT, BOTTOM, LEFT`` corners of the playable grass diamond, screenshot
fully zoomed out) and cross-verified against the isometric basis used by the
NathanNT viewer::

    iso(x, y) = ((x - y) * halfTile.x, (x + y) * halfTile.y)

The diamond corners define the exact projective map for the screenshot plane:

    TOP    -> tile (0, 0)      RIGHT  -> tile (44, 0)
    BOTTOM -> tile (44, 44)    LEFT   -> tile (0, 44)

so an OpenCV 3x3 perspective transform maps any pixel to its 44x44 grid tile
(the 44x44 playfield embeds into the 50x50 native battle map with a 3-tile
border; see ``constants.GRID_OFFSET``).

Headless core (this file) never touches cv2's GUI API; the interactive picker
lives behind ``--interactive`` and imports lazily so Linux CI stays clean.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict, Tuple

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402

CORNER_ORDER = ("TOP", "RIGHT", "BOTTOM", "LEFT")
GridPoint = Tuple[float, float]
PixelPoint = Tuple[float, float]

# Diamond corners in 44x44 grid space.
GRID_CORNERS: Dict[str, GridPoint] = {"TOP": (0.0, 0.0), "RIGHT": (44.0, 0.0),
                                      "BOTTOM": (44.0, 44.0), "LEFT": (0.0, 44.0)}


class CalibrationError(ValueError):
    """Invalid corner configuration."""


def compute_homography(corners: Dict[str, PixelPoint]) -> dict:
    """Build the 3x3 perspective homography from the 4 diamond corners.

    Returns ``{"H_pixel_to_tile", "H_tile_to_pixel", "corners", "iso_consistency"}``.
    ``H_pixel_to_tile`` maps screenshot pixels -> grid tiles; its inverse maps
    grid tiles -> pixels.  The calibration is exact for the four corners by
    construction and is verified against the affine ``iso()`` basis.
    """
    if set(corners) != set(CORNER_ORDER):
        raise CalibrationError(f"corners must contain {CORNER_ORDER}")
    src = np.array([corners[name] for name in CORNER_ORDER], dtype=np.float32)
    dst = np.array([GRID_CORNERS[name] for name in CORNER_ORDER], dtype=np.float32)
    h_pixel_to_tile = cv2.getPerspectiveTransform(src, dst).astype(np.float64)
    h_tile_to_pixel = cv2.getPerspectiveTransform(dst, src).astype(np.float64)
    return {
        "H_pixel_to_tile": h_pixel_to_tile,
        "H_tile_to_pixel": h_tile_to_pixel,
        "corners": {name: tuple(map(float, corners[name])) for name in CORNER_ORDER},
        "iso_consistency": iso_consistency(corners),
    }


def iso_affine(corners: Dict[str, PixelPoint], x: float, y: float) -> PixelPoint:
    """The viewer.js affine isometric basis, evaluated for tile (x, y).

    ``TOP + x/44 * (RIGHT - TOP) + y/44 * (LEFT - TOP)`` — mathematically the
    iso() projection with halfTile derived from the corner span.
    """
    top = np.array(corners["TOP"], dtype=np.float64)
    right = np.array(corners["RIGHT"], dtype=np.float64)
    left = np.array(corners["LEFT"], dtype=np.float64)
    # iso(x, y) = TOP + x/44 * (RIGHT - TOP) + y/44 * (LEFT - TOP)
    basis = np.column_stack([right - top, left - top]) / constants.VISION_GRID
    point = top + basis @ np.array([x, y])
    return float(point[0]), float(point[1])


def iso_consistency(corners: Dict[str, PixelPoint], samples: int = 64) -> float:
    """Max pixel deviation between the exact homography and the affine iso() basis.

    A perfectly regular screenshot diamond gives ~0; real screenshots give a few
    pixels (perspective distortion), which the homography corrects.
    """
    h_pixel_to_tile = compute_homography_raw(corners)
    calibration = {"H_pixel_to_tile": h_pixel_to_tile,
                   "H_tile_to_pixel": np.linalg.inv(h_pixel_to_tile)}
    rng = np.random.default_rng(0)
    worst = 0.0
    for _ in range(samples):
        x, y = rng.uniform(0, constants.VISION_GRID, 2)
        via_homography = tile_to_pixel((x, y), calibration)
        via_iso = iso_affine(corners, x, y)
        worst = max(worst, float(np.hypot(via_homography[0] - via_iso[0],
                                          via_homography[1] - via_iso[1])))
    return worst


def compute_homography_raw(corners: Dict[str, PixelPoint]) -> np.ndarray:
    """The bare 3x3 pixel->tile matrix (no recursion; used by iso_consistency)."""
    src = np.array([corners[name] for name in CORNER_ORDER], dtype=np.float32)
    dst = np.array([GRID_CORNERS[name] for name in CORNER_ORDER], dtype=np.float32)
    return cv2.getPerspectiveTransform(src, dst).astype(np.float64)


def pixel_to_tile(point: PixelPoint, calibration: dict) -> GridPoint:
    """Screenshot pixel -> 44x44 grid tile (floats)."""
    matrix = calibration["H_pixel_to_tile"]
    vec = np.array([[ [point[0], point[1]] ]], dtype=np.float64)
    out = cv2.perspectiveTransform(vec, matrix)[0][0]
    return float(out[0]), float(out[1])


def tile_to_pixel(tile: GridPoint, calibration) -> PixelPoint:
    """44x44 grid tile -> screenshot pixel (floats)."""
    vec = np.array([[ [tile[0], tile[1]] ]], dtype=np.float64)
    out = cv2.perspectiveTransform(vec, calibration["H_tile_to_pixel"])[0][0]
    return float(out[0]), float(out[1])


def round_trip_error(calibration: dict, samples: int = 256, seed: int = 0) -> float:
    """Max tile error over tile -> pixel -> tile round trips (must be ~0)."""
    rng = np.random.default_rng(seed)
    worst = 0.0
    for _ in range(samples):
        x, y = rng.uniform(0, constants.VISION_GRID - 1e-9, 2)
        pixel = tile_to_pixel((x, y), calibration)
        back = pixel_to_tile(pixel, calibration)
        worst = max(worst, abs(back[0] - x) + abs(back[1] - y))
    return worst


# -------------------------------------------------------------------------------------
# Persistence (ranked_rl/configs/diamond_calibration.json)
# -------------------------------------------------------------------------------------
def save_calibration(calibration: dict, out_path: Path | None = None,
                      screenshot: str | None = None) -> Path:
    out_path = Path(out_path) if out_path else paths.DIAMOND_CALIBRATION
    payload = {
        "schema": "ranked_rl/diamond_calibration/1",
        "grid": constants.VISION_GRID,
        "native_map": constants.BATTLE_MAP,
        "grid_offset": constants.GRID_OFFSET,
        "screenshot": screenshot,
        "corners": calibration["corners"],
        "H_pixel_to_tile": np.asarray(calibration["H_pixel_to_tile"]).tolist(),
        "H_tile_to_pixel": np.asarray(calibration["H_tile_to_pixel"]).tolist(),
        "iso_consistency_pixels": calibration["iso_consistency"],
        "round_trip_error_tiles": round_trip_error(calibration),
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return out_path


def load_calibration(path: Path | None = None) -> dict:
    path = Path(path) if path else paths.DIAMOND_CALIBRATION
    if not path.is_file():
        raise FileNotFoundError(
            f"no diamond calibration at {path}; run "
            "`python ranked_rl/vision/calibrate_diamond.py --interactive <screenshot>`")
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {
        "H_pixel_to_tile": np.array(payload["H_pixel_to_tile"], dtype=np.float64),
        "H_tile_to_pixel": np.array(payload["H_tile_to_pixel"], dtype=np.float64),
        "corners": {name: tuple(value) for name, value in payload["corners"].items()},
        "iso_consistency": payload.get("iso_consistency_pixels", float("nan")),
        "meta": payload,
    }


def auto_calibrate_diamond(image: np.ndarray, slope: float = 0.75) -> dict | None:
    """Detect the CoC red deploy-limit diamond on any zoomed/panned scout frame.

    Uses thin-crimson filtering + +-0.75 isometric projection peaks + IRLS line
    refinement, then insets the 46x46 red border by 1 tile to the 44x44 grass
    diamond. Returns None cleanly when no valid scout border is visible.
    """
    if image is None or image.ndim != 3:
        return None
    h, w = image.shape[:2]
    b = image[:, :, 0].astype(np.int16)
    g = image[:, :, 1].astype(np.int16)
    r = image[:, :, 2].astype(np.int16)
    raw = (r - g > 65) & (r - b > 75) & (r > 125) & (g < 80) & (b < 70)
    # Strip solid red UI buttons/roofs; keep only thin border strokes.
    opened = cv2.morphologyEx(raw.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    red = raw & (opened == 0)
    red[int(h * 0.81):, :] = False
    red[int(h * 0.66):int(h * 0.81), :int(w * 0.29)] = False
    ys, xs = np.where(red)
    if len(xs) < 400:
        return None

    def fit_pair(vals: np.ndarray, sign: int):
        vmin, vmax = int(np.floor(vals.min())), int(np.ceil(vals.max()))
        hist, edges = np.histogram(vals, bins=max(1, (vmax - vmin) // 2), range=(vmin, vmax))
        sh = np.convolve(hist, np.array([1.0, 2.0, 1.0]), mode="same")
        thr = max(300.0, float(sh.max()) * 0.25)
        idxs = np.where(sh >= thr)[0]
        if len(idxs) < 2:
            return None
        clusters, cur = [], [int(idxs[0])]
        for idx in idxs[1:]:
            if int(idx) <= cur[-1] + 25:
                cur.append(int(idx))
            else:
                clusters.append(cur)
                cur = [int(idx)]
        clusters.append(cur)
        if len(clusters) < 2:
            return None

        def refine(cl: list[int]) -> tuple[float, float]:
            peak_i = cl[int(np.argmax(sh[cl]))]
            c0 = 0.5 * (edges[peak_i] + edges[peak_i + 1])
            sel = np.abs(vals - c0) < 6.0
            px, py = xs[sel].astype(np.float64), ys[sel].astype(np.float64)
            if len(px) < 40:
                return (-sign * slope, float(c0))
            m, c = np.polyfit(px, py, 1)
            if abs(abs(m) - slope) > 0.08 or (m * (-sign * slope) <= 0):
                return (-sign * slope, float(c0))
            inl = np.abs(m * px + c - py) < 2.0
            if int(inl.sum()) >= 40:
                m, c = np.polyfit(px[inl], py[inl], 1)
            return (float(m), float(c))

        return refine(clusters[0]), refine(clusters[-1])

    p_sum = fit_pair(ys + slope * xs, +1)
    p_diff = fit_pair(ys - slope * xs, -1)
    if p_sum is None or p_diff is None:
        return None
    nw, se = p_sum
    ne, sw = p_diff

    def intersect(l1: tuple[float, float], l2: tuple[float, float]) -> PixelPoint:
        x = (l2[1] - l1[1]) / (l1[0] - l2[0])
        return (float(x), float(l1[0] * x + l1[1]))

    red_corners = {
        "TOP": intersect(nw, ne), "RIGHT": intersect(ne, se),
        "BOTTOM": intersect(se, sw), "LEFT": intersect(sw, nw),
    }
    span_x = red_corners["RIGHT"][0] - red_corners["LEFT"][0]
    span_y = red_corners["BOTTOM"][1] - red_corners["TOP"][1]
    aspect = span_y / max(1e-6, span_x)
    if not (0.50 * w <= span_x <= 1.30 * w) or not (0.71 <= aspect <= 0.79):
        return None

    red_arr = np.array([red_corners[k] for k in CORNER_ORDER], dtype=np.float32)
    h_red = cv2.getPerspectiveTransform(
        np.array([(0, 0), (46, 0), (46, 46), (0, 46)], dtype=np.float32), red_arr)
    g44 = cv2.perspectiveTransform(
        np.array([[[1, 1], [45, 1], [45, 45], [1, 45]]], dtype=np.float64), h_red)[0]
    corners = {k: (round(float(g44[i, 0]), 2), round(float(g44[i, 1]), 2))
               for i, k in enumerate(CORNER_ORDER)}
    cal = compute_homography(corners)
    cal["meta"] = {
        "screen": [int(w), int(h)],
        "source": "auto_red_line",
        "span_x": round(float(span_x), 1),
        "aspect": round(float(aspect), 4),
        "red_corners": {k: [round(v[0], 1), round(v[1], 1)] for k, v in red_corners.items()},
    }
    return cal


# -------------------------------------------------------------------------------------
# Interactive picker (Windows / desktop only; lazy GUI import)
# -------------------------------------------------------------------------------------
def interactive_pick(screenshot: Path) -> Dict[str, PixelPoint]:
    """cv2 GUI corner picker: click TOP, RIGHT, BOTTOM, LEFT; 'r' resets."""
    image = cv2.imread(str(screenshot))
    if image is None:
        raise FileNotFoundError(f"cannot read screenshot: {screenshot}")
    scale = min(1.0, 1400.0 / image.shape[1])
    view = cv2.resize(image, None, fx=scale, fy=scale) if scale < 1.0 else image
    points: list[PixelPoint] = []

    def redraw() -> None:
        canvas = view.copy()
        for index, (x, y) in enumerate(points):
            px, py = int(x * scale), int(y * scale)
            cv2.circle(canvas, (px, py), 6, (0, 255, 255), -1)
            cv2.putText(canvas, CORNER_ORDER[index], (px + 8, py), 0, 0.7,
                        (0, 255, 255), 2)
        if len(points) == 4:
            poly = [(int(x * scale), int(y * scale)) for x, y in points]
            for a, b in zip(poly, poly[1:] + poly[:1]):
                cv2.line(canvas, a, b, (0, 255, 0), 2)
        message = (f"Click {CORNER_ORDER[len(points)]} corner" if len(points) < 4
                   else "Enter = save, r = reset")
        cv2.putText(canvas, message, (20, 40), 0, 1.0, (255, 255, 255), 2)
        cv2.imshow("calibrate", canvas)

    def on_mouse(event: int, x: int, y: int, *_args) -> None:
        if event == cv2.EVENT_LBUTTONDOWN and len(points) < 4:
            points.append((x / scale, y / scale))
            redraw()

    cv2.namedWindow("calibrate")
    cv2.setMouseCallback("calibrate", on_mouse)
    redraw()
    try:
        while True:
            key = cv2.waitKey(30) & 0xFF
            if key == ord("r"):
                points.clear()
                redraw()
            elif key in (13, 10) and len(points) == 4:
                break
            elif key == 27:
                raise KeyboardInterrupt("cancelled")
    finally:
        cv2.destroyAllWindows()
    return {name: points[index] for index, name in enumerate(CORNER_ORDER)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interactive", type=Path, help="screenshot for the cv2 corner picker")
    parser.add_argument("--corners", nargs=4, metavar=("TOP", "RIGHT", "BOTTOM", "LEFT"),
                        help="x,y pixel pairs as 'x,y x,y x,y x,y' (non-interactive)")
    parser.add_argument("--check", action="store_true", help="validate a saved calibration file")
    args = parser.parse_args(argv)

    if args.check:
        calibration = load_calibration()
        print(json.dumps({
            "round_trip_error_tiles": round_trip_error(calibration),
            "iso_consistency_pixels": calibration["iso_consistency"],
            "corners": calibration["corners"],
        }, indent=2))
        return 0
    if args.interactive:
        corners = interactive_pick(args.interactive)
    elif args.corners:
        pairs = [tuple(map(float, item.split(","))) for item in args.corners]
        corners = dict(zip(CORNER_ORDER, pairs))
    else:
        parser.print_help()
        return 2

    calibration = compute_homography(corners)
    out = save_calibration(calibration, screenshot=str(args.interactive) if args.interactive else None)
    print(json.dumps({"status": "OK", "saved": str(out),
                      "round_trip_error_tiles": round_trip_error(calibration),
                      "iso_consistency_pixels": calibration["iso_consistency"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
