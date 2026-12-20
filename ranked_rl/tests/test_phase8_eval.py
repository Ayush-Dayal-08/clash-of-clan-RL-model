"""Phase 8 gates: the FC-replay comparison harness (G4) and the vision benchmark
CLI behave deterministically and BLOCK cleanly on missing inputs."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from ranked_rl.eval import bench_fc_replay  # noqa: E402


def _write(path: Path, payload) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_fc_replay_g4_report_passes_on_verified_clean_live(tmp_path):
    sim = _write(tmp_path / "sim.json", {
        "mean_destruction": 87.5, "p10_destruction": 80.0, "stars": 2,
        "per_run": [{"stars": 2}, {"stars": 3}, {"stars": 2}, {"stars": 2}]})
    live = _write(tmp_path / "live.json", {"decisions": [
        {"kind": "opening_executed", "t": 8.1, "detail": {
            "executed": 12, "skipped": 0, "verified_drops": 12}},
        {"kind": "combat_complete", "t": 180.0, "detail": {}}]})
    report = bench_fc_replay.compare(bench_fc_replay.load_sim_trace(sim),
                                     bench_fc_replay.load_live_log(live))
    assert report["gate"] == "G4"
    assert report["checks"]["illegal_clicks"] == 0
    assert report["checks"]["troop_consumption_verified"] is True
    assert report["checks"]["zero_skips"] is True
    assert report["g4_pass"] is True
    assert report["sim"]["destruction"] == 87.5


def test_fc_replay_flags_aborted_live_and_unverified_drops(tmp_path):
    live = _write(tmp_path / "live.json", {"decisions": [
        {"kind": "opening_executed", "t": 8.1, "detail": {
            "executed": 10, "skipped": 2, "verified_drops": 6}},
        {"kind": "combat_aborted", "t": 40.0, "detail": {"reason": "focus lost"}}]})
    report = bench_fc_replay.compare({"destruction": 80.0, "stars": 2},
                                      bench_fc_replay.load_live_log(live))
    assert report["checks"]["illegal_clicks"] is None      # aborted: cannot certify
    assert report["checks"]["troop_consumption_verified"] is False
    assert report["checks"]["zero_skips"] is False
    assert report["g4_pass"] is False


def test_fc_replay_marks_mock_traces_as_non_evidence(tmp_path):
    from ranked_rl.sim.engine_client import MOCK_STATS_DISCLAIMER
    report = bench_fc_replay.compare(
        {"destruction": 92.0, "stars": 3, "disclaimer": MOCK_STATS_DISCLAIMER},
        {"decisions": [{"kind": "opening_executed", "detail": {
            "executed": 5, "skipped": 0, "verified_drops": 5}}]})
    assert report["mock_only"] is True
    assert report["g4_pass"] is False     # mock numbers can never certify G4


def test_fc_replay_cli_blocks_on_missing_input(tmp_path):
    proc = subprocess.run([sys.executable,
                           str(REPO_ROOT / "ranked_rl" / "eval" / "bench_fc_replay.py"),
                           "--sim-trace", str(tmp_path / "missing.json"),
                           "--live-log", str(tmp_path / "missing2.json")],
                          capture_output=True, text=True, timeout=60, cwd=str(REPO_ROOT))
    assert proc.returncode == 3 and "BLOCKED" in proc.stderr


def test_bench_vision_synthetic_cli(tmp_path):
    layout = {"objects": [
        {"code": "TH", "x": 20, "y": 20}, {"code": "CN", "x": 10, "y": 10},
        {"code": "W", "x": 5, "y": 5}, {"code": "W", "x": 6, "y": 5}]}
    layout_path = _write(tmp_path / "layout.json", layout)
    proc = subprocess.run([sys.executable,
                           str(REPO_ROOT / "ranked_rl" / "eval" / "bench_vision.py"),
                           "--layout", str(layout_path), "--backend", "synthetic"],
                          capture_output=True, text=True, timeout=120, cwd=str(REPO_ROOT))
    assert proc.returncode == 0
    result = json.loads(proc.stdout)
    assert result["mode"] == "synthetic"
    assert result["building_f1"] == 1.0 and result["wall_f1"] == 1.0
    assert result["g1_pass"] is True


def test_results_md_exists_and_records_the_gates():
    results = REPO_ROOT / "ranked_rl" / "RESULTS.md"
    assert results.is_file(), "ranked_rl/RESULTS.md is a Phase 8 deliverable"
    text = results.read_text(encoding="utf-8")
    for required in ("python -m pytest ranked_rl/tests", "G0", "BLOCKED",
                     "mock-verified", "G4"):
        assert required in text
