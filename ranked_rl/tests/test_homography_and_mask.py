"""Phase 2 gate: diamond homography round trip, iso() consistency, deployable
halo rule, red-edge exterior flood fill, and the parse_base constraint stack."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from ranked_rl import constants  # noqa: E402
from ranked_rl.vision import (calibrate_diamond, deploy_mask, parse_base)  # noqa: E402

# A perfect iso diamond: parallelogram -> the affine iso() basis is exact.
PERFECT_CORNERS = {"TOP": (440.0, 40.0), "RIGHT": (860.0, 460.0),
                   "BOTTOM": (440.0, 880.0), "LEFT": (20.0, 460.0)}


# -------------------------------------------------------------------------------------
# Homography (Matiky port + viewer.js iso() verification)
# -------------------------------------------------------------------------------------
def test_homography_corners_map_exactly():
    calibration = calibrate_diamond.compute_homography(PERFECT_CORNERS)
    for name, expected in calibrate_diamond.GRID_CORNERS.items():
        tile = calibrate_diamond.pixel_to_tile(PERFECT_CORNERS[name], calibration)
        assert abs(tile[0] - expected[0]) < 1e-6 and abs(tile[1] - expected[1]) < 1e-6


def test_homography_round_trip_is_identity():
    calibration = calibrate_diamond.compute_homography(PERFECT_CORNERS)
    assert calibrate_diamond.round_trip_error(calibration) < 1e-6


def test_iso_consistency_on_perfect_diamond():
    """On an exact parallelogram diamond the homography equals the iso() basis."""
    calibration = calibrate_diamond.compute_homography(PERFECT_CORNERS)
    assert calibration["iso_consistency"] < 1e-6
    # iso(x, y) = ((x - y) * halfTile.x, (x + y) * halfTile.y) with halfTile derived
    # from the corner span; spot-check one interior tile against the viewer formula.
    iso_pixel = calibrate_diamond.iso_affine(PERFECT_CORNERS, 10.0, 20.0)
    hom_pixel = calibrate_diamond.tile_to_pixel((10.0, 20.0), calibration)
    assert abs(iso_pixel[0] - hom_pixel[0]) < 1e-6
    assert abs(iso_pixel[1] - hom_pixel[1]) < 1e-6


def test_perspective_diamond_corrected_by_homography():
    """A skewed (trapezoid) diamond still round-trips exactly through H."""
    skewed = {"TOP": (450.0, 50.0), "RIGHT": (880.0, 430.0),
              "BOTTOM": (430.0, 900.0), "LEFT": (30.0, 450.0)}
    calibration = calibrate_diamond.compute_homography(skewed)
    assert calibrate_diamond.round_trip_error(calibration) < 1e-6
    assert calibration["iso_consistency"] > 0.0  # affine basis can't fix perspective


def test_calibration_save_load_roundtrip(tmp_path):
    calibration = calibrate_diamond.compute_homography(PERFECT_CORNERS)
    saved = calibrate_diamond.save_calibration(calibration, out_path=tmp_path / "cal.json",
                                                screenshot="test.png")
    loaded = calibrate_diamond.load_calibration(saved)
    assert np.allclose(loaded["H_pixel_to_tile"], calibration["H_pixel_to_tile"])
    assert loaded["corners"] == calibration["corners"]
    payload = json.loads((tmp_path / "cal.json").read_text(encoding="utf-8"))
    assert payload["schema"] == "ranked_rl/diamond_calibration/1"
    assert payload["grid_offset"] == constants.GRID_OFFSET


def test_missing_corners_raise():
    with pytest.raises(calibrate_diamond.CalibrationError):
        calibrate_diamond.compute_homography({"TOP": (0, 0), "RIGHT": (1, 1)})


# -------------------------------------------------------------------------------------
# NathanNT deployable halo rule
# -------------------------------------------------------------------------------------
def _scene(objects):
    return deploy_mask.build_scene(objects)


def test_halo_blocks_one_tile_around_building():
    """A 3x3 building at (10,10) blocks centre probes on tiles 9..13 (halo included)."""
    objects = [deploy_mask.SceneObject.from_code("CN", 10, 10)]  # Cannon 3x3
    scene = _scene(objects)
    for x, y in [(9, 9), (10, 10), (12, 12), (13, 13), (9, 12)]:
        assert not deploy_mask.deployable(scene, x + 0.5, y + 0.5), (x, y)
    for x, y in [(8, 8), (14, 14), (8, 10), (15, 12)]:
        assert deploy_mask.deployable(scene, x + 0.5, y + 0.5), (x, y)


def test_walls_block_three_by_three_halo():
    wall = [deploy_mask.SceneObject.from_code("W", 5, 5)]
    scene = _scene(wall)
    assert not deploy_mask.deployable(scene, 5.5, 5.5)
    assert not deploy_mask.deployable(scene, 4.5, 4.5)
    assert deploy_mask.deployable(scene, 3.5, 5.5)  # 3 tiles wide: 4,5,6


def test_traps_never_block_deployment():
    for code in constants.TRAP_CODES + ("GG",):
        objects = [deploy_mask.SceneObject.from_code(code, 22, 22)]
        assert deploy_mask.deployable(_scene(objects), 22.5, 22.5), code


def test_grid_mask_and_zero_illegal_gate():
    """The full mask must contain zero illegal tiles (blueprint Phase 2 gate)."""
    objects = ([deploy_mask.SceneObject.from_code("TH", 18, 18),
                deploy_mask.SceneObject.from_code("CN", 10, 10),
                deploy_mask.SceneObject.from_code("AT", 30, 12)]
               + [deploy_mask.SceneObject.from_code("W", x, 26) for x in range(8, 20)])
    result = deploy_mask.safe_deploy_mask(objects, calibration=None)
    assert result.mask.shape == (constants.VISION_GRID, constants.VISION_GRID)
    assert result.mask.any()
    assert deploy_mask.zero_illegal_tiles(objects, result.mask)
    # the mask never covers a building tile centre
    assert not result.mask[18, 18] and not result.mask[10, 10]


# -------------------------------------------------------------------------------------
# Klaussss27 red-edge exterior flood fill
# -------------------------------------------------------------------------------------
def _synthetic_base_image(size=480):
    """Green grass diamond behind red boundary edges, gray wasteland outside."""
    image = np.full((size, size, 3), (100, 100, 100), dtype=np.uint8)  # RGB gray
    half = size // 2
    top, right, bottom, left = (half, 20), (size - 20, half), (half, size - 20), (20, half)
    import cv2
    for a, b in ((top, right), (right, bottom), (bottom, left), (left, top)):
        cv2.line(image, a, b, (255, 40, 40), 3)  # pure red in RGB
    poly = np.array([top, right, bottom, left])
    cv2.fillPoly(image, [poly], (60, 140, 60))  # grass green inside
    return image, {"TOP": (float(top[0]), float(top[1])),
                   "RIGHT": (float(right[0]), float(right[1])),
                   "BOTTOM": (float(bottom[0]), float(bottom[1])),
                   "LEFT": (float(left[0]), float(left[1]))}


def test_red_edge_detection_and_flood_fill():
    image, corners = _synthetic_base_image()
    edge = deploy_mask.red_edge_mask(image)
    assert edge.sum() > 0
    # boundary pixels on the drawn diamond are detected
    assert edge[240, 20 + 2] or edge[240, 20 + 3] or edge[240, 20 + 4]
    regions = deploy_mask.exterior_flood_fill(image)
    height, width = image.shape[:2]
    # corners of the image are wasteland -> exterior
    assert regions.outside[5, 5]
    assert regions.outside[height - 5, width - 5]
    # the grass interior is not reachable from the corners (red boundary seals it)
    assert not regions.outside[240, 240]
    assert regions.inside[240, 240]


def test_safe_mask_intersects_rule_and_observation():
    image, corners = _synthetic_base_image()
    calibration = calibrate_diamond.compute_homography(corners)
    objects = [deploy_mask.SceneObject.from_code("TH", 20, 20)]
    result = deploy_mask.safe_deploy_mask(objects, calibration=calibration,
                                         screenshot_rgb=image)
    assert result.observed_mask is not None
    # safe tiles are a subset of the NathanNT-legal tiles
    assert not (result.mask & ~result.nathannt_mask).any()
    assert deploy_mask.zero_illegal_tiles(objects, result.mask)


# -------------------------------------------------------------------------------------
# parse_base constraint stack (synthetic backend, no binary assets)
# -------------------------------------------------------------------------------------
def _synthetic_layout():
    return {"TH": [(20, 20)], "CN": [(10, 10), (32, 12)], "W": [(5, 5), (6, 5), (7, 5)]}


def test_parse_base_synthetic_roundtrip_perfect_f1():
    calibration = calibrate_diamond.compute_homography(PERFECT_CORNERS)
    layout_truth = {"objects": [{"code": code, "x": x, "y": y}
                                for code, tiles in _synthetic_layout().items()
                                for x, y in tiles]}
    backend = parse_base.SyntheticBackend(_synthetic_layout(), calibration)
    parsed = parse_base.parse_base(np.zeros((960, 960, 3), np.uint8),
                                   calibration, backend)
    from ranked_rl.eval import bench_vision
    score = bench_vision.score_layout(parsed, layout_truth)
    assert score["building_f1"] == 1.0
    assert score["wall_f1"] == 1.0
    assert score["building_mean_tile_error"] == 0.0


def test_parse_base_survives_half_tile_noise():
    calibration = calibrate_diamond.compute_homography(PERFECT_CORNERS)
    layout_truth = {"objects": [{"code": code, "x": x, "y": y}
                                for code, tiles in _synthetic_layout().items()
                                for x, y in tiles]}
    backend = parse_base.SyntheticBackend(_synthetic_layout(), calibration,
                                          position_noise_tiles=0.4, seed=3)
    parsed = parse_base.parse_base(np.zeros((960, 960, 3), np.uint8),
                                   calibration, backend)
    from ranked_rl.eval import bench_vision
    score = bench_vision.score_layout(parsed, layout_truth)
    assert score["building_f1"] >= 0.66 and score["wall_f1"] >= 0.66


def test_parse_base_enforces_unique_and_class_caps():
    detections = [parse_base.Detection("EA", 300.0, 300.0, 0.9),
                  parse_base.Detection("EA", 320.0, 310.0, 0.8),  # > SAME apart -> duplicate cap
                  parse_base.Detection("TH", 400.0, 400.0, 0.9),
                  parse_base.Detection("TH", 100.0, 100.0, 0.7),  # second unique TH
                  ]
    capped = parse_base.enforce_caps(detections)
    codes = [d.code for d in capped]
    assert codes.count("TH") == 1
    assert codes.count("EA") <= constants.CAPS["EA"] == 1


def test_parse_base_weak_wall_continuity_rule():
    strong = parse_base.Detection("W", 100.0, 100.0, 0.8)
    adjacent_weak = parse_base.Detection("W", 100.0, 90.0, 0.08)
    isolated_weak = parse_base.Detection("W", 300.0, 300.0, 0.08)
    kept, added = parse_base.wall_continuity([strong, adjacent_weak, isolated_weak],
                                             tile_width=10.0)
    assert adjacent_weak in kept and isolated_weak not in kept
    assert len(added) == 1


def test_parse_base_uncertainty_flagging():
    low = parse_base.Detection("CN", 300.0, 300.0, 0.2)
    high = parse_base.Detection("CN", 500.0, 500.0, 0.9)
    weak_wall = parse_base.Detection("W", 700.0, 700.0, 0.2)
    strong_wall = parse_base.Detection("W", 720.0, 700.0, 0.9)
    calibration = calibrate_diamond.compute_homography(PERFECT_CORNERS)
    snapped = parse_base.snap_to_grid([low, high, weak_wall, strong_wall],
                                      calibration, tile_width=20.0)
    # snap_to_grid preserves order: low / high / weak wall / strong wall
    assert snapped[0]["uncertain"] is True      # 0.2 < SURE_OBJECT (0.45)
    assert snapped[1]["uncertain"] is False     # 0.9
    assert snapped[2]["uncertain"] is True      # wall score < SURE_WALL (0.45)
    assert snapped[3]["uncertain"] is False


def test_divito_backend_reports_blocked_without_assets():
    backend = parse_base.DiVitoBackend(external_dir=Path("/nonexistent"),
                                      weights_dir=Path("/nonexistent"))
    detections, report = backend.detect(np.zeros((64, 64, 3), np.uint8))
    assert detections == []
    assert report.blocked_reason and "BLOCKED" not in ""  # message present
    assert "missing" in report.blocked_reason


def test_parse_base_clamps_grid_objects_to_max_walls():
    class StubGridBackend(parse_base.DetectorBackend):
        name = "stub_grid"

        def detect(self, image):
            objs = [{"code": "TH", "x": 20, "y": 20, "score": 0.99, "uncertain": False}]
            objs += [{"code": "W", "x": i % 44, "y": i // 44,
                      "score": 0.5 + (i % 40) * 0.01, "uncertain": False}
                     for i in range(340)]
            return [], parse_base.BackendReport(self.name, grid_objects=objs, tile=27.2)

    cal = calibrate_diamond.compute_homography(PERFECT_CORNERS)
    parsed = parse_base.parse_base(np.zeros((900, 1600, 3), np.uint8), cal,
                                   StubGridBackend(), max_walls=parse_base.TH_WALL_CAPS[17])
    assert len(parsed["walls"]) == 325
    assert any(o["code"] == "TH" for o in parsed["objects"])
    assert parsed["backend"]["tile"] == 27.2
