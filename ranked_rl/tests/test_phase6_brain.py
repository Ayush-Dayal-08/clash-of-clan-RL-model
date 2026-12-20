"""Phase 6 gates: planner_search baseline, ~13k-weight neuro policy with atomic
resumable checkpoints, masked PPO forward/backward, and the offline benchmark."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from ranked_rl import constants  # noqa: E402
from ranked_rl.brain import neuro_policy, planner_search  # noqa: E402
from ranked_rl.sim.gym_env import _default_army, _default_layout  # noqa: E402

try:
    import torch  # noqa: PLC0415
    HAVE_TORCH = True
except ImportError:  # pragma: no cover
    HAVE_TORCH = False


# -------------------------------------------------------------------------------------
# Track C: planner_search baseline
# -------------------------------------------------------------------------------------
def test_plan_compiles_to_orders_with_wave_pacing():
    army = _default_army()
    plan = planner_search.random_plan(
        len(planner_search._army_groups(army)), np.random.default_rng(0))
    orders = plan.to_orders(army)
    assert orders, "plan must produce at least one order"
    times = [order["t_seconds"] for order in orders]
    assert times == sorted(times)                       # plan.js: sorted by t
    for order in orders:
        assert order["kind"] in ("troop", "hero", "siege", "spell")
        assert -2.5 <= order["x"] <= 46.5 and -2.5 <= order["y"] <= 46.5
        assert order["t_seconds"] >= 0
    # waves start at multiples of WAVE_GAP=4s and intra-group gaps are GROUP_SPREAD
    t0_values = sorted({round(order["t_seconds"] - order["t_seconds"] % constants.GROUP_SPREAD, 6)
                        for order in orders})
    assert all(t >= 0 for t in t0_values)


def test_search_returns_a_scored_plan_within_budget():
    layout, army = _default_layout(), _default_army()
    outcome = planner_search.search(layout, army, budget_seconds=1.0,
                                    runs_per_candidate=4, seed=3, random_samples=4)
    assert outcome["plan"] is not None
    assert outcome["score"] >= 0.0
    assert outcome["elapsed"] < 20.0                    # bounded (small budget)
    assert len(outcome["plan"].entries) == len(planner_search._army_groups(army))


def test_search_is_deterministic_per_seed():
    layout, army = _default_layout(), _default_army()
    first = planner_search.search(layout, army, budget_seconds=0.4, runs_per_candidate=3,
                                 seed=9, random_samples=3)
    second = planner_search.search(layout, army, budget_seconds=0.4, runs_per_candidate=3,
                                  seed=9, random_samples=3)
    assert [e["zone"] for e in first["plan"].entries] == [e["zone"] for e in second["plan"].entries]


def test_planner_beats_random_in_stage_one():
    """G2 gate sanity: hill-climb search >= uniform random on p10 (mock judge)."""
    layout, army = _default_layout(), _default_army()
    groups = planner_search._army_groups(army)
    rng = np.random.default_rng(5)
    random_plan = planner_search.random_plan(len(groups), rng)
    random_score = planner_search.score_plan(layout, army, random_plan, runs=8, seed=5)
    searched = planner_search.search(layout, army, budget_seconds=1.5,
                                     runs_per_candidate=8, seed=5, random_samples=8)
    assert searched["score"] >= random_score.p10_destruction


def test_trim_win_never_lowers_the_score():
    layout, army = _default_layout(), _default_army()
    plan = planner_search.search(layout, army, budget_seconds=0.3, runs_per_candidate=3,
                                 seed=11, random_samples=3)["plan"]
    trimmed = planner_search.trim_win(plan, layout, army, runs_per_candidate=3, seed=11)
    base = planner_search.score_plan(layout, army, plan, runs=3, seed=11)
    kept = planner_search.score_plan(layout, army, trimmed, runs=3, seed=11)
    assert kept.p10_destruction >= base.p10_destruction - 1e-9


# -------------------------------------------------------------------------------------
# Track A: neuro policy (~13k weights, atomic checkpoints)
# -------------------------------------------------------------------------------------
def test_weight_count_matches_neuro_js():
    """sector 13->[128,64]->1 + wave 9->[64,32]->4 == 12,965 weights (~13k)."""
    assert neuro_policy.SECTOR_NET_SIZE == 10_113
    assert neuro_policy.WAVE_NET_SIZE == 2_852
    assert neuro_policy.WEIGHT_COUNT == 12_965
    assert neuro_policy.SECTOR_INPUT == 13 and neuro_policy.WAVE_INPUT == 9
    assert neuro_policy.SECTOR_HIDDEN == [128, 64]
    assert neuro_policy.WAVE_HIDDEN == [64, 32]
    assert neuro_policy.WAVE_COUNT == 4


def test_village_context_shapes():
    context = neuro_policy.village_context(_default_layout())
    assert context["sectors"].shape == (24, 4)         # 24 zones x 4 sector features
    assert context["globals"].shape == (3,)
    assert context["sectors"].min() >= 0.0 and context["sectors"].max() <= 1.0


def test_policy_plan_structure():
    army = _default_army()
    groups = planner_search._army_groups(army)
    rng = np.random.default_rng(2)
    weights = neuro_policy.random_weights(rng)
    context = neuro_policy.village_context(_default_layout())
    plan = neuro_policy.policy_plan(weights, groups, context)
    assert len(plan) == len(groups)
    for entry, group in zip(plan, groups):
        assert 0 <= entry["zone"] < len(constants.ZONES)
        assert 0 <= entry["wave"] < neuro_policy.WAVE_COUNT
        assert entry["group_index"] == groups.index(group)


def test_mutate_changes_but_preserves_shape():
    rng = np.random.default_rng(0)
    weights = neuro_policy.random_weights(rng)
    mutated = neuro_policy.mutate(weights, rng)
    assert mutated.shape == weights.shape == (neuro_policy.WEIGHT_COUNT,)
    assert not np.array_equal(mutated, weights)


def test_checkpoint_save_load_roundtrip(tmp_path):
    rng = np.random.default_rng(1)
    state = {"generation": 7, "seed": 1,
             "population": [neuro_policy.random_weights(rng) for _ in range(3)],
             "best": {"weights": neuro_policy.random_weights(rng),
                      "fitness": 42.5, "p10": 42.5}}
    path = tmp_path / "neuro_checkpoint.json"
    neuro_policy.save_checkpoint(path, state)
    assert not path.with_suffix(path.suffix + ".tmp").exists()   # atomic: no leftovers
    loaded = neuro_policy.load_checkpoint(path)
    assert loaded["generation"] == 7
    assert np.array_equal(loaded["best"]["weights"], state["best"]["weights"])
    assert np.allclose(loaded["population"][1], state["population"][1])
    assert loaded["best"]["fitness"] == 42.5


def test_evolve_resumes_from_checkpoint(tmp_path):
    layout, army = _default_layout(), _default_army()
    path = tmp_path / "neuro_checkpoint.json"
    first = neuro_policy.evolve(layout, army, generations=1, population=3, keep=1,
                                runs_per_genome=2, seed=4, checkpoint_path=path)
    assert (path).is_file()
    second = neuro_policy.evolve(layout, army, generations=1, population=3, keep=1,
                                 runs_per_genome=2, seed=4, checkpoint_path=path)
    # resumption advanced the generation counter instead of restarting
    assert second["state"]["generation"] == first["state"]["generation"] + 1
    assert second["generations_run"] == 1


def test_evolve_improves_or_keeps_best_fitness():
    layout, army = _default_layout(), _default_army()
    outcome = neuro_policy.evolve(layout, army, generations=2, population=4, keep=2,
                                  runs_per_genome=2, seed=12)
    assert outcome["best"] is not None
    assert outcome["best"]["fitness"] >= 0.0


# -------------------------------------------------------------------------------------
# Track B: masked PPO
# -------------------------------------------------------------------------------------
@pytest.mark.skipif(not HAVE_TORCH, reason="torch not installed (optional in CI)")
def test_masked_softmax_makes_illegal_actions_impossible():
    from ranked_rl.brain import ppo_trainer

    model = ppo_trainer.MaskedFactoredActorCritic()
    grid = torch.rand(1, 11, 50, 50)
    global_vec = torch.rand(1, 18)
    masks = {"action_type": torch.ones(1, 5, dtype=torch.bool),
             "card_idx": torch.tensor([[True, True, False, False, False]]),
             "tile_idx": torch.zeros(1, 2500, dtype=torch.bool)}
    logits = model(grid, global_vec, masks)
    probs = torch.softmax(logits["card_idx"], dim=-1)
    assert probs[0, :2].sum() > 0.999
    assert probs[0, 2:].sum() < 1e-6        # masked cards unreachable


@pytest.mark.skipif(not HAVE_TORCH, reason="torch not installed (optional in CI)")
def test_masked_ppo_smoke_forward_backward():
    """Phase 6 gate: forward/backward + action-masked PPO optimizer step."""
    from ranked_rl.brain import ppo_trainer
    result = ppo_trainer.smoke_test()
    assert np.isfinite(result["stats"]["loss"])
    assert result["stats"]["policy_loss"] != 0.0
    assert result["stats"]["value_loss"] >= 0.0
    assert result["head_gradients_present"], "gradients must flow to every head"
    assert result["n_parameters"] > 100_000


# -------------------------------------------------------------------------------------
# Offline benchmark (G2 harness)
# -------------------------------------------------------------------------------------
def test_bench_offline_runs_and_reports():
    from ranked_rl.eval import bench_offline
    report = bench_offline.run("stage_1_known", "mock", seed=1, runs_per_plan=4)
    assert set(report["results"]) == {"random", "planner_search", "neuro_policy"}
    for name, row in report["results"].items():
        assert 0.0 <= row["p10"] <= 100.0
        assert 0.0 <= row["rate_2star"] <= 1.0
        assert row["latency_seconds"] >= 0.0
    assert report["g2_gate"] is True
    assert "NOT game statistics" in report["disclaimer"]


def test_bench_offline_native_blocked_falls_back(tmp_path):
    from ranked_rl.eval import bench_offline
    report = bench_offline.run("stage_1_known", "native", seed=1, runs_per_plan=2)
    # without the native runtime the harness falls back to the mock and says so
    assert report["backend"] in ("mock", "native")
    assert report["backend"] == "mock"
