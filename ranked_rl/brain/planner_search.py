"""Phase 6 / Track C: baseline test-time planner search.

Hybrid search over attack plans, scored by the robust `p10` evaluator
(`sim/robust_eval.py`), combining the two upstream structures the blueprint
pins:

* `Matiky/coc-attack-planner` `coc_sim/planner.py` — parameter-space plans
  (angle / spread / waves) explored by random sampling then hill-climbing;
* `DiVitoTommaso` `sim/engine/plan.js` — plan = per-group (zone, wave) over the
  24 border landing zones with wave pacing ``WAVE_GAP=4s``, ``GROUP_SPREAD=0.15s``
  and fan-out ``CELL_SPREAD=2`` tiles;
* `NathanNT` `studio_planner.py` signals — `trim_win` (shorten the replay to the
  first winning tick), `repair` / `continue_attack` (recycle bad orders) are
  native-runtime refinements and plug in once the runtime exists.

The search runs entirely inside the strict 4-8 s scout budget with an explicit
wall-clock deadline: candidates are scored with a small `robust_eval` run count
(live: 16-32), the best plan is kept, and `planner_search.refine` hill-climbs
until the budget expires.  This baseline needs **zero neural training** and
validates the full pipeline end-to-end (blueprint Phase 6 order: Track C first).
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants  # noqa: E402
from ranked_rl.constants import (CELL_SPREAD, GROUP_SPREAD, WAVE_GAP,  # noqa: E402
                                 WAVE_COUNT, ZONES, zone_anchor)
from ranked_rl.sim import robust_eval  # noqa: E402
from ranked_rl.sim.engine_client import MockEngine  # noqa: E402


@dataclass
class Plan:
    """Per-group landing zone + wave (DiVitoTommaso plan.js plan shape)."""
    entries: list[dict] = field(default_factory=list)   # [{group_index, zone, wave}]

    def to_orders(self, army: dict) -> list[dict]:
        """Compile the plan into ranked_rl battle orders (plan.js toActions).

        plan.js: ``x = z.x + (z.ny != 0 ? spread : z.nx * 0.5)`` and
        ``y = z.y + (z.nx != 0 ? spread : z.ny * 0.5)`` — groups fan out *along*
        their edge, half a tile inside it (zone_anchor applies the inward offset).
        """
        orders: list[dict] = []
        groups = _army_groups(army)
        for entry in self.entries:
            group = groups[entry["group_index"]]
            zone = ZONES[entry["zone"] % len(ZONES)]
            wave = max(0, min(WAVE_COUNT - 1, entry["wave"]))
            t0 = wave * WAVE_GAP
            count = int(group.get("count", 1))
            anchor_x, anchor_y = zone_anchor(zone)
            for k in range(count):
                spread = (k - (count - 1) / 2) * 0.9
                if zone.nx != 0:      # left/right edges: fan out vertically
                    x, y = anchor_x, anchor_y + spread
                else:                 # top/bottom edges: fan out horizontally
                    x, y = anchor_x + spread, anchor_y
                x = float(np.clip(x, -2.5, 46.5))
                y = float(np.clip(y, -2.5, 46.5))
                orders.append({"kind": group["kind"], "id": group["id"],
                               "x": x, "y": y, "count": 1,
                               "t_seconds": t0 + k * GROUP_SPREAD})
        orders.sort(key=lambda order: order["t_seconds"])
        return orders


def _army_groups(army: dict) -> list[dict]:
    """Group the army into plan units: one entry per unit type + heroes + siege."""
    groups = ([{"kind": "troop", "id": unit["id"], "count": unit["count"],
                "name": unit.get("name")}
               for unit in army.get("units", [])]
              + [{"kind": "hero", "id": hero["id"], "count": 1,
                  "name": hero.get("name")} for hero in army.get("heroes", [])])
    siege = army.get("siege")
    if siege:
        groups.append({"kind": "siege", "id": siege["id"], "count": 1,
                       "name": siege.get("name")})
    return groups


def random_plan(groups: int, rng: np.random.Generator) -> Plan:
    """plan.js randomPlan: uniform zone / wave per group."""
    return Plan(entries=[{"group_index": index,
                          "zone": int(rng.integers(0, len(ZONES))),
                          "wave": int(rng.integers(0, WAVE_COUNT))}
                         for index in range(groups)])


def mutate_plan(plan: Plan, rng: np.random.Generator, rate: float = 0.25) -> Plan:
    """plan.js mutatePlan: reroll zone / step wave for ~25% of the groups."""
    entries = []
    for entry in plan.entries:
        if rng.random() < rate:
            entries.append({"group_index": entry["group_index"],
                            "zone": int(rng.integers(0, len(ZONES))),
                            "wave": max(0, min(WAVE_COUNT - 1,
                                        entry["wave"] + (-1 if rng.random() < 0.5 else 1)))})
        else:
            entries.append(dict(entry))
    return Plan(entries=entries)


def _document(layout: dict, army: dict, plan: Plan) -> dict:
    return {"schema": "ranked_rl/battle/1", "layout": layout, "army": army,
            "plan": plan.to_orders(army), "town_hall_level": 17, "modifier": None}


def score_plan(layout: dict, army: dict, plan: Plan, *, runs: int, seed: int,
               backend=None, modifier_profile: dict | None = None) -> robust_eval.RobustResult:
    """Robust p10 score of one plan (the planner's only judge)."""
    return robust_eval.evaluate(_document(layout, army, plan), backend=backend,
                                runs=runs, seed=seed, modifier_profile=modifier_profile)


def search(layout: dict, army: dict, *, budget_seconds: float = 6.0,
           runs_per_candidate: int = 16, seed: int = 1,
           backend=None, modifier_profile: dict | None = None,
           random_samples: int = 12) -> dict:
    """Random sampling + hill-climb under a wall-clock budget (scout window).

    Returns ``{"plan", "score", "iterations", "elapsed"}``.  Deterministic for a
    fixed seed; the wall-clock deadline only bounds how long the hill-climb can
    continue.
    """
    started = time.perf_counter()
    rng = np.random.default_rng(seed)
    groups = len(_army_groups(army))
    best, best_score = None, float("-inf")

    # 1. random sampling (Matiky planner baseline)
    for _ in range(random_samples):
        candidate = random_plan(groups, rng)
        result = score_plan(layout, army, candidate, runs=runs_per_candidate,
                            seed=int(rng.integers(0, 2**31)), backend=backend,
                            modifier_profile=modifier_profile)
        if result.p10_destruction > best_score:
            best, best_score = candidate, result.p10_destruction
        if time.perf_counter() - started > budget_seconds:
            break

    # 2. hill-climbing until the budget expires
    iterations = 0
    while time.perf_counter() - started < budget_seconds:
        candidate = mutate_plan(best, rng)
        result = score_plan(layout, army, candidate, runs=runs_per_candidate,
                            seed=int(rng.integers(0, 2**31)), backend=backend,
                            modifier_profile=modifier_profile)
        iterations += 1
        if result.p10_destruction > best_score:
            best, best_score = candidate, result.p10_destruction
    return {"plan": best, "score": best_score, "iterations": iterations,
            "elapsed": round(time.perf_counter() - started, 3),
            "runs_per_candidate": runs_per_candidate}


def refine(plan: Plan, layout: dict, army: dict, *, budget_seconds: float = 2.0,
           runs_per_candidate: int = 16, seed: int = 7, backend=None,
           modifier_profile: dict | None = None) -> dict:
    """Polish an existing plan (policy proposals get refined here at test time)."""
    outcome = search(layout, army, budget_seconds=budget_seconds,
                      runs_per_candidate=runs_per_candidate, seed=seed,
                      backend=backend, modifier_profile=modifier_profile,
                      random_samples=0)
    baseline = score_plan(layout, army, plan, runs=runs_per_candidate, seed=seed,
                          backend=backend, modifier_profile=modifier_profile)
    if baseline.p10_destruction >= outcome["score"]:
        return {"plan": plan, "score": baseline.p10_destruction,
                "iterations": 0, "elapsed": outcome["elapsed"]}
    return outcome


def trim_win(plan: Plan, layout: dict, army: dict, *, backend=None,
             runs_per_candidate: int = 8, seed: int = 11) -> Plan:
    """NathanNT studio_planner.trim_win analogue: drop trailing waves that do not
    change the p10 outcome (shorter replays are cheaper to verify live)."""
    backend = backend or MockEngine()
    base = score_plan(layout, army, plan, runs=runs_per_candidate, seed=seed,
                      backend=backend)
    best_plan, best_score = plan, base.p10_destruction
    trimmed = Plan(entries=[dict(entry) for entry in plan.entries])
    while trimmed.entries:
        candidate = Plan(entries=trimmed.entries[:-1])
        result = score_plan(layout, army, candidate, runs=runs_per_candidate,
                            seed=seed, backend=backend)
        if result.p10_destruction < best_score:
            break
        best_plan, best_score = candidate, result.p10_destruction
        trimmed = candidate
    return best_plan


if __name__ == "__main__":  # pragma: no cover - CLI for offline planning
    import argparse
    import json

    from ranked_rl.sim.gym_env import _default_army, _default_layout

    parser = argparse.ArgumentParser(description="baseline planner search")
    parser.add_argument("--budget", type=float, default=6.0)
    parser.add_argument("--runs", type=int, default=16)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    outcome = search(_default_layout(), _default_army(), budget_seconds=args.budget,
                     runs_per_candidate=args.runs, seed=args.seed)
    print(json.dumps({"score": outcome["score"], "iterations": outcome["iterations"],
                      "elapsed": outcome["elapsed"],
                      "plan": outcome["plan"].entries}, indent=2))
