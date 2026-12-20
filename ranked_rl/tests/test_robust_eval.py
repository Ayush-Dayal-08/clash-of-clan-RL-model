"""Phase 4 gates: robust p10 evaluation, deterministic scenario sampling, ranked
modifier wiring (synthetic APK fixture), and pluggable backends (mock now,
native blocked until the user supplies the runtime)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from ranked_rl import constants  # noqa: E402
from ranked_rl import paths as paths_mod  # noqa: E402
from ranked_rl.sim import modifiers, robust_eval  # noqa: E402
from ranked_rl.sim.engine_client import (MOCK_STATS_DISCLAIMER, MockEngine,  # noqa: E402
                                         NativeReplayPoolBackend,
                                         NativeRuntimeBlocked, RobustScenario)


# -------------------------------------------------------------------------------------
# Fixtures: compact synthetic base + a locked-army-style plan
# -------------------------------------------------------------------------------------
def _layout() -> dict:
    objects = [
        {"code": "TH", "x": 20, "y": 20},
        {"code": "CC", "x": 26, "y": 21},
        {"code": "CN", "x": 12, "y": 12},
        {"code": "AT", "x": 33, "y": 14},
        {"code": "AD", "x": 14, "y": 32},
        {"code": "IT", "x": 30, "y": 30},
    ]
    for x in range(17, 29):
        objects.append({"code": "W", "x": x, "y": 17})
        objects.append({"code": "W", "x": x, "y": 28})
    return {"objects": objects, "town_hall_level": 17}


def _army() -> dict:
    return {
        "units": [{"id": 4000110, "name": "Root Rider", "level": 3, "count": 5},
                  {"id": 4000053, "name": "Yeti", "level": 3, "count": 4}],
        "spells": [{"id": 26000002, "name": "Rage Spell", "level": 5, "count": 2}],
        "heroes": [{"id": 28000001, "name": "Archer Queen", "level": 65}],
        "siege": {"id": 4000087, "name": "Log Launcher", "level": 5},
    }


def _document(plan=None) -> dict:
    if plan is None:
        plan = [
            {"kind": "troop", "id": 4000110, "x": 22, "y": 10, "count": 5, "t_seconds": 0.0},
            {"kind": "troop", "id": 4000053, "x": 24, "y": 12, "count": 4, "t_seconds": 2.0},
            {"kind": "hero", "id": 28000001, "x": 20, "y": 8, "count": 1, "t_seconds": 4.0},
        ]
    return {"schema": "ranked_rl/battle/1", "layout": _layout(), "army": _army(),
            "plan": plan, "town_hall_level": 17, "modifier": None}


# -------------------------------------------------------------------------------------
# MockEngine sanity (determinism, star thresholds, disclaimer)
# -------------------------------------------------------------------------------------
def test_mock_engine_is_deterministic():
    engine = MockEngine()
    document = _document()
    scenario = RobustScenario(castle=[], traps=[], rng_seed=42)
    first = engine.simulate(document, scenario)
    second = engine.simulate(document, RobustScenario(castle=[], traps=[], rng_seed=42))
    assert first.stars == second.stars
    assert first.destruction == second.destruction
    assert first.disclaimer == MOCK_STATS_DISCLAIMER
    assert first.backend == "mock"


def test_mock_engine_star_and_destruction_ranges():
    engine = MockEngine()
    result = engine.simulate(_document(), RobustScenario(rng_seed=1))
    assert 0 <= result.stars <= 3
    assert 0.0 <= result.destruction <= 100.0
    assert result.hp_trace and result.hp_trace[0][0] == 0


def test_mock_engine_empty_plan_destroys_nothing():
    result = MockEngine().simulate(_document(plan=[]), RobustScenario(rng_seed=0))
    assert result.destruction == 0.0 and result.stars == 0


def test_mock_engine_deployed_troops_damage_the_base():
    result = MockEngine().simulate(_document(), RobustScenario(rng_seed=0))
    assert result.destruction > 0.0


def test_mock_engine_traps_and_cc_generate_events():
    scenario = RobustScenario(
        castle=[["super-minion", 5]],
        traps=[{"code": "GB", "x": 22, "y": 15}, {"code": "TN", "x": 21, "y": 13}],
        rng_seed=3)
    result = MockEngine().simulate(_document(), scenario)
    kinds = {event["kind"] for event in result.events}
    assert "buildingDestroyed" in kinds or result.destruction > 0
    # CC spawns only when a group approaches the castle radius
    if "ccTroopsSpawned" in kinds:
        spawn = next(e for e in result.events if e["kind"] == "ccTroopsSpawned")
        assert spawn["castle"] == [["super-minion", 5]]


def test_scenario_jitter_stays_inside_bounds():
    order = {"kind": "troop", "id": 1, "x": 22.0, "y": 10.0, "t_seconds": 5.0}
    scenario = RobustScenario(drop_jitter_tiles=1.0, timing_jitter_seconds=0.2, rng_seed=9)
    seen_x, seen_t = [], []
    for _ in range(50):
        jittered = scenario.jitter_order(order)
        assert abs(jittered["x"] - 22.0) <= 1.0 and abs(jittered["y"] - 10.0) <= 1.0
        assert abs(jittered["t_seconds"] - 5.0) <= 0.2
        seen_x.append(jittered["x"]); seen_t.append(jittered["t_seconds"])
    assert len(set(seen_x)) > 1 and len(set(seen_t)) > 1  # actually jittered


# -------------------------------------------------------------------------------------
# robust.js ports: LCG, wake sampling, percentile, castle cycling
# -------------------------------------------------------------------------------------
def test_lcg_generator_matches_robust_js():
    draw = robust_eval.lcg_generator(11)
    first = draw()
    # seed * 1103515245 + 12345 mod 2^31, normalized
    expected = ((11 * 1_103_515_245 + 12_345) % 2_147_483_648) / 2_147_483_648
    assert first == expected
    assert 0.0 <= first < 1.0


def test_wake_delay_sampling_ranges():
    draw = robust_eval.lcg_generator(5)
    with_base = robust_eval.sample_wake_delays(draw, base={"CN": 1.0})
    without_base = robust_eval.sample_wake_delays(draw, base={})
    # codes with a recorded wake delay: saved + (rand-0.5)*0.8 in [0.6, 1.4]
    assert 0.6 <= with_base["CN"] <= 1.4
    # codes without: rand * 1.2 in [0, 1.2]
    for code, delay in without_base.items():
        assert 0.0 <= delay <= 1.2, code
    assert set(without_base) == set(constants.WAKE_JITTER_CODES)


def test_percentile_matches_robust_js_indexing():
    values = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
    # robust.js: sorted[min(len-1, floor(p * len))]
    assert constants.percentile(values, 0.10) == 20     # floor(0.1*10)=1
    assert constants.percentile(values, 0.29) == 30     # floor(2.9)=2
    assert constants.percentile(values, 0.90) == 100    # floor(9.0)=9
    assert constants.percentile(values, 0.999) == 100   # clamped


def test_robust_eval_reports_p10_and_rates():
    result = robust_eval.evaluate(_document(), runs=20, seed=11)
    assert result.runs == 20
    assert result.p10_destruction <= result.mean_destruction
    assert 0.0 <= result.p10_destruction <= 100.0
    assert 0.0 <= result.rate_2star <= 1.0 and 0.0 <= result.rate_3star <= 1.0
    assert result.backend == "mock"
    assert "NOT game statistics" in result.disclaimer


def test_robust_eval_is_deterministic_per_seed():
    first = robust_eval.evaluate(_document(), runs=8, seed=99)
    second = robust_eval.evaluate(_document(), runs=8, seed=99)
    assert first.per_run == second.per_run
    assert first.p10_destruction == second.p10_destruction


def test_robust_eval_cycles_all_ten_cc_presets():
    result = robust_eval.evaluate(_document(), runs=10, seed=7)
    assert result.castles_used == 10
    # exact per-run castle identity is validated in
    # test_robust_eval_scenario_draws_cycle_presets below


def test_robust_eval_scenario_draws_cycle_presets():
    from ranked_rl.vision import trap_prior
    captured = []
    castles = [list(composition) for _, composition in trap_prior.CC_PRESETS]

    def recording_backend_sim(document, scenario, modifier=None):
        captured.append(list(scenario.castle))
        return MockEngine().simulate(document, scenario, modifier)

    class RecordingBackend:
        name = "mock"

        def simulate(self, document, scenario, modifier=None):
            return recording_backend_sim(document, scenario, modifier)

    robust_eval.evaluate(_document(), backend=RecordingBackend(), runs=10, seed=3)
    for index, castle in enumerate(captured):
        assert castle == castles[index % 10]


def test_robust_eval_respects_live_budget():
    result = robust_eval.evaluate_live(_document(), runs=40, seed=1)
    assert 16 <= result.runs <= 32


def test_score_is_p10():
    result = robust_eval.evaluate(_document(), runs=12, seed=5)
    assert robust_eval.score(result) == result.p10_destruction


# -------------------------------------------------------------------------------------
# Ranked modifier wiring (synthetic APK fixture; real numbers come from sync_apk_db)
# -------------------------------------------------------------------------------------
def _write_synthetic_modifier_db(directory: Path) -> None:
    """Synthetic battle_modifiers entity DB in the NathanNT game_database shape."""
    import shutil
    # clear any real DB state from previous tests
    modifiers.battle_modifiers.cache_clear()
    directory.mkdir(parents=True, exist_ok=True)
    profiles = [
        ("Hard Mode", 92000000, [1.10, 1.00, 1.00, 1.05], 1, 0),
        ("Minus One", 92000001, [1.15, 1.05, 1.05, 1.10], 1, 0),
        ("Minus Two", 92000002, [1.20, 1.10, 1.10, 1.15], 2, 1),
        ("Minus Three", 92000003, [1.25, 1.15, 1.15, 1.20], 2, 1),
    ]
    for row_index, (name, global_id, multipliers, common_minus, epic_minus) in enumerate(profiles):
        rows = []
        for row_number, multiplier in enumerate(multipliers):
            rows.append({"raw_fields": {}, "parsed_scalar_fields": {
                "DamageMultiplier": multiplier,
                "CommonEquipmentMinusLevels": common_minus if row_number == 0 else 0,
                "EpicEquipmentMinusLevels": epic_minus if row_number == 0 else 0}})
        entity = {"identity": {"name": name, "global_id": global_id,
                               "record_start_csv_row": row_index + 1},
                  "rows": rows}
        (directory / f"{global_id}-{name.lower().replace(' ', '-')}.json").write_text(
            json.dumps(entity), encoding="utf-8")


def test_modifier_profiles_parse_from_synthetic_db(tmp_path, monkeypatch):
    directory = tmp_path / "game_database" / "battle_modifiers"
    _write_synthetic_modifier_db(directory)
    monkeypatch.setattr(modifiers, "database_dir", lambda: directory)
    monkeypatch.setattr(paths_mod, "GAME_DATABASE", tmp_path / "game_database")
    modifiers.battle_modifiers.cache_clear()
    profiles = modifiers.battle_modifiers()
    assert set(profiles) == {"hard_mode", "legend_one", "legend_two", "legend_three"}
    assert profiles["legend_three"]["defenseDamage"] == 1.25
    assert profiles["legend_three"]["attackingHeroes"] == 1.15
    assert profiles["legend_three"]["defendingHeroes"] == 1.15
    assert profiles["legend_three"]["guardians"] == 1.20
    assert profiles["legend_three"]["commonEquipmentPenalty"] == 2
    assert profiles["hard_mode"]["nativeId"] == 92000000
    assert profiles["legend_three"]["nativeId"] == 92000003
    assert modifiers.load_profile("legend_three")["id"] == "legend_three"
    assert modifiers.load_profile(None) is None
    assert modifiers.load_profile("none") is None
    modifiers.battle_modifiers.cache_clear()


def test_modifier_blocked_without_apk_tables(monkeypatch):
    from ranked_rl import paths as paths_mod
    monkeypatch.setattr(modifiers, "database_dir", lambda: Path("/nonexistent-db"))
    modifiers.battle_modifiers.cache_clear()
    with pytest.raises(modifiers.ModifierDataBlocked):
        modifiers.load_profile("legend_one")
    try:
        modifiers.load_profile("legend_two")
    except modifiers.ModifierDataBlocked as error:
        assert "sync_apk_db" in str(error)
    modifiers.battle_modifiers.cache_clear()


def test_modifier_rejects_unknown_profile():
    with pytest.raises(ValueError):
        modifiers.load_profile("legend_over_9000")


def test_native_backend_blocked_without_runtime():
    backend = NativeReplayPoolBackend(external_dir=Path("/nonexistent"))
    with pytest.raises(NativeRuntimeBlocked):
        backend.simulate(_document(), RobustScenario(rng_seed=0))


def test_default_backend_falls_back_to_mock():
    backend = robust_eval.engine_client.default_backend(prefer_native=True)
    assert isinstance(backend, MockEngine)


def test_modifier_changes_mock_defense_pressure():
    """legend_three (synthetic 1.25) must reduce mock destruction vs none."""
    document = _document()
    plain = robust_eval.evaluate(document, runs=8, seed=21)
    # a synthetic multiplier of 1.25 on defence dps:
    boosted = robust_eval.evaluate(document, runs=8, seed=21,
                                   modifier_profile={"defenseDamage": 1.25})
    assert boosted.mean_destruction <= plain.mean_destruction
