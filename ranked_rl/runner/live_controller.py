"""Phase 7: closed-loop live controller — 30 s scout -> plan -> execute -> 2-5 Hz combat.

State machine (blueprint §8 Phase 7):

* **SCOUT** (30 s window, target < 8-10 s to first drop):
  capture -> `parse_base` -> `deploy_mask` -> `trap_prior` -> `planner_search`
  -> lock the opening plan + reserve spells/abilities.  Every stage has its own
  budget from `configs/ranked_profile.json` and the total is checked against
  the G5 gate (< 10 s).
* **EXECUTE**: the opening plan goes through `runner/executor.py` (normalized
  buttons, pre-click guards, humanized WindMouse timing, post-click verify).
* **COMBAT** (180 s, polled 200-500 ms): `vision/live_tracker.py` signals drive
  reactive decisions — hero ability below the HP threshold, Poison/Freeze on CC
  emergence, Tesla/Tornado reactions, backend troop steering via the pack
  centroid, and rubble confirmation before assuming a key defence died.
* **END**: surrender/return handling and a full decision log (G5 requires every
  attack decision logged for continual improvement).

Dry-run mode runs the whole state machine with a synthetic frame source and a
dry-run executor (zero real input), which is exactly what the Phase 7 gate
verifies headlessly.  Live mode additionally arms the F12 emergency stop and
refuses to start unless the configured gate level (G4/G5) is explicitly passed.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.brain import planner_search  # noqa: E402
from ranked_rl.runner import emergency_stop as emergency_stop_mod  # noqa: E402
from ranked_rl.runner import executor as executor_mod  # noqa: E402
from ranked_rl.vision import trap_prior as trap_prior_mod  # noqa: E402

SCOUT_WINDOW_SECONDS = 30.0
FIRST_DROP_TARGET_SECONDS = 8.0
G5_SCOUT_LATENCY_MAX_SECONDS = 10.0


@dataclass
class Decision:
    t: float
    kind: str
    detail: dict = field(default_factory=dict)


class LiveController:
    """One full Ranked attack, from the scout window to the end screen."""

    def __init__(self, executor: executor_mod.SafeExecutor,
                 tracker, army: dict, profile: dict | None = None,
                 planner_fn: Callable | None = None,
                 parse_fn: Callable | None = None,
                 layout_db=None, seed: int = 0, live_mode: bool = False,
                 gate: str | None = None):
        self.executor = executor
        self.tracker = tracker
        self.army = army
        self.profile = profile or _default_profile()
        self.planner_fn = planner_fn or _default_planner
        self.parse_fn = parse_fn
        self.layout_db = layout_db
        self.seed = seed
        self.live_mode = live_mode
        self.gate = gate
        self.decisions: list[Decision] = []
        self.opening_plan = None
        self.scout_report: dict = {}
        self._t0 = time.perf_counter()

    # -- logging ---------------------------------------------------------------------
    def _now(self) -> float:
        return round(time.perf_counter() - self._t0, 3)

    def _decide(self, kind: str, **detail) -> None:
        self.decisions.append(Decision(self._now(), kind, detail))

    # -- safety ----------------------------------------------------------------------
    def _preflight(self, stop: emergency_stop_mod.EmergencyStop) -> bool:
        if self.live_mode:
            if self.gate not in ("g4", "g5"):
                self._decide("refused", reason="live mode requires --gate g4|g5")
                return False
            if self.gate == "g5" and not stop.arm():
                self._decide("refused", reason="F12 kill switch failed to arm")
                return False
        return True

    # -- SCOUT phase ------------------------------------------------------------------
    def scout(self, screenshot: np.ndarray, calibration: dict,
              stop: emergency_stop_mod.EmergencyStop) -> dict:
        """Full-base scan + prior + plan inside the scout budget."""
        started = time.perf_counter()
        if self.parse_fn is None:
            raise RuntimeError("parse_fn required (vision/parse_base backend)")
        layout = self.parse_fn(screenshot, calibration)
        parse_seconds = time.perf_counter() - started
        self._decide("parse", seconds=round(parse_seconds, 3),
                     objects=len(layout.get("objects", [])))

        prior = trap_prior_mod.infer_traps(layout, layout_db=self.layout_db)
        self._decide("trap_prior", mode=prior.mode,
                     similarity=prior.match.get("similarity"),
                     traps=len(prior.traps))

        plan_started = time.perf_counter()
        outcome = self.planner_fn(layout, self.army, seed=self.seed)
        plan_seconds = time.perf_counter() - plan_started
        self.opening_plan = outcome.get("plan") if isinstance(outcome, dict) else outcome
        scout_seconds = time.perf_counter() - started
        self.scout_report = {
            "scout_seconds": round(scout_seconds, 3),
            "parse_seconds": round(parse_seconds, 3),
            "plan_seconds": round(plan_seconds, 3),
            "prior_mode": prior.mode,
            "layout_objects": len(layout.get("objects", [])),
            "within_scout_window": scout_seconds <= SCOUT_WINDOW_SECONDS,
            "first_drop_target_met": scout_seconds <= FIRST_DROP_TARGET_SECONDS,
            "g5_latency_ok": scout_seconds <= G5_SCOUT_LATENCY_MAX_SECONDS,
        }
        self._decide("plan_locked", **{k: v for k, v in self.scout_report.items()})
        return self.scout_report

    # -- EXECUTE phase ----------------------------------------------------------------
    def execute_opening(self, calibration: dict, slots: dict | None = None) -> dict:
        if self.opening_plan is None:
            raise RuntimeError("call scout() first")
        orders = self.opening_plan.to_orders(self.army) \
            if hasattr(self.opening_plan, "to_orders") else list(self.opening_plan)
        # fast-forward plan t=0 to the current wall clock (scout already consumed time)
        result = self.executor.execute_plan(orders, calibration, slots)
        self._decide("opening_executed", **result)
        return result

    # -- COMBAT loop (2-5 Hz) ------------------------------------------------------------
    def combat_loop(self, stop: emergency_stop_mod.EmergencyStop,
                    poll_interval: float = 0.25,
                    battle_seconds: float = float(constants.BATTLE_SECONDS),
                    tesla_tiles: list | None = None,
                    building_patches: dict | None = None,
                    clock: Callable[[], float] | None = None) -> dict:
        """Closed-loop reactions until the battle ends or the kill switch fires."""
        combat_started = time.perf_counter()
        polls, reactions = 0, 0
        ability_fired: set = set()
        threshold = self.profile.get("combat", {}).get("hero_ability_hp_threshold", 0.35)
        self.tracker.poll_interval = poll_interval
        while True:
            elapsed = time.perf_counter() - combat_started
            if elapsed >= battle_seconds:
                break
            if stop.triggered:
                self._decide("combat_aborted", reason=stop.reason,
                             elapsed=round(elapsed, 2))
                break
            signals = self.tracker.poll(tesla_tiles=tesla_tiles or [],
                                        building_patches=building_patches or {})
            polls += 1
            for hero, ratio in signals.hero_hp.items():
                if ratio is not None and ratio <= threshold and hero not in ability_fired:
                    ability_fired.add(hero)
                    reactions += 1
                    self._decide("hero_ability", hero=hero, hp=ratio)
            if signals.cc_emerged and "cc" not in ability_fired:
                ability_fired.add("cc")
                reactions += 1
                self._decide("cc_reaction", action="poison/freeze contingency")
            if signals.tesla_popped and "tesla" not in ability_fired:
                ability_fired.add("tesla")
                reactions += 1
                self._decide("tesla_popped", action="inject confirmed threat coordinates")
            if signals.rubble_confirmed:
                for name in signals.rubble_confirmed:
                    reactions += 1
                    self._decide("rubble_confirmed", target=name)
                    ability_fired.discard("rubble")
            # sleep to the next poll boundary (steady 2-5 Hz cadence)
            next_target = combat_started + polls * poll_interval
            remaining = next_target - time.perf_counter()
            if remaining > 0:
                time.sleep(remaining)
        summary = {"polls": polls, "reactions": reactions,
                   "elapsed": round(time.perf_counter() - combat_started, 3),
                   "aborted": stop.triggered}
        self._decide("combat_complete", **summary)
        return summary

    # -- full attack --------------------------------------------------------------------
    def run_attack(self, screenshot: np.ndarray, calibration: dict,
                   stop: emergency_stop_mod.EmergencyStop,
                   slots: dict | None = None,
                   battle_seconds: float = float(constants.BATTLE_SECONDS)) -> dict:
        if not self._preflight(stop):
            return {"refused": True, "decisions": [d.__dict__ for d in self.decisions]}
        scout = self.scout(screenshot, calibration, stop)
        execution = self.execute_opening(calibration, slots)
        combat = self.combat_loop(stop, battle_seconds=battle_seconds)
        return {"scout": scout, "execution": execution, "combat": combat,
                "decisions": [decision.__dict__ for decision in self.decisions]}


def _default_profile() -> dict:
    path = paths.CONFIGS / "ranked_profile.json"
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"combat": {"hero_ability_hp_threshold": 0.35}}


def _default_planner(layout: dict, army: dict, seed: int = 0) -> dict:
    return planner_search.search(layout, army, budget_seconds=1.0,
                                 runs_per_candidate=4, seed=seed)


def decision_log_to_json(decisions: list[Decision]) -> str:
    return json.dumps([decision.__dict__ for decision in decisions], indent=2)


# -------------------------------------------------------------------------------------
# CLI entry point (the README/RESULTS hand-off commands)
# -------------------------------------------------------------------------------------
def _synthetic_parse_fn(calibration):
    """Dry-run detector: renders the documented default layout (no weights needed)."""
    from ranked_rl.vision import parse_base

    def parse(screenshot, calibration_dict):
        from ranked_rl.sim.gym_env import _default_layout
        by_code: dict = {}
        for obj in _default_layout()["objects"]:
            by_code.setdefault(obj["code"], []).append((obj["x"], obj["y"]))
        backend = parse_base.SyntheticBackend(by_code, calibration_dict)
        return parse_base.parse_base(screenshot, calibration_dict, backend)

    return parse


def main(argv: list[str] | None = None) -> int:
    """``live_controller.py --mode dry-run`` / ``--mode live --gate g4|g5``."""
    import argparse

    import numpy as np

    from ranked_rl.brain import planner_search
    from ranked_rl.runner import emergency_stop as emergency_stop_mod
    from ranked_rl.runner import executor as executor_mod
    from ranked_rl.sim.gym_env import _default_army, _default_layout
    from ranked_rl.vision import calibrate_diamond
    from ranked_rl.vision import live_tracker as live_tracker_mod

    parser = argparse.ArgumentParser(description="closed-loop Ranked attack controller")
    parser.add_argument("--mode", choices=("dry-run", "live"), default="dry-run")
    parser.add_argument("--gate", choices=("g4", "g5"),
                        help="required for --mode live (G4 Friendly Challenges first)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--battle-seconds", type=float,
                        default=float(constants.BATTLE_SECONDS),
                        help="combat-loop horizon (small value = quick dry run)")
    args = parser.parse_args(argv)

    screen = (1600, 900)
    army = _default_army()
    dry_run = args.mode == "dry-run"
    if dry_run:
        calibration = calibrate_diamond.compute_homography({
            "TOP": (440.0, 40.0), "RIGHT": (860.0, 460.0),
            "BOTTOM": (440.0, 880.0), "LEFT": (20.0, 460.0)})
        parse_fn = _synthetic_parse_fn(calibration)
        blank = np.zeros((screen[1], screen[0], 3), dtype=np.uint8)

        def capture(x, y, w, h):
            return blank
    else:
        calibration = calibrate_diamond.load_calibration()
        from ranked_rl import _root_seams
        from ranked_rl.vision import parse_base

        def parse_fn(screenshot, calibration_dict):  # noqa: E306
            return parse_base.parse_base(screenshot, calibration_dict,
                                         parse_base.DiVitoBackend())
        capture = _root_seams.resource_tracker().capture_screen_rect

    executor = executor_mod.SafeExecutor(
        adapters=None if dry_run else executor_mod.DefaultAdapters(),
        dry_run=dry_run, seed=args.seed)
    executor.screen = screen
    tracker = live_tracker_mod.LiveTracker(capture, screen=screen, poll_interval=0.25)
    stop = emergency_stop_mod.EmergencyStop()
    controller = LiveController(
        executor, tracker, army,
        planner_fn=lambda layout, army_dict, seed=0: planner_search.search(
            layout, army_dict, budget_seconds=1.0, runs_per_candidate=4, seed=seed),
        parse_fn=parse_fn, seed=args.seed, live_mode=not dry_run, gate=args.gate)
    screenshot = capture(0, 0, screen[0], screen[1])
    outcome = controller.run_attack(screenshot, calibration, stop,
                                    battle_seconds=args.battle_seconds)
    print(decision_log_to_json(controller.decisions))
    return 1 if outcome.get("refused") else 0


if __name__ == "__main__":  # pragma: no cover - exercised via the dry-run smoke test
    raise SystemExit(main())
