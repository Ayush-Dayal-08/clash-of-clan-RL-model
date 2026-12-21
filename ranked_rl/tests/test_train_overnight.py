"""Unit tests for the 10-12 hour overnight curriculum trainer."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from ranked_rl.brain import train_overnight  # noqa: E402


def test_stage_progression_covers_four_tiers():
    assert train_overnight.stage_for_progress(0.0, 10.0).name == "warmup"
    assert train_overnight.stage_for_progress(2.5, 10.0).name == "challenge"
    assert train_overnight.stage_for_progress(6.0, 10.0).name == "hard_max"
    assert train_overnight.stage_for_progress(9.2, 10.0).name == "ranked_extreme"
    assert train_overnight.stage_for_progress(12.0, 10.0).name == "ranked_extreme"


def test_d4_symmetry_keeps_footprints_inside_board():
    for orient in range(8):
        x, y = train_overnight.transform_point_footprint(10, 15, 3, 2, orient, board=50)
        assert 0 <= x <= 48 and 0 <= y <= 48
    # Flip twice restores original position
    x1, y1 = train_overnight.transform_point_footprint(7, 11, 3, 3, 4, board=50)
    x2, y2 = train_overnight.transform_point_footprint(x1, y1, 3, 3, 4, board=50)
    assert (x2, y2) == (7, 11)
    # Four 90-degree rotations restore original position
    rx, ry = 7, 11
    for _ in range(4):
        rx, ry = train_overnight.transform_point_footprint(rx, ry, 3, 3, 1, board=50)
    assert (rx, ry) == (7, 11)


def test_level_index_for_th_scales_and_caps():
    meta = {1_000_021: {"w": 3, "h": 3, "th_reqs": [9, 9, 9, 10, 11, 12, 13, 17, 18]}}
    assert train_overnight.level_index_for_th(1_000_021, 13, 1.0, meta) == 6
    assert train_overnight.level_index_for_th(1_000_021, 17, 1.0, meta) == 7
    assert train_overnight.level_index_for_th(1_000_021, 17, 0.5, meta) == 4
    assert train_overnight.level_index_for_th(1_000_001, 17, 0.2, meta) == 16


def test_mock_overnight_smoke_and_resume(tmp_path):
    import argparse
    ckpt_dir = tmp_path / "ckpts"
    metrics = tmp_path / "metrics.jsonl"
    args = argparse.Namespace(
        backend="mock", hours=10.0, workers=1, population=4, bases_per_gen=1,
        seed=7, max_generations=2, villages_dir=None, army=None,
        checkpoint_dir=ckpt_dir, metrics_log=metrics,
    )
    assert train_overnight.run_training(args) == 0
    assert (ckpt_dir / "overnight_neuro.json").is_file()
    assert (ckpt_dir / "overnight_state.json").is_file()
    assert len(metrics.read_text(encoding="utf-8").strip().splitlines()) == 2
    # Resuming continues generation counter from 2 -> 3
    args.max_generations = 1
    assert train_overnight.run_training(args) == 0
    assert len(metrics.read_text(encoding="utf-8").strip().splitlines()) == 3
