#!/usr/bin/env python3
"""10-12 hour $0 overnight curriculum trainer (native libg.so on CPU).

Rotates all 15 real public bases (TH7-TH19) from NathanNT examples/villages/
across all 8 exact D4 dihedral orientations (= 120 legal layouts), scales real
APK 19.32.4 defense/trap levels by Town Hall cap, uses the player's locked army
from configs/locked_army.json (4 legal heroes), and advances across 4 stages:

  Stage 1 ( 0-15% time): warmup         TH14-16, scale=0.75, mod=none
  Stage 2 (15-45% time): challenge      TH16-18, scale=0.95, mod=none
  Stage 3 (45-80% time): hard_max       TH17-19, scale=1.00, mod=none
  Stage 4 (80-100% time): ranked_extreme TH17-19, scale=1.00, cycling APK modifiers

Everything resumes atomically from ranked_rl/brain/checkpoints/overnight_*.json
and logs every generation to ranked_rl/logs/overnight_metrics.jsonl.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.brain import neuro_policy, planner_search, v2_strategy  # noqa: E402
from ranked_rl.sim import engine_client, modifiers, robust_eval  # noqa: E402
from ranked_rl.vision import id_adapter  # noqa: E402

# Cap wall-clock credit per generation so laptop sleep never skips curriculum stages.
MAX_GEN_DT_SECONDS = 60.0


@dataclass(frozen=True)
class Stage:
    index: int
    name: str
    end_frac: float
    th_min: int
    th_max: int
    defense_scale: float
    runs_per_base: int
    modifier_cycle: Tuple[Optional[str], ...]


STAGES: Tuple[Stage, ...] = (
    Stage(1, "warmup", 0.15, 14, 16, 0.75, 2, (None,)),
    Stage(2, "challenge", 0.45, 16, 18, 0.95, 2, (None,)),
    Stage(3, "hard_max", 0.80, 17, 19, 1.00, 3, (None,)),
    Stage(4, "ranked_extreme", 1.00, 17, 19, 1.00, 3,
          ("legend_three", "legend_two", "legend_one", "hard_mode")),
)


def stage_for_progress(elapsed_seconds: float, total_seconds: float) -> Stage:
    frac = min(1.0, max(0.0, elapsed_seconds / max(1.0, total_seconds)))
    for stage in STAGES:
        if frac < stage.end_frac:
            return stage
    return STAGES[-1]


# -------------------------------------------------------------------------------------
# Real APK building/trap sizes & TH-capped max level indices
# -------------------------------------------------------------------------------------
def load_apk_building_meta(game_db_dir: Path | None = None) -> Dict[int, dict]:
    """Read real (width, height) and per-row TownHallLevel caps from APK tables."""
    db_root = Path(game_db_dir) if game_db_dir else paths.GAME_DATABASE
    meta: Dict[int, dict] = {}
    for folder in ("buildings", "traps"):
        subdir = db_root / folder
        if not subdir.is_dir():
            continue
        for fpath in subdir.glob("*.json"):
            try:
                entity = json.loads(fpath.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            gid = entity.get("identity", {}).get("global_id")
            rows = entity.get("rows", [])
            if not isinstance(gid, int) or not rows:
                continue
            first = rows[0].get("parsed_scalar_fields", {})
            w = int(first.get("Width") or 1)
            h = int(first.get("Height") or w)
            th_reqs: List[int] = []
            last_th = 1
            for row in rows:
                th_val = row.get("parsed_scalar_fields", {}).get("TownHallLevel")
                if isinstance(th_val, int) and th_val > 0:
                    last_th = th_val
                th_reqs.append(last_th)
            meta[gid] = {"w": max(1, w), "h": max(1, h), "th_reqs": th_reqs,
                         "table": folder}
    return meta


def level_index_for_th(gid: int, th_level: int, scale: float,
                       apk_meta: Dict[int, dict]) -> int:
    """Highest legal 0-based level index for (gid, th_level), scaled by tier."""
    if gid == 1_000_001:  # Town Hall itself matches the layout's TH level
        return max(0, th_level - 1)
    entry = apk_meta.get(gid)
    if not entry:
        return 0
    th_reqs = entry["th_reqs"]
    max_idx = 0
    for idx, req_th in enumerate(th_reqs):
        if req_th <= th_level:
            max_idx = idx
    return max(0, min(max_idx, int(round(max_idx * max(0.0, min(1.0, scale))))))


# -------------------------------------------------------------------------------------
# Exact D4 symmetry (8 legal orientations per base -> 15 bases = 120 layouts)
# -------------------------------------------------------------------------------------
def transform_point_footprint(x: int, y: int, w: int, h: int, orient: int,
                              board: int = constants.BATTLE_MAP) -> Tuple[int, int]:
    """Apply dihedral orientation (0..7: rot90 * 0..3, optional X flip)."""
    rot = orient & 3
    flip = bool(orient & 4)
    cx, cy, cw, ch = x, y, w, h
    if flip:
        cx = board - cw - cx
    for _ in range(rot):
        cx, cy = board - ch - cy, cx
        cw, ch = ch, cw
    cx = max(0, min(board - cw, cx))
    cy = max(0, min(board - ch, cy))
    return cx, cy


def prepare_layout(raw_layout: dict, *, orient: int, defense_scale: float,
                   apk_meta: Dict[int, dict]) -> dict:
    """Return a D4-transformed, TH-capped, defense-scaled layout copy."""
    th_level = int(raw_layout.get("town_hall_level", 17))
    out_objs = []
    for obj in raw_layout.get("objects", []):
        o = dict(obj)
        gid = o["data"]["global_id"] if isinstance(o.get("data"), dict) else None
        if isinstance(gid, int):
            dims = apk_meta.get(gid, {"w": 1, "h": 1})
            ox, oy = transform_point_footprint(
                int(o["x"]), int(o["y"]), dims["w"], dims["h"], orient)
            o["x"], o["y"] = ox, oy
            o["level_index"] = level_index_for_th(gid, th_level, defense_scale, apk_meta)
        else:
            ox, oy = transform_point_footprint(
                int(o["x"]), int(o["y"]), 1, 1, orient, board=constants.VISION_GRID)
            o["x"], o["y"] = ox, oy
        out_objs.append(o)
    return {"objects": out_objs, "town_hall_level": th_level}


def load_village_pool(villages_dir: Path | None = None,
                      extra_dir: Path | None = None) -> List[dict]:
    """Load NathanNT example villages plus optional gitignored extra_layouts/."""
    vdir = Path(villages_dir) if villages_dir else (paths.NATHANNT_DIR / "examples" / "villages")
    villages: List[dict] = []
    seen_ids = set()
    if vdir.is_dir():
        table = id_adapter.resolve_all()
        gid_map = {rec["global_id"]: code for code, rec in table.items()
                   if rec["global_id"] is not None}
        for fpath in sorted(vdir.glob("th*.json")):
            raw = json.loads(fpath.read_text(encoding="utf-8"))
            inner = raw.get("village")
            if not inner or "layout" not in inner:
                continue
            objs = []
            for obj in inner["layout"].get("objects", []):
                gid = obj.get("data", {}).get("global_id") if isinstance(obj.get("data"), dict) else None
                enriched = dict(obj)
                enriched.setdefault("code", gid_map.get(gid, ""))
                objs.append(enriched)
            villages.append({
                "id": fpath.stem,
                "town_hall_level": int(inner.get("town_hall_level", 17)),
                "objects": objs,
            })
            seen_ids.add(fpath.stem)
    # Include extra imported TH16-TH17 layouts only when using default pool (keeps tests isolated).
    edir = Path(extra_dir) if extra_dir else (paths.DATA / "extra_layouts" if villages_dir is None else None)
    if edir is not None and edir.is_dir():
        for fpath in sorted(edir.glob("*.json")):
            try:
                raw = json.loads(fpath.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            lid = str(raw.get("id") or fpath.stem)
            objs = raw.get("objects")
            if lid in seen_ids or not isinstance(objs, list) or len(objs) < 50:
                continue
            villages.append({
                "id": lid,
                "town_hall_level": int(raw.get("town_hall_level", 17)),
                "objects": objs,
            })
            seen_ids.add(lid)
    return villages


def load_training_army(army_path: Path | None = None, *, include_loadout: bool = False) -> dict:
    """Load locked_army.json, capped to 4 legal attacking heroes."""
    path = Path(army_path) if army_path else (paths.CONFIGS / "locked_army.json")
    if not path.is_file():
        from ranked_rl.sim.gym_env import _default_army
        army = _default_army()
    else:
        army = copy.deepcopy(json.loads(path.read_text(encoding="utf-8")))
    if len(army.get("heroes", [])) > 4:
        army["heroes"] = army["heroes"][:4]
    if include_loadout:
        army = v2_strategy.attach_player_loadout(army)
    return army


# -------------------------------------------------------------------------------------
# Atomic state / metrics persistence
# -------------------------------------------------------------------------------------
def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _load_state(state_path: Path) -> dict:
    if state_path.is_file():
        try:
            return json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {"elapsed_seconds": 0.0, "generation": 0, "battles_total": 0,
            "best_by_stage": {}}


def _make_backend(backend_name: str, workers: int):
    if backend_name == "mock":
        return None
    worker_cmd = (engine_client.windows_docker_worker_command()
                  if sys.platform == "win32" else None)
    return engine_client.NativeReplayPoolBackend(workers=workers, worker_command=worker_cmd)


def build_fixed_val_batch(villages: List[dict], stage: Stage,
                          apk_meta: Dict[int, dict]) -> List[Tuple[dict, dict, Optional[dict], int, int, int]]:
    """Deterministic stratified validation suite (eliminates lucky-base noise)."""
    candidates = [v for v in villages if stage.th_min <= v["town_hall_level"] <= stage.th_max] or villages
    orients = (0, 3) if len(candidates) <= 6 else (0,)
    val_batch: List[Tuple[dict, dict, Optional[dict], int, int, int]] = []
    idx = 0
    for v in candidates:
        for orient in orients:
            layout = prepare_layout(v, orient=orient, defense_scale=stage.defense_scale,
                                    apk_meta=apk_meta)
            context = neuro_policy.village_context(layout, v["town_hall_level"])
            mod_name = stage.modifier_cycle[idx % len(stage.modifier_cycle)]
            mod_profile = (modifiers.load_profile(mod_name)
                           if (mod_name is not None and modifiers.available()) else None)
            val_batch.append((layout, context, mod_profile, 1, 1001 + idx, v["town_hall_level"]))
            idx += 1
    return val_batch


def _score_genome_batch(genome: np.ndarray, groups: list, army: dict,
                        batch: List[Tuple[dict, dict, Optional[dict], int, int, int]],
                        engine: str = "neuro") -> Tuple[float, float, float, float]:
    p10s, means, s2s, s3s = [], [], [], []
    for layout, context, mod_profile, runs, trial_seed, th_level in batch:
        if engine == "v2":
            doc = v2_strategy.make_document(genome, layout, army, context=context,
                                            town_hall_level=th_level)
            result = robust_eval.evaluate(doc, backend=CURRENT_BACKEND["ref"], runs=runs,
                                          seed=trial_seed, modifier_profile=mod_profile)
        else:
            plan = planner_search.Plan(entries=neuro_policy.policy_plan(genome, groups, context))
            result = planner_search.score_plan(
                layout, army, plan, runs=runs, seed=trial_seed,
                backend=CURRENT_BACKEND["ref"], modifier_profile=mod_profile)
        p10s.append(result.p10_destruction)
        means.append(result.mean_destruction)
        s2s.append(result.rate_2star)
        s3s.append(result.rate_3star)
    return float(np.mean(p10s)), float(np.mean(means)), float(np.mean(s2s)), float(np.mean(s3s))


# Module-level holder updated cleanly before each generation's worker fan-out
CURRENT_BACKEND: dict = {"ref": None}


def run_training(args: argparse.Namespace) -> int:
    engine = getattr(args, "engine", "neuro")
    is_v2 = engine == "v2"
    total_seconds = float(args.hours) * 3600.0
    ckpt_dir = Path(args.checkpoint_dir)
    ckpt_path = ckpt_dir / ("overnight_v2.json" if is_v2 else "overnight_neuro.json")
    best_export_path = ckpt_dir / "v2_best.json"
    state_path = ckpt_dir / ("overnight_v2_state.json" if is_v2 else "overnight_state.json")
    default_metrics = paths.LOGS / ("overnight_v2_metrics.jsonl" if is_v2 else "overnight_metrics.jsonl")
    metrics_path = Path(args.metrics_log) if args.metrics_log else default_metrics
    metrics_path.parent.mkdir(parents=True, exist_ok=True)

    apk_meta = load_apk_building_meta()
    villages = load_village_pool(args.villages_dir)
    if not villages:
        if args.backend == "native":
            raise SystemExit("BLOCKED: no village JSONs found under external/clash-battle-engine/examples/villages/")
        from ranked_rl.sim.gym_env import _default_layout
        villages = [{"id": "mock_default", "town_hall_level": 17,
                     "objects": _default_layout()["objects"]}]
    army = load_training_army(args.army, include_loadout=is_v2)
    groups = planner_search._army_groups(army)

    state_meta = _load_state(state_path)
    # Never inherit old progress/best scores when gene dimensionality changed (e.g. RR 33 -> Thrower 38).
    if is_v2 and state_meta.get("generation", 0) > 0 and state_meta.get("gene_count") != v2_strategy.GENE_COUNT:
        print(f"[overnight] gene_count changed ({state_meta.get('gene_count')} -> {v2_strategy.GENE_COUNT}); starting fresh state.", flush=True)
        state_meta = {"elapsed_seconds": 0.0, "generation": 0, "battles_total": 0, "best_by_stage": {}}
    total_elapsed = float(state_meta.get("elapsed_seconds", 0.0))
    generation = int(state_meta.get("generation", 0))
    battles_total = int(state_meta.get("battles_total", 0))
    best_by_stage: dict = dict(state_meta.get("best_by_stage", {}))

    start_stage = max(1, min(len(STAGES), int(getattr(args, "start_stage", 1))))
    if generation == 0 and total_elapsed == 0.0 and start_stage > 1:
        total_elapsed = STAGES[start_stage - 2].end_frac * total_seconds
        print(f"[overnight] --start-stage {start_stage} ({STAGES[start_stage - 1].name}): "
              f"starting at {total_elapsed/3600:.2f}h ({(total_seconds - total_elapsed)/3600:.2f}h active left).", flush=True)

    rng = np.random.default_rng(args.seed + generation)
    ckpt = v2_strategy.load_checkpoint(ckpt_path) if is_v2 else neuro_policy.load_checkpoint(ckpt_path)
    if ckpt is not None and is_v2 and (not ckpt["population"] or len(ckpt["population"][0]) != v2_strategy.GENE_COUNT):
        ckpt = None
    if ckpt is None:
        if is_v2:
            # Seed generation 0 with the coordinated default + mutated/random explorers.
            population = [v2_strategy.default_genome()]
            for i in range(1, args.population):
                population.append(v2_strategy.mutate(population[0], rng, sigma=0.18)
                                  if i % 2 == 1 else v2_strategy.random_genome(rng))
        else:
            population = [neuro_policy.random_weights(rng) for _ in range(args.population)]
        best_global = None
    else:
        population = ckpt["population"]
        while len(population) < args.population:
            parent = population[int(rng.integers(0, len(population)))]
            population.append(v2_strategy.mutate(parent, rng) if is_v2
                              else neuro_policy.mutate(parent, rng))
        population = population[:args.population]
        best_global = ckpt.get("best")

    keep = max(2, args.population // 4 if is_v2 else args.population // 5)
    gens_this_run = 0
    consecutive_errors = 0
    cached_val_stage: Optional[str] = None
    val_batch: List[Tuple[dict, dict, Optional[dict], int, int, int]] = []
    incumbent_val_score: Optional[float] = None
    backend = _make_backend(args.backend, args.workers)
    CURRENT_BACKEND["ref"] = backend

    print(f"[overnight] engine={engine} backend={args.backend} workers={args.workers} hours={args.hours} "
          f"villages={len(villages)} pop={args.population} bases/gen={args.bases_per_gen} "
          f"resuming_at_h={total_elapsed/3600:.2f} gen={generation}", flush=True)

    try:
        while True:
            if total_elapsed >= total_seconds:
                print(f"[overnight] reached target {args.hours}h ({total_elapsed/3600:.2f}h active). Done.", flush=True)
                break
            if args.max_generations and gens_this_run >= args.max_generations:
                print(f"[overnight] reached --max-generations {args.max_generations}. Done.", flush=True)
                break

            stage = stage_for_progress(total_elapsed, total_seconds)
            if cached_val_stage != stage.name:
                val_batch = build_fixed_val_batch(villages, stage, apk_meta)
                cached_val_stage = stage.name
                incumbent_val_score = None

            pool_candidates = [v for v in villages if stage.th_min <= v["town_hall_level"] <= stage.th_max]
            if not pool_candidates:
                pool_candidates = villages

            batch: List[Tuple[dict, dict, Optional[dict], int, int, int]] = []
            batch_ids: List[str] = []
            for _ in range(args.bases_per_gen):
                v = pool_candidates[int(rng.integers(0, len(pool_candidates)))]
                orient = int(rng.integers(0, 8))
                layout = prepare_layout(v, orient=orient, defense_scale=stage.defense_scale,
                                        apk_meta=apk_meta)
                context = neuro_policy.village_context(layout, v["town_hall_level"])
                mod_name = stage.modifier_cycle[int(rng.integers(0, len(stage.modifier_cycle)))]
                mod_profile = None
                if mod_name is not None and modifiers.available():
                    mod_profile = modifiers.load_profile(mod_name)
                trial_seed = int(rng.integers(0, 2**31))
                batch.append((layout, context, mod_profile, stage.runs_per_base, trial_seed, v["town_hall_level"]))
                batch_ids.append(f"{v['id']}@o{orient}" + (f":{mod_name}" if mod_name else ""))

            gen_t0 = time.perf_counter()
            try:
                if args.workers > 1 and backend is not None:
                    with ThreadPoolExecutor(max_workers=args.workers) as executor:
                        scored = list(executor.map(
                            lambda g: (*_score_genome_batch(g, groups, army, batch, engine=engine), g),
                            population))
                else:
                    scored = [(*_score_genome_batch(g, groups, army, batch, engine=engine), g)
                              for g in population]
                consecutive_errors = 0
            except (engine_client.NativeRuntimeBlocked, OSError, RuntimeError) as error:
                consecutive_errors += 1
                print(f"[overnight][warn] transient error #{consecutive_errors}: {error}", flush=True)
                if backend is not None:
                    backend.close()
                if consecutive_errors >= 10:
                    raise SystemExit(f"[overnight] aborting after {consecutive_errors} consecutive errors")
                time.sleep(5)
                backend = _make_backend(args.backend, args.workers)
                CURRENT_BACKEND["ref"] = backend
                continue

            raw_gen_dt = max(1e-6, time.perf_counter() - gen_t0)
            # Sleep-proof active compute time: laptop suspend never burns budget or skips stages.
            total_elapsed += min(raw_gen_dt, MAX_GEN_DT_SECONDS)
            gen_dt = raw_gen_dt

            # Score by mean destruction first (smoother gradient), breaking ties on p10.
            scored.sort(key=lambda item: (-(item[1] if is_v2 else item[0]), -item[0]))
            top_p10, top_mean, top_s2, top_s3, top_genome = scored[0]
            gen_battles = len(population) * args.bases_per_gen * stage.runs_per_base
            battles_total += gen_battles
            generation += 1
            gens_this_run += 1

            # Fixed-suite validation gate so lucky random bases never fake a new best.
            val_promoted = False
            val_score = best_by_stage.get(stage.name, -1.0)
            if incumbent_val_score is None and best_global is not None:
                ig = best_global["genome"] if is_v2 else best_global["weights"]
                _, imean, _, _ = _score_genome_batch(ig, groups, army, val_batch, engine=engine)
                incumbent_val_score = imean
                battles_total += len(val_batch)
            val_check_every = 1 if (gens_this_run <= 3 or generation % 3 == 0) else 0
            if val_check_every or incumbent_val_score is None:
                vp10, vmean, vs2, vs3 = _score_genome_batch(top_genome, groups, army, val_batch, engine=engine)
                battles_total += len(val_batch)
                val_score = vmean
                if incumbent_val_score is None or vmean > incumbent_val_score:
                    incumbent_val_score = vmean
                    val_promoted = True
                    best_by_stage[stage.name] = round(vmean, 4)
                    if is_v2:
                        best_global = {"genome": top_genome, "fitness": vmean, "mean": vmean,
                                       "p10": vp10, "rate_2star": vs2, "rate_3star": vs3}
                        stage_ckpt = ckpt_dir / f"overnight_v2_best_stage{stage.index}_{stage.name}.json"
                        state_out = {"generation": generation, "seed": args.seed,
                                     "population": [top_genome], "best": best_global}
                        v2_strategy.save_checkpoint(stage_ckpt, state_out)
                        v2_strategy.save_checkpoint(best_export_path, state_out)
                    else:
                        best_global = {"weights": top_genome, "fitness": vmean, "p10": vp10}
                        neuro_policy.save_checkpoint(
                            ckpt_dir / f"overnight_best_stage{stage.index}_{stage.name}.json",
                            {"generation": generation, "seed": args.seed, "population": [top_genome],
                             "best": best_global})

            # mu+lambda reproduction with gentle sigma decay in later stages
            if is_v2:
                sigma = 0.16 if stage.index <= 2 else (0.11 if stage.index == 3 else 0.08)
                survivors = [item[4] for item in scored[:keep]]
                children = []
                while len(survivors) + len(children) < args.population:
                    p1 = survivors[int(rng.integers(0, len(survivors)))]
                    if len(survivors) >= 2 and rng.random() < 0.5:
                        p2 = survivors[int(rng.integers(0, len(survivors)))]
                        parent = v2_strategy.crossover(p1, p2, rng)
                    else:
                        parent = p1
                    children.append(v2_strategy.mutate(parent, rng, sigma=sigma))
                population = survivors + children
                v2_strategy.save_checkpoint(
                    ckpt_path, {"generation": generation, "seed": args.seed,
                                "population": population, "best": best_global})
            else:
                sigma = 0.08 if stage.index <= 2 else (0.06 if stage.index == 3 else 0.04)
                survivors = [item[4] for item in scored[:keep]]
                children = []
                while len(survivors) + len(children) < args.population:
                    parent = survivors[int(rng.integers(0, len(survivors)))]
                    children.append(neuro_policy.mutate(parent, rng, sigma=sigma))
                population = survivors + children
                neuro_policy.save_checkpoint(
                    ckpt_path, {"generation": generation, "seed": args.seed,
                                "population": population, "best": best_global})

            _write_json_atomic(state_path, {
                "engine": engine,
                "gene_count": v2_strategy.GENE_COUNT if is_v2 else neuro_policy.WEIGHT_COUNT,
                "elapsed_seconds": round(total_elapsed, 2),
                "generation": generation,
                "battles_total": battles_total,
                "best_by_stage": best_by_stage,
                "last_stage": stage.name,
                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            })
            row = {
                "t": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "engine": engine,
                "gen": generation, "stage": stage.name, "elapsed_h": round(total_elapsed / 3600, 3),
                "target_h": args.hours, "bases": batch_ids,
                "top_p10": round(top_p10, 2), "top_mean": round(top_mean, 2),
                "top_2star": round(top_s2, 3), "top_3star": round(top_s3, 3),
                "val_mean": round(val_score, 2), "val_promoted": val_promoted,
                "stage_best_val": round(best_by_stage.get(stage.name, 0.0), 2),
                "gen_s": round(gen_dt, 2), "bps": round(gen_battles / gen_dt, 2),
                "battles_total": battles_total,
            }
            with metrics_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
            tag = " *NEW*" if val_promoted else ""
            print(f"[gen {generation:4d} | {stage.name:<14} | {total_elapsed/3600:5.2f}h/{args.hours:.1f}h] "
                  f"mean={top_mean:5.1f} p10={top_p10:5.1f} 2*={top_s2:.2f} 3*={top_s3:.2f} "
                  f"val_best={best_by_stage.get(stage.name, 0.0):5.1f}{tag} "
                  f"bps={gen_battles/gen_dt:4.1f} total={battles_total} bases={','.join(batch_ids)}", flush=True)
    finally:
        if backend is not None:
            backend.close()
        CURRENT_BACKEND["ref"] = None
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("v2", "neuro"), default="v2",
                        help="v2=38-gene coordinated+spells+gear+pets (default), neuro=legacy 12,965-weight")
    parser.add_argument("--start-stage", type=int, choices=(1, 2, 3, 4), default=1,
                        help="skip already-solved stages on a fresh run (2=challenge TH16-18)")
    parser.add_argument("--backend", choices=("native", "mock"), default="native")
    parser.add_argument("--hours", type=float, default=10.5,
                        help="minimum active compute training duration (hours, sleep-proof)")
    parser.add_argument("--workers", type=int, default=4,
                        help="parallel libg.so Docker workers (4 = i5-1235U sweet spot)")
    parser.add_argument("--population", type=int, default=16)
    parser.add_argument("--bases-per-gen", type=int, default=2)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-generations", type=int, default=0,
                        help="optional cap for smoke tests (0 = run full --hours)")
    parser.add_argument("--villages-dir", type=Path, default=None)
    parser.add_argument("--army", type=Path, default=None)
    parser.add_argument("--checkpoint-dir", type=Path, default=paths.CHECKPOINTS)
    parser.add_argument("--metrics-log", type=Path, default=None)
    return run_training(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
