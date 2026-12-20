"""Phase 4: robust `p10` evaluation — Python port of DiVitoTommaso `sim/robust.js`.

The same plan is replayed many times varying **only what the attacker cannot
know**, exactly like `robust.js`:

* the defending Clan Castle composition (cycling the 10 meta presets, empty
  included) from `vision/trap_prior.CC_PRESETS`;
* every defence's wake delay before its first shot
  (``existing ? base + (rand-0.5)*0.8 : rand*1.2`` seconds);
* hidden trap positions sampled from `vision/trap_prior.py`;
* drop coordinates (+/- 1 tile) and command timing (+/- 0.2 s ≈ 12 ticks).

The prudent score of a plan is the **10th percentile of destruction** ("nine
times out of ten it goes at least this well") — plus mean destruction,
2-star and 3-star rates and per-run detail for offline benchmarks.

The random stream is the robust.js LCG generator (``(seed * 1103515245 +
12345) % 2147483648``), so scenario draws are reproducible across machines.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants  # noqa: E402
from ranked_rl.constants import (DROP_JITTER_TILES, ROBUST_RUNS_LIVE,  # noqa: E402
                                 ROBUST_RUNS_OFFLINE, ROBUST_SEED,
                                 TIMING_JITTER_SECONDS, percentile)
from ranked_rl.sim import engine_client  # noqa: E402
from ranked_rl.sim.engine_client import MockEngine, RobustScenario  # noqa: E402
from ranked_rl.vision import trap_prior  # noqa: E402


def lcg_generator(seed: int) -> Callable[[], float]:
    """robust.js `generator`: LCG in [0, 1).  Deterministic across platforms."""
    state = seed

    def draw() -> float:
        nonlocal state
        state = (state * 1_103_515_245 + 12_345) % 2_147_483_648
        return state / 2_147_483_648

    return draw


@dataclass
class RobustResult:
    runs: int
    mean_destruction: float
    p10_destruction: float            # primary score (robust.js percentile)
    p50_destruction: float
    rate_1star: float
    rate_2star: float
    rate_3star: float
    per_run: list = field(default_factory=list)
    castles_used: int = 0
    trap_prior_mode: str = ""
    backend: str = "mock"
    disclaimer: str = engine_client.MOCK_STATS_DISCLAIMER


def sample_wake_delays(draw: Callable[[], float],
                       base: dict | None = None) -> dict:
    """Per-defence wake delay: robust.js ``HYPOTHESIS.wakeDelay`` sampling."""
    wake: dict = {}
    for code in constants.WAKE_JITTER_CODES:
        saved = (base or {}).get(code, 0)
        wake[code] = (saved + (draw() - 0.5) * 0.8) if saved else draw() * 1.2
    return wake


def evaluate(document: dict, backend=None, *, runs: int = ROBUST_RUNS_OFFLINE,
             seed: int = ROBUST_SEED, castles: Sequence | None = None,
             trap_sampler: Callable[[object, Callable], list] | None = None,
             base_wake: dict | None = None,
             modifier_profile: dict | None = None) -> RobustResult:
    """Robust evaluation of one battle document (plan) across ``runs`` scenarios.

    ``trap_sampler(layout_context, draw) -> traps`` defaults to sampling the
    gap-heuristic prior with the eval's own rng draws (deterministic per seed).
    """
    backend = backend or MockEngine()
    draw = lcg_generator(seed)
    castles = castles if castles is not None else \
        [list(composition) for _, composition in trap_prior.CC_PRESETS]

    # Prepare the trap prior once (layout-level, like villageContext in neuro.js).
    layout = document.get("layout", {})
    prior = trap_prior.infer_traps(layout)
    prior_traps = prior.traps
    prior_mode = prior.mode

    def default_trap_sampler(_context, rng_draw: Callable) -> list:
        """Sample hidden traps from the prior with scenario-level rng."""
        if not prior_traps:
            return []
        keep = []
        for trap in prior_traps:
            if rng_draw() < 0.7:   # each prior trap appears in ~70% of scenarios
                keep.append(dict(trap))
        return keep or [dict(prior_traps[0])]

    trap_sampler = trap_sampler or default_trap_sampler

    per_run: list = []
    for index in range(runs):
        scenario = RobustScenario(
            castle=list(castles[index % len(castles)]),
            traps=trap_sampler(prior, draw),
            wake_delay=sample_wake_delays(draw, base_wake),
            drop_jitter_tiles=DROP_JITTER_TILES,
            timing_jitter_seconds=TIMING_JITTER_SECONDS,
            rng_seed=int(draw() * 2**31),
        )
        result = backend.simulate(document, scenario, modifier_profile)
        per_run.append({"stars": result.stars, "destruction": result.destruction,
                        "end_tick": result.end_tick})

    destructions = [run["destruction"] for run in per_run]
    stars = [run["stars"] for run in per_run]
    return RobustResult(
        runs=runs,
        mean_destruction=round(sum(destructions) / len(destructions), 4),
        p10_destruction=round(percentile(destructions, 0.10), 4),
        p50_destruction=round(percentile(destructions, 0.50), 4),
        rate_1star=round(sum(1 for s in stars if s >= 1) / len(stars), 4),
        rate_2star=round(sum(1 for s in stars if s >= 2) / len(stars), 4),
        rate_3star=round(sum(1 for s in stars if s >= 3) / len(stars), 4),
        per_run=per_run,
        castles_used=min(runs, len(castles)),
        trap_prior_mode=prior_mode,
        backend=getattr(backend, "name", "mock"),
        disclaimer=engine_client.MOCK_STATS_DISCLAIMER
        if getattr(backend, "name", "mock") == "mock" else "native libg.so (19.32.4)",
    )


def evaluate_live(document: dict, backend=None, runs: int = ROBUST_RUNS_LIVE,
                  seed: int = ROBUST_SEED, **kwargs) -> RobustResult:
    """Scout-window budget variant: 16-32 runs (default 24)."""
    if not 16 <= runs <= 32:
        runs = max(16, min(32, runs))
    return evaluate(document, backend, runs=runs, seed=seed, **kwargs)


def score(result: RobustResult) -> float:
    """Primary robust score for planner search: the p10 destruction."""
    return result.p10_destruction


if __name__ == "__main__":  # pragma: no cover - diagnostics CLI
    import argparse
    import json

    parser = argparse.ArgumentParser(description="robust p10 evaluation")
    parser.add_argument("--document", type=Path, required=True, help="battle document JSON")
    parser.add_argument("--runs", type=int, default=ROBUST_RUNS_OFFLINE)
    args = parser.parse_args()
    document = json.loads(args.document.read_text(encoding="utf-8"))
    print(json.dumps(evaluate(document, runs=args.runs).__dict__, indent=2)[:2000])
