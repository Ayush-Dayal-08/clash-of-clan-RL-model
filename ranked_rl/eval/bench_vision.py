#!/usr/bin/env python3
"""Phase 2 / gate G1 benchmark: score `parse_base.py` output against ground truth.

Ground truth sources (both real repo data):
  * ``config/village_raw_data.json`` — the player's own village inventory/levels
    (positions come from a companion layout JSON or the auto placeholder);
  * a ranked_rl vision layout JSON (``objects: [{code, x, y}]``) — e.g. a
    previously verified parse, or a synthetic fixture for CI.

Scores per screenshot (the blueprint G1 metrics):
  * **Building F1** (walls excluded) — matched by code within a tile tolerance;
  * **Wall F1**;
  * mean tile error of matched buildings;
  * total latency (must be < 3 s per the G1 gate on real hardware).

CI mode (``--backend synthetic``) renders the ground truth through the synthetic
backend with noise and verifies the full snap -> constraint -> score loop; the
**live mode** (``--backend divito``) needs `rilevatore.pt`/`muri.pt` and is
reported as BLOCKED until the weights exist.

Usage (repo root)::

    python ranked_rl/eval/bench_vision.py --layout fixture.json --backend synthetic
    python ranked_rl/eval/bench_vision.py --screenshots shots/ \\
        --ground-truth config/village_raw_data.json --backend divito
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.vision import calibrate_diamond, parse_base  # noqa: E402


def _match_f1(predicted: list[dict], truth: list[dict], tolerance: float = 1.0) -> dict:
    """Greedy one-to-one F1 by code within ``tolerance`` tiles (Manhattan)."""
    used = [False] * len(truth)
    matched, errors = 0, []
    for pred in predicted:
        best, best_distance = None, tolerance + 1e-9
        for index, item in enumerate(truth):
            if used[index] or item["code"] != pred["code"]:
                continue
            distance = abs(item["x"] - pred["x"]) + abs(item["y"] - pred["y"])
            if distance < best_distance:
                best, best_distance = index, distance
        if best is not None:
            used[best] = True
            matched += 1
            errors.append(best_distance)
    precision = matched / len(predicted) if predicted else 0.0
    recall = matched / len(truth) if truth else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"matched": matched, "precision": round(precision, 4),
            "recall": round(recall, 4), "f1": round(f1, 4),
            "mean_tile_error": round(float(np.mean(errors)), 4) if errors else None}


def score_layout(parsed: dict, truth: dict) -> dict:
    """Compare a parse_base layout JSON against ground truth objects."""
    def rows(layout: dict, walls: bool) -> list[dict]:
        objects = layout.get("objects", [])
        return [obj for obj in objects if (obj["code"] == "W") == walls]

    buildings = _match_f1(rows(parsed, walls=False), rows(truth, walls=False))
    walls = _match_f1(rows(parsed, walls=True), rows(truth, walls=True))
    return {
        "building_f1": buildings["f1"], "building_precision": buildings["precision"],
        "building_recall": buildings["recall"], "building_mean_tile_error": buildings["mean_tile_error"],
        "wall_f1": walls["f1"], "wall_precision": walls["precision"], "wall_recall": walls["recall"],
        "latency_seconds": parsed.get("latency_seconds"),
        "g1_targets": {"building_f1_min": 0.90, "wall_f1_min": 0.85,
                       "latency_max_seconds": 3.0},
        "g1_pass": (buildings["f1"] >= 0.90 and walls["f1"] >= 0.85
                    and (parsed.get("latency_seconds") or 0) < 3.0),
    }


def bench_synthetic(truth_path: Path, noise_tiles: float, seed: int) -> dict:
    """CI benchmark: render ground truth with noise, parse, score."""
    truth = json.loads(Path(truth_path).read_text(encoding="utf-8"))
    by_code: dict[str, list] = {}
    for obj in truth.get("objects", []):
        by_code.setdefault(obj["code"], []).append((obj["x"], obj["y"]))

    # synthetic exact diamond calibration: TOP (0,0) RIGHT (880, 0)
    # BOTTOM (880, 880) LEFT (0, 880) -> 20 px per tile on the iso axes.
    corners = {"TOP": (440.0, 40.0), "RIGHT": (860.0, 460.0),
               "BOTTOM": (440.0, 880.0), "LEFT": (20.0, 460.0)}
    calibration = calibrate_diamond.compute_homography(corners)
    image = np.zeros((960, 960, 3), dtype=np.uint8)
    backend = parse_base.SyntheticBackend(by_code, calibration,
                                          position_noise_tiles=noise_tiles, seed=seed)
    parsed = parse_base.parse_base(image, calibration, backend)
    result = score_layout(parsed, truth)
    result.update({"mode": "synthetic", "noise_tiles": noise_tiles,
                   "objects_parsed": len(parsed["objects"]),
                   "objects_truth": len(truth["objects"])})
    return result


def bench_live(screenshots: list[Path], truth: dict) -> dict:
    """Live benchmark over real BlueStacks screenshots (needs the real weights)."""
    if not paths.DIAMOND_CALIBRATION.is_file():
        return {"status": "BLOCKED",
                "reason": f"no diamond calibration at {paths.DIAMOND_CALIBRATION}; "
                          "run calibrate_diamond.py --interactive <screenshot>"}
    backend = parse_base.DiVitoBackend()
    import cv2
    calibration = calibrate_diamond.load_calibration()
    per_shot = []
    for shot in screenshots:
        image = cv2.imread(str(shot))
        if image is None:
            per_shot.append({"screenshot": shot.name, "error": "unreadable"})
            continue
        parsed = parse_base.parse_base(image, calibration, backend)
        per_shot.append({"screenshot": shot.name, **score_layout(parsed, truth)})
    return {"mode": "divito", "results": per_shot}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layout", type=Path, help="vision layout JSON as ground truth (synthetic mode)")
    parser.add_argument("--screenshots", type=Path, nargs="*", help="real BlueStacks screenshots (live mode)")
    parser.add_argument("--ground-truth", type=Path, help="village raw JSON with positions (live mode)")
    parser.add_argument("--backend", choices=("synthetic", "divito"), default="synthetic")
    parser.add_argument("--noise", type=float, default=0.0, help="synthetic position noise (tiles)")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)

    if args.backend == "synthetic":
        if not args.layout:
            parser.error("--layout is required for --backend synthetic")
        result = bench_synthetic(args.layout, args.noise, args.seed)
    else:
        if not args.screenshots or not args.ground_truth:
            parser.error("--screenshots and --ground-truth are required for --backend divito")
        truth = json.loads(args.ground_truth.read_text(encoding="utf-8"))
        result = bench_live(args.screenshots, truth)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
