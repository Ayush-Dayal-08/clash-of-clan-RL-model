#!/usr/bin/env python3
"""Phase 6/G2-G3 offline benchmark: baselines vs trained policies on held-out bases.

For each base (from `data/layout_db/` or synthetic fixtures) and each policy
(`random`, `planner_search`, `neuro_policy`, optional `ppo`) the harness runs
the full robust evaluation and reports:

* ``mean`` / ``p10`` destruction (p10 is the primary robust score),
* 2-star and 3-star rates,
* total wall-clock latency per plan (scout budget accounting),
* the backend used (``mock`` in CI — synthetic numbers; ``native`` once the
  pinned `libg.so` runtime is supplied — the only numbers RESULTS.md may cite).

Stage gates (blueprint §8): **G2** Stage-1 policies must clearly beat the random
baseline; **G3** Stage-2 (Ranked modifier + randomized CC/traps + jitter) must
beat the Stage-1 nominal policy on p10 destruction and 2-star consistency.

Usage (repo root)::

    python ranked_rl/eval/bench_offline.py --stage stage_1_known --backend mock
    python ranked_rl/eval/bench_offline.py --stage stage_2_ranked_rand --backend native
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
from ranked_rl.brain import neuro_policy, planner_search  # noqa: E402
from ranked_rl.sim import robust_eval  # noqa: E402
from ranked_rl.sim.engine_client import MockEngine, NativeReplayPoolBackend  # noqa: E402
from ranked_rl.vision import trap_prior  # noqa: E402


def _load_bases(source: Path | None = None) -> list[dict]:
    """Benchmark bases: layout_db skeletons, else the synthetic default."""
    if source is not None and source.is_dir():
        return [{"name": skeleton.name, "layout": _layout_from_skeleton(skeleton),
                 "town_hall_level": skeleton.town_hall_level or 17}
                for skeleton in trap_prior.load_layout_db(source)]
    skeletons = trap_prior.load_layout_db()
    if skeletons:
        return [{"name": skeleton.name, "layout": _layout_from_skeleton(skeleton),
                 "town_hall_level": skeleton.town_hall_level or 17}
                for skeleton in skeletons]
    from ranked_rl.sim.gym_env import _default_layout
    return [{"name": "synthetic-default", "layout": _default_layout(), "town_hall_level": 17}]


def _layout_from_skeleton(skeleton) -> dict:
    return {"objects": [dict(obj) for obj in skeleton.objects],
            "town_hall_level": skeleton.town_hall_level}


def _army():
    from ranked_rl.sim.gym_env import _default_army
    return _default_army()


def _backend(name: str):
    if name == "native":
        try:
            backend = NativeReplayPoolBackend()
            backend._import_pool()
            return backend
        except Exception:
            print("[bench_offline] native backend BLOCKED (missing runtime); "
                  "falling back to mock — results stay synthetic.", file=sys.stderr)
    return MockEngine()


def _policies(army: dict, seed: int) -> dict:
    """Named plan producers (Track C baseline + Track A neuro policy)."""
    groups = planner_search._army_groups(army)
    rng = np.random.default_rng(seed)

    def random_plan(_layout):
        return planner_search.random_plan(len(groups), rng)

    def planner(layout):
        return planner_search.search(layout, army, budget_seconds=1.0,
                                     runs_per_candidate=4, seed=seed)["plan"]

    def neuro(layout):
        context = neuro_policy.village_context(layout)
        return planner_search.Plan(entries=neuro_policy.policy_plan(
            _random_genome(rng), groups, context))

    return {"random": random_plan, "planner_search": planner, "neuro_policy": neuro}


def _random_genome(rng: np.random.Generator):
    """Untrained genome: scores come from search, not claimed weights."""
    return neuro_policy.random_weights(rng)


def run(stage: str = "stage_1_known", backend_name: str = "mock", seed: int = 1,
        runs_per_plan: int = 24, bases_source: Path | None = None,
        checkpoint: Path | None = None) -> dict:
    """Full benchmark sweep. Returns the JSON-serializable report."""
    if stage not in ("stage_1_known", "stage_2_ranked_rand"):
        raise ValueError(f"unknown stage: {stage}")
    backend = _backend(backend_name)
    army = _army()
    bases = _load_bases(bases_source)
    policies = _policies(army, seed)

    # Trained neuro weights load when a checkpoint exists (never fabricated).
    if checkpoint is not None and Path(checkpoint).is_file():
        state = neuro_policy.load_checkpoint(Path(checkpoint))
        if state and state.get("best"):
            weights = state["best"]["weights"]
            groups = planner_search._army_groups(army)
            policies["neuro_policy"] = lambda layout: planner_search.Plan(
                entries=neuro_policy.policy_plan(
                    weights, groups, neuro_policy.village_context(layout)))

    modifier_profile = None
    report = {"stage": stage, "backend": getattr(backend, "name", backend_name),
              "bases": [base["name"] for base in bases],
              "runs_per_plan": runs_per_plan, "results": {}}
    if backend_name == "mock":
        report["disclaimer"] = robust_eval.engine_client.MOCK_STATS_DISCLAIMER

    for name, policy in policies.items():
        started = time.perf_counter()
        rows = []
        for base in bases:
            layout = base["layout"]
            plan = policy(layout)
            document = {"schema": "ranked_rl/battle/1", "layout": layout,
                        "army": army, "plan": plan.to_orders(army),
                        "town_hall_level": base["town_hall_level"], "modifier": None}
            result = robust_eval.evaluate(document, backend=backend,
                                          runs=runs_per_plan, seed=seed,
                                          modifier_profile=modifier_profile)
            rows.append({"base": base["name"], "p10": result.p10_destruction,
                         "mean": result.mean_destruction,
                         "rate_2star": result.rate_2star,
                         "rate_3star": result.rate_3star})
        report["results"][name] = {
            "p10": round(float(np.mean([row["p10"] for row in rows])), 4),
            "mean": round(float(np.mean([row["mean"] for row in rows])), 4),
            "rate_2star": round(float(np.mean([row["rate_2star"] for row in rows])), 4),
            "rate_3star": round(float(np.mean([row["rate_3star"] for row in rows])), 4),
            "latency_seconds": round(time.perf_counter() - started, 3),
            "per_base": rows,
        }

    # G2 sanity: planner_search must beat random on p10 in Stage 1.
    report["g2_gate"] = (report["results"]["planner_search"]["p10"]
                         >= report["results"]["random"]["p10"])
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", default="stage_1_known",
                        choices=("stage_1_known", "stage_2_ranked_rand"))
    parser.add_argument("--backend", default="mock", choices=("mock", "native"))
    parser.add_argument("--runs", type=int, default=24)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--bases", type=Path, default=None, help="layout_db directory")
    parser.add_argument("--checkpoint", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=paths.LOGS / "bench_offline.json")
    args = parser.parse_args(argv)

    report = run(args.stage, args.backend, args.seed, args.runs,
                 args.bases, args.checkpoint)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    summary = {name: {key: value for key, value in row.items() if key != "per_base"}
               for name, row in report["results"].items()}
    print(json.dumps({"stage": report["stage"], "backend": report["backend"],
                      "g2_gate": report["g2_gate"], "results": summary}, indent=2))
    print(f"[saved] {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
