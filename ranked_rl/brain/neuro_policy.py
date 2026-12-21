"""Phase 6 / Track A: compact ~13k-weight neuroevolution policy.

Exact port of `DiVitoTommaso` `sim/engine/neuro.js` + `sim/neuro_cli.js`:

* **Inputs** — per-group features (``count/20, isHero, isSpell, isSiege,
  level/20, order`` = 6), per-sector features (``defenseThreat / totalDps``,
  nearest-defence distance, wall density, distance-to-TH, each clamped 0..1) and
  global features (TH delta, defence count, total DPS) = 13 inputs for the
  sector net, 9 for the wave net.
* **Architecture** — sector MLP ``13 -> [128, 64] -> 1`` scores every one of the
  24 landing zones per group; wave MLP ``9 -> [64, 32] -> 4`` picks the wave;
  tanh hidden layers, linear outputs, weights packed back-to-back in one
  genome of ``12_965`` floats (~13k, matching neuro.js).
* **Evolution** — mu+lambda selection over that genome, scored by the robust
  evaluator's ``p10`` fitness on batches of (base, trap, CC) scenarios.
* **Checkpoints** — atomic and resumable: write to ``*.tmp`` then
  ``os.replace`` (neuro_cli.js saveCheckpoint), so Ctrl+C never corrupts a run.

Runs comfortably on the i5-1235U host (pure numpy); the native libg.so backend
replaces the mock judge once the runtime is supplied.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.constants import (KEY_TARGET_CODES, ZONES, zone_anchor)  # noqa: E402, F401

# --- neuro.js architecture constants -------------------------------------------------
GROUP_FEATS = 6
SECTOR_FEATS = 4
GLOBAL_FEATS = 3
SECTOR_HIDDEN = [128, 64]
WAVE_HIDDEN = [64, 32]
WAVE_COUNT = 4

SECTOR_INPUT = GROUP_FEATS + SECTOR_FEATS + GLOBAL_FEATS          # 13
WAVE_INPUT = GROUP_FEATS + GLOBAL_FEATS                           # 9
DEFENSE_CODES = frozenset({"CN", "AT", "MO", "AD", "WZ", "TE", "BT", "XB", "IT",
                           "AS", "EA", "SS", "ST", "MN", "MA", "RI", "FS", "MG",
                           "SW", "RT", "FC", "PK", "GU", "CS"})


def _mlp_weight_count(input_size: int, hidden: list[int], output_size: int) -> int:
    """neuro.js layerSize: in*out + out per layer (weights + bias)."""
    count, previous = 0, input_size
    for width in hidden:
        count += previous * width + width
        previous = width
    return count + previous * output_size + output_size


SECTOR_NET_SIZE = _mlp_weight_count(SECTOR_INPUT, SECTOR_HIDDEN, 1)    # 10_113
WAVE_NET_SIZE = _mlp_weight_count(WAVE_INPUT, WAVE_HIDDEN, WAVE_COUNT)  # 2_852
WEIGHT_COUNT = SECTOR_NET_SIZE + WAVE_NET_SIZE                          # 12_965 (~13k)


def random_weights(rng: np.random.Generator) -> np.ndarray:
    """neuro.js randomWeights: uniform [-0.4, 0.4]."""
    return rng.uniform(-0.4, 0.4, WEIGHT_COUNT).astype(np.float64)


def mutate(weights: np.ndarray, rng: np.random.Generator,
           sigma: float = 0.08) -> np.ndarray:
    """neuro.js mutate: uniform +- sigma noise per gene."""
    return weights + rng.uniform(-sigma, sigma, weights.shape)


def _mlp_forward(weights: np.ndarray, offset: int, input_size: int,
                 hidden: list[int], output_size: int, activation: np.ndarray) -> tuple[np.ndarray, int]:
    """neuro.js mlpForward: tanh hidden layers, linear output; returns (out, next)."""
    position = offset
    previous_size, current = input_size, activation
    for width in hidden:
        block = weights[position:position + previous_size * width].reshape(previous_size, width)
        position += previous_size * width
        bias = weights[position:position + width]
        position += width
        current = np.tanh(block.T @ current + bias)
        previous_size = width
    block = weights[position:position + previous_size * output_size].reshape(previous_size, output_size)
    position += previous_size * output_size
    bias = weights[position:position + output_size]
    position += output_size
    return (block.T @ current + bias), position


# -------------------------------------------------------------------------------------
# Village context (neuro.js villageContext: computed once, genome-independent)
# -------------------------------------------------------------------------------------
def village_context(layout: dict, town_hall_level: int = 17) -> dict:
    """Sector/global features: defence threat, wall density, TH distance."""
    objects = layout.get("objects", [])
    defenses, walls = [], []
    th = None
    for obj in objects:
        code = obj.get("code")
        if code == "TH":
            th = obj
        if code in DEFENSE_CODES:
            defenses.append((float(obj["x"]), float(obj["y"])))
        elif code == "W":
            walls.append((float(obj["x"]), float(obj["y"])))
    th_x, th_y = (float(th["x"]), float(th["y"])) if th else (22.0, 22.0)
    total_threat = float(len(defenses)) or 1.0

    sectors = []
    for zone in ZONES:
        zone_x, zone_y = zone.x, zone.y
        threat, nearest = 0.0, float("inf")
        for dx, dy in defenses:
            distance = math.hypot(dx - zone_x, dy - zone_y)
            threat += 1.0 / (1.0 + distance / 8.0)
            nearest = min(nearest, distance)
        wall_count = sum(1.0 for wx, wy in walls if math.hypot(wx - zone_x, wy - zone_y) < 6.0)
        dist_th = math.hypot(zone_x - th_x, zone_y - th_y)
        sectors.append([threat / total_threat, min(1.0, nearest / 20.0),
                        min(1.0, wall_count / 10.0), min(1.0, dist_th / 48.0)])
    globals_vector = [0.0, min(1.0, len(defenses) / 60.0),
                      min(1.0, total_threat * 66.0 / 4000.0)]
    return {"sectors": np.asarray(sectors, dtype=np.float64),
            "globals": np.asarray(globals_vector, dtype=np.float64)}


def group_features(groups: list[dict]) -> list[np.ndarray]:
    """neuro.js groupFeatures for every plan group."""
    total = max(1, len(groups))
    features = []
    for index, group in enumerate(groups):
        count = float(group.get("count", 1))
        is_hero = 1.0 if group.get("kind") == "hero" else 0.0
        is_spell = 1.0 if group.get("kind") == "spell" else 0.0
        is_siege = 1.0 if group.get("kind") == "siege" else 0.0
        level = float(group.get("level", 1))
        features.append(np.array([count / 20.0, is_hero, is_spell, is_siege,
                                   level / 20.0, index / max(1, total - 1)],
                                  dtype=np.float64))
    return features


def policy_plan(weights: np.ndarray, groups: list[dict], context: dict) -> list[dict]:
    """neuro.js policyPlan: best-scoring zone + argmax wave per group."""
    sector_matrix = np.asarray(context["sectors"], dtype=np.float64)   # (24, 4)
    globals_vector = context["globals"]
    plan = []
    for index, group in enumerate(groups):
        gf = group_features([group])[0]
        rows, _ = sector_matrix.shape
        inputs = np.hstack([np.tile(gf, (rows, 1)), sector_matrix,
                            np.tile(globals_vector, (rows, 1))])
        scores = np.empty(rows, dtype=np.float64)
        for row in range(rows):
            out, _ = _mlp_forward(weights, 0, SECTOR_INPUT, SECTOR_HIDDEN, 1,
                                  inputs[row])
            scores[row] = out[0]
        best_zone = int(np.argmax(scores))
        wave_input = np.concatenate([gf, globals_vector])
        wave_out, _ = _mlp_forward(weights, SECTOR_NET_SIZE, WAVE_INPUT,
                                   WAVE_HIDDEN, WAVE_COUNT, wave_input)
        plan.append({"group_index": index, "zone": best_zone,
                     "wave": int(np.argmax(wave_out))})
    return plan


# -------------------------------------------------------------------------------------
# Evolution (neuro_cli.js: mu + lambda, p10 fitness, atomic resumable checkpoints)
# -------------------------------------------------------------------------------------
def save_checkpoint(path: Path, state: dict) -> None:
    """Atomic checkpoint: tmp file + os.replace (crash-safe, like neuro_cli.js)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    payload = {"generation": state.get("generation", 0), "seed": state.get("seed", 0),
               "population": [list(map(float, genome)) for genome in state["population"]],
               "best": (None if state.get("best") is None else
                        {"weights": list(map(float, state["best"]["weights"])),
                         "fitness": float(state["best"]["fitness"]),
                         "p10": float(state["best"].get("p10", 0.0))}),
               "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(tmp, path)


def load_checkpoint(path: Path) -> dict | None:
    path = Path(path)
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    state = {"generation": payload.get("generation", 0), "seed": payload.get("seed", 0),
             "population": [np.asarray(genome, dtype=np.float64)
                            for genome in payload["population"]]}
    if payload.get("best"):
        state["best"] = {"weights": np.asarray(payload["best"]["weights"], dtype=np.float64),
                         "fitness": float(payload["best"]["fitness"]),
                         "p10": float(payload["best"].get("p10", 0.0))}
    else:
        state["best"] = None
    return state


def _fitness(weights: np.ndarray, layout: dict, army: dict, context: dict,
             runs: int, seed: int, backend=None,
             modifier_profile: dict | None = None) -> tuple[float, float]:
    """Score a genome: compile its plan, evaluate robust p10 (the judge)."""
    from ranked_rl.brain import planner_search
    groups = planner_search._army_groups(army)
    plan = planner_search.Plan(entries=policy_plan(weights, groups, context))
    result = planner_search.score_plan(layout, army, plan, runs=runs, seed=seed,
                                       backend=backend, modifier_profile=modifier_profile)
    return result.p10_destruction, result.mean_destruction


def evolve(layout: dict, army: dict, *, generations: int = 10, population: int = 8,
           keep: int = 3, runs_per_genome: int = 4, seed: int = 1,
           checkpoint_path: Path | None = None, backend=None,
           modifier_profile: dict | None = None,
           time_budget_seconds: float | None = None,
           workers: int = 1) -> dict:
    """mu+lambda neuroevolution with atomic resumable checkpoints."""
    from concurrent.futures import ThreadPoolExecutor

    rng = np.random.default_rng(seed)
    context = village_context(layout)
    state = load_checkpoint(checkpoint_path) if checkpoint_path else None
    if state is None:
        state = {"generation": 0, "seed": seed,
                 "population": [random_weights(rng) for _ in range(population)],
                 "best": None}
        state["generation"] = 0
    started = time.perf_counter()
    generation_index = state["generation"]
    best = state.get("best")
    for generation in range(generations):
        trial_seeds = [int(rng.integers(0, 2**31)) for _ in state["population"]]

        def _score_one(pair: tuple[np.ndarray, int]) -> tuple[float, float, np.ndarray]:
            genome, trial_seed = pair
            fitness, mean = _fitness(genome, layout, army, context,
                                     runs=runs_per_genome, seed=trial_seed,
                                     backend=backend, modifier_profile=modifier_profile)
            return fitness, mean, genome

        pairs = list(zip(state["population"], trial_seeds))
        if workers > 1 and backend is not None:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                scored = list(pool.map(_score_one, pairs))
        else:
            scored = [_score_one(pair) for pair in pairs]
        scored.sort(key=lambda item: -item[0])
        fitness, mean, genome = scored[0]
        if best is None or fitness > best["fitness"]:
            best = {"weights": genome, "fitness": float(fitness),
                    "p10": float(fitness)}
        # mu: keep the top genomes; lambda: refill with mutated copies
        survivors = [item[2] for item in scored[:max(1, keep)]]
        children = []
        while len(survivors) + len(children) < population:
            parent = survivors[int(rng.integers(0, len(survivors)))]
            children.append(mutate(parent, rng))
        state = {"generation": generation_index + generation + 1, "seed": seed,
                 "population": survivors + children, "best": best}
        if checkpoint_path:
            save_checkpoint(checkpoint_path, state)
        if time_budget_seconds and time.perf_counter() - started > time_budget_seconds:
            break
    return {"best": best, "state": state,
            "generations_run": state["generation"] - generation_index}


def _load_layout_arg(village_path: Path | None) -> dict:
    """Accept a ranked_rl vision layout JSON or a NathanNT examples/villages JSON."""
    if village_path is None:
        from ranked_rl.sim.gym_env import _default_layout
        return _default_layout()
    raw = json.loads(village_path.read_text(encoding="utf-8"))
    if "village" in raw and "layout" in raw["village"]:
        from ranked_rl.vision import id_adapter
        inner = raw["village"]
        table = id_adapter.resolve_all()
        gid_map = {rec["global_id"]: code for code, rec in table.items()
                   if rec["global_id"] is not None}
        objs = []
        for obj in inner["layout"].get("objects", []):
            gid = obj.get("data", {}).get("global_id") if isinstance(obj.get("data"), dict) else None
            enriched = dict(obj)
            enriched.setdefault("code", gid_map.get(gid, ""))
            objs.append(enriched)
        return {"objects": objs, "town_hall_level": inner.get("town_hall_level", 17)}
    return raw


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - CLI
    import argparse

    from ranked_rl.sim import engine_client
    from ranked_rl.sim.gym_env import _default_army

    parser = argparse.ArgumentParser(description="neuroevolution attack policy")
    parser.add_argument("command", choices=("train", "plan", "checkpoint"))
    parser.add_argument("--backend", choices=("mock", "native"), default="mock")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--village", type=Path, default=None,
                        help="optional layout or NathanNT village JSON")
    parser.add_argument("--generations", type=int, default=20)
    parser.add_argument("--population", type=int, default=8)
    parser.add_argument("--runs", type=int, default=4)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--checkpoint", type=Path,
                        default=paths.CHECKPOINTS / "neuro_checkpoint.json")
    args = parser.parse_args(argv)

    layout = _load_layout_arg(args.village)
    army = _default_army()
    if args.command == "train":
        backend = None
        if args.backend == "native":
            worker_cmd = (engine_client.windows_docker_worker_command()
                          if sys.platform == "win32" else None)
            backend = engine_client.NativeReplayPoolBackend(
                workers=args.workers, worker_command=worker_cmd)
        try:
            outcome = evolve(layout, army,
                             generations=args.generations, population=args.population,
                             runs_per_genome=args.runs, seed=args.seed,
                             checkpoint_path=args.checkpoint, backend=backend,
                             workers=args.workers if backend is not None else 1)
        finally:
            if backend is not None:
                backend.close()
        print(json.dumps({"backend": args.backend,
                          "workers": args.workers if backend is not None else 1,
                          "best_fitness": outcome["best"]["fitness"] if outcome["best"] else None,
                          "generations": outcome["generations_run"],
                          "weights": WEIGHT_COUNT}, indent=2))
    elif args.command == "checkpoint":
        state = load_checkpoint(args.checkpoint)
        print(json.dumps({"present": state is not None,
                          "generation": state["generation"] if state else None,
                          "population": len(state["population"]) if state else 0},
                         indent=2))
    else:
        state = load_checkpoint(args.checkpoint)
        if state is None or state.get("best") is None:
            print("no trained checkpoint yet — run `train` first")
            return 3
        from ranked_rl.brain import planner_search
        context = village_context(layout)
        plan = policy_plan(state["best"]["weights"],
                           planner_search._army_groups(army), context)
        print(json.dumps(plan, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
