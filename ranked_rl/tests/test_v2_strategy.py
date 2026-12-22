"""Unit tests for v2 coordinated-entry strategy, native wire payloads, and sleep-proof trainer."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from ranked_rl import constants  # noqa: E402
from ranked_rl.brain import train_overnight, v2_strategy  # noqa: E402
from ranked_rl.sim import engine_client, modifiers  # noqa: E402
from ranked_rl.sim.gym_env import _default_army, _default_layout  # noqa: E402


def test_v2_compile_plan_emits_all_order_kinds_and_stays_in_bounds():
    army = _default_army()
    army["spells"] = [
        {"id": v2_strategy.SPELL_RAGE, "level": 5, "count": 2},
        {"id": v2_strategy.SPELL_FREEZE, "level": 6, "count": 2},
        {"id": v2_strategy.SPELL_POISON, "level": 3, "count": 1},
        {"id": v2_strategy.SPELL_EQ, "level": 5, "count": 4},
        {"id": v2_strategy.SPELL_INVIS, "level": 4, "count": 2},
        {"id": v2_strategy.SPELL_OVERGROWTH, "level": 3, "count": 1},
    ]
    army["heroes"] = [
        {"id": 28_000_000, "level": 42},
        {"id": 28_000_001, "level": 65},
        {"id": 28_000_002, "level": 52},
        {"id": 28_000_004, "level": 35},
    ]
    army["siege"] = {"id": 4_000_087, "level": 5}
    orders = v2_strategy.compile_plan(v2_strategy.default_genome(), _default_layout(), army)
    kinds = {o["kind"] for o in orders}
    assert {"troop", "hero", "hero_ability", "spell", "siege"}.issubset(kinds)
    assert sum(1 for o in orders if o["kind"] == "spell") == 12
    assert sum(1 for o in orders if o["kind"] == "hero_ability") == 4
    times = [o["t_seconds"] for o in orders]
    assert times == sorted(times)
    for o in orders:
        if o["kind"] == "spell":
            assert 0.0 <= o["x"] <= constants.VISION_GRID - 1
            assert 0.0 <= o["y"] <= constants.VISION_GRID - 1
        elif o["kind"] in ("troop", "hero", "siege"):
            assert -2.5 <= o["x"] <= 46.5
            assert -2.5 <= o["y"] <= 46.5


def test_v2_mutation_crossover_and_checkpoint_roundtrip(tmp_path):
    rng = np.random.default_rng(123)
    g1 = v2_strategy.default_genome()
    g2 = v2_strategy.random_genome(rng)
    child = v2_strategy.mutate(v2_strategy.crossover(g1, g2, rng), rng)
    assert child.shape == (v2_strategy.GENE_COUNT,)
    assert np.all((child >= 0.0) & (child <= 1.0))

    ckpt = tmp_path / "v2_best.json"
    v2_strategy.save_checkpoint(ckpt, {
        "generation": 5, "seed": 9, "population": [g1, child],
        "best": {"genome": child, "fitness": 62.5, "mean": 62.5, "p10": 51.0,
                 "rate_2star": 0.75, "rate_3star": 0.25},
    })
    loaded = v2_strategy.load_checkpoint(ckpt)
    assert loaded is not None
    assert loaded["generation"] == 5
    assert np.allclose(loaded["best"]["genome"], child)
    assert loaded["best"]["rate_2star"] == 0.75


def test_convert_document_wire_shapes_for_activations_equipment_and_pets():
    if not modifiers.available():
        return
    army = {
        "units": [{"id": 4_000_110, "level": 3, "count": 1}],
        "spells": [{"id": v2_strategy.SPELL_RAGE, "level": 5, "count": 1}],
        "heroes": [{
            "id": 28_000_000, "level": 42,
            "equipment": [{"id": 90_000_010, "level": 17}, {"id": 90_000_014, "level": 15}],
            "pet": {"id": 73_000_004, "level": 10},
        }],
        "siege": {"id": 4_000_087, "level": 5},
    }
    doc = {
        "layout": _default_layout(), "army": army, "town_hall_level": 17,
        "plan": [
            {"kind": "hero", "id": 28_000_000, "x": 18.0, "y": -1.5, "t_seconds": 1.0},
            {"kind": "siege", "id": 4_000_087, "x": 18.0, "y": -1.5, "t_seconds": 1.5},
            {"kind": "spell", "id": v2_strategy.SPELL_RAGE, "x": 22.0, "y": 22.0, "t_seconds": 4.0},
            {"kind": "hero_ability", "id": 28_000_000, "t_seconds": 8.0},
            {"kind": "siege_release", "id": 4_000_087, "t_seconds": 12.0},
        ],
    }
    scen = engine_client.RobustScenario(castle=[], traps=[], wake_delay={},
                                        drop_jitter_tiles=0, timing_jitter_seconds=0, rng_seed=1)
    native = engine_client._convert_document(doc, scen, None, modifiers)
    atk = native["attacker"]
    assert atk["home_village_hero_line_up"] == [28_000_000]
    assert atk["character_item_claimed"] == [90_000_010, 90_000_014]
    assert atk["character_item_upgrades"] == [{"id": 90_000_010, "cnt": 16}, {"id": 90_000_014, "cnt": 14}]
    assert atk["character_item_equipped_characters"] == [
        {"f": 90_000_010, "s": 28_000_000}, {"f": 90_000_014, "s": 28_000_000}]
    assert atk["character_item_equipped_slots"] == [{"id": 90_000_010, "cnt": 0}, {"id": 90_000_014, "cnt": 1}]
    assert atk["pets"] == [{"f": 28_000_000, "s": 73_000_004}]
    assert atk["pet_upgrades"] == [{"id": 73_000_004, "cnt": 9}]

    cmds = {c["ct"]: c["c"] for c in native["cmd"]}
    assert set(cmds[constants.HERO_ABILITY].keys()) == {"base", "d"}
    assert set(cmds[constants.SIEGE_RELEASE].keys()) == {"t", "d"}
    assert "x" not in cmds[constants.HERO_ABILITY]
    assert "base" not in cmds[constants.SIEGE_RELEASE]


def test_v2_overnight_mock_smoke_and_resume(tmp_path):
    ckpt_dir = tmp_path / "ckpts"
    metrics = tmp_path / "v2_metrics.jsonl"
    args = argparse.Namespace(
        engine="v2", backend="mock", hours=10.0, workers=1, population=4, bases_per_gen=1,
        seed=11, max_generations=2, villages_dir=None, army=None,
        checkpoint_dir=ckpt_dir, metrics_log=metrics,
    )
    assert train_overnight.run_training(args) == 0
    assert (ckpt_dir / "overnight_v2.json").is_file()
    assert (ckpt_dir / "v2_best.json").is_file()
    assert (ckpt_dir / "overnight_v2_state.json").is_file()
    assert len(metrics.read_text(encoding="utf-8").strip().splitlines()) == 2
    args.max_generations = 1
    assert train_overnight.run_training(args) == 0
    assert len(metrics.read_text(encoding="utf-8").strip().splitlines()) == 3


def test_locked_thrower_army_legality_and_both_walk_modes():
    assert v2_strategy.GENE_COUNT == 38
    army = train_overnight.load_training_army(include_loadout=True)
    assert [u["count"] for u in army["units"]] == [6, 15, 3, 1]
    assert sum(s["count"] for s in army["spells"]) == 11
    assert {h["id"] for h in army["heroes"]} == {28_000_007, 28_000_001, 28_000_002, 28_000_004}
    dd = next(h for h in army["heroes"] if h["id"] == 28_000_007)
    rc = next(h for h in army["heroes"] if h["id"] == 28_000_004)
    assert dd["pet"]["id"] == 73_000_010 and rc["pet"]["id"] == 73_000_004

    walk_idx = v2_strategy.GENE_NAMES.index("walk_mode")
    for walk_val in (0.0, 1.0):
        g = v2_strategy.default_genome()
        g[walk_idx] = walk_val
        orders = v2_strategy.compile_plan(g, _default_layout(), army)
        assert sum(1 for o in orders if o["kind"] == "spell" and o["id"] == v2_strategy.SPELL_TOTEM) == 11
        assert sum(1 for o in orders if o["kind"] == "hero") == 4
        assert sum(1 for o in orders if o["kind"] == "hero_ability") == 4
        assert sum(1 for o in orders if o["kind"] == "troop" and o["id"] == v2_strategy.HEALER_ID) == 6
        assert orders[0]["id"] == v2_strategy.BALLOON_ID


def test_start_stage_2_and_mismatched_gene_count_resets_state(tmp_path):
    import json
    ckpt_dir = tmp_path / "ckpts"
    ckpt_dir.mkdir()
    (ckpt_dir / "overnight_v2_state.json").write_text(
        json.dumps({"engine": "v2", "gene_count": 33, "elapsed_seconds": 999.0,
                    "generation": 50, "battles_total": 5000, "best_by_stage": {"warmup": 100.0}}),
        encoding="utf-8",
    )
    metrics = tmp_path / "v2_metrics.jsonl"
    args = argparse.Namespace(
        engine="v2", backend="mock", hours=10.0, start_stage=2, workers=1, population=4,
        bases_per_gen=1, seed=11, max_generations=1, villages_dir=None, army=None,
        checkpoint_dir=ckpt_dir, metrics_log=metrics,
    )
    assert train_overnight.run_training(args) == 0
    row = json.loads(metrics.read_text(encoding="utf-8").strip())
    assert row["gen"] == 1 and row["stage"] == "challenge"
    saved = json.loads((ckpt_dir / "overnight_v2_state.json").read_text(encoding="utf-8"))
    assert saved["gene_count"] == 38
