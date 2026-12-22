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
                 gate: str | None = None, auto_recalibrate: bool = False):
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
        self.auto_recalibrate = auto_recalibrate
        self.decisions: list[Decision] = []
        self.opening_plan = None
        self.active_calibration: dict | None = None
        self.last_layout: dict | None = None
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
            if self.gate == "g4":
                stop.arm()  # best-effort F12 on G4; focus guard remains active
        return True

    # -- SCOUT phase ------------------------------------------------------------------
    def scout(self, screenshot: np.ndarray, calibration: dict,
              stop: emergency_stop_mod.EmergencyStop) -> dict:
        """Full-base scan + prior + plan inside the scout budget."""
        started = time.perf_counter()
        if self.parse_fn is None:
            raise RuntimeError("parse_fn required (vision/parse_base backend)")
        cal_mode = "static"
        if self.auto_recalibrate:
            from ranked_rl.vision import calibrate_diamond
            cal_w, cal_h = (calibration.get("meta") or {}).get("screen", (1600, 900))
            probe = screenshot
            if screenshot.shape[1] != cal_w or screenshot.shape[0] != cal_h:
                import cv2
                probe = cv2.resize(screenshot, (int(cal_w), int(cal_h)))
            auto_cal = calibrate_diamond.auto_calibrate_diamond(probe)
            if auto_cal is not None:
                calibration = auto_cal
                cal_mode = "auto_red_line"
            else:
                cal_mode = "fallback_static"
            self._decide("calibration", mode=cal_mode,
                         corners=calibration.get("corners"),
                         span_x=(calibration.get("meta") or {}).get("span_x"))
        self.active_calibration = calibration
        layout = self.parse_fn(screenshot, calibration)
        self.last_layout = layout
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
            "calibration_mode": cal_mode,
            "layout_objects": len(layout.get("objects", [])),
            "within_scout_window": scout_seconds <= SCOUT_WINDOW_SECONDS,
            "first_drop_target_met": scout_seconds <= FIRST_DROP_TARGET_SECONDS,
            "g5_latency_ok": scout_seconds <= G5_SCOUT_LATENCY_MAX_SECONDS,
        }
        self._decide("plan_locked", **{k: v for k, v in self.scout_report.items()})
        if isinstance(outcome, dict) and outcome.get("policy"):
            self._decide("policy_selected", policy=outcome["policy"],
                         checkpoint=outcome.get("checkpoint"),
                         val_mean=outcome.get("val_mean"))
        return self.scout_report

    # -- EXECUTE phase ----------------------------------------------------------------
    def execute_opening(self, calibration: dict, slots: dict | None = None) -> dict:
        if self.opening_plan is None:
            raise RuntimeError("call scout() first")
        raw_orders = self.opening_plan.to_orders(self.army) \
            if hasattr(self.opening_plan, "to_orders") else list(self.opening_plan)
        # Planners emit 44x44 vision-grid coords while executor.click_tile expects 50x50 native tiles.
        orders = [
            ({**o, "x": float(o["x"]) + constants.GRID_OFFSET,
              "y": float(o["y"]) + constants.GRID_OFFSET}
             if "x" in o and "y" in o else dict(o))
            for o in raw_orders
        ]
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
        active_cal = self.active_calibration or calibration
        execution = self.execute_opening(active_cal, slots)
        if execution.get("aborted") or stop.triggered:
            reason = execution.get("aborted") or stop.reason
            combat = {"polls": 0, "reactions": 0, "elapsed": 0.0,
                      "aborted": True, "skipped": True, "reason": reason}
            self._decide("combat_skipped", reason=reason)
        else:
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


def make_v2_planner(checkpoint_path: Path | None = None) -> Callable:
    """Return a planner_fn backed by v2_best.json (reloaded per scout, falls back to default)."""
    from ranked_rl.brain import v2_strategy

    ckpt_path = Path(checkpoint_path) if checkpoint_path else (paths.CHECKPOINTS / "v2_best.json")

    def plan(layout: dict, army: dict, seed: int = 0) -> dict:
        del seed  # deterministic geometry-conditioned strategy
        ckpt = v2_strategy.load_checkpoint(ckpt_path)
        if ckpt and ckpt.get("best"):
            genome = ckpt["best"]["genome"]
            policy = "v2"
            val_mean = ckpt["best"].get("mean", ckpt["best"].get("fitness"))
        else:
            genome = v2_strategy.default_genome()
            policy = "v2_default"
            val_mean = None
        th_level = int(layout.get("town_hall_level", 17))
        orders = v2_strategy.compile_plan(genome, layout, army, town_hall_level=th_level)
        return {"plan": orders, "policy": policy, "checkpoint": str(ckpt_path),
                "val_mean": val_mean}

    return plan


def default_slots(army: dict, calibration_path: Path | None = None) -> dict:
    """Load calibrated CoC attack-bar slots from button_calibration.json (sequential fallback)."""
    path = Path(calibration_path) if calibration_path else paths.BUTTON_CALIBRATION
    if path.is_file():
        try:
            raw_slots = json.loads(path.read_text(encoding="utf-8")).get("slots")
            if isinstance(raw_slots, dict) and raw_slots:
                return {kind: {int(k): int(v) for k, v in mapping.items()}
                        for kind, mapping in raw_slots.items() if isinstance(mapping, dict)}
        except (OSError, json.JSONDecodeError, ValueError):
            pass
    return {
        "troop": {int(u["id"]): i for i, u in enumerate(army.get("units", []))},
        "spell": {int(s["id"]): i for i, s in enumerate(army.get("spells", []))},
        "hero": {int(h["id"]): i for i, h in enumerate(army.get("heroes", [])[:4])},
    }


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

    from ranked_rl.brain import planner_search, train_overnight
    from ranked_rl.runner import emergency_stop as emergency_stop_mod
    from ranked_rl.runner import executor as executor_mod
    from ranked_rl.vision import calibrate_diamond
    from ranked_rl.vision import live_tracker as live_tracker_mod

    parser = argparse.ArgumentParser(description="closed-loop Ranked attack controller")
    parser.add_argument("--mode", choices=("dry-run", "live"), default="dry-run")
    parser.add_argument("--gate", choices=("g4", "g5"),
                        help="required for --mode live (G4 Friendly Challenges first)")
    parser.add_argument("--policy", choices=("v2", "planner"), default="v2",
                        help="v2=trained v2_best.json (default), planner=1s random search")
    parser.add_argument("--checkpoint", type=Path, default=paths.CHECKPOINTS / "v2_best.json",
                        help="path to v2_best.json checkpoint")
    parser.add_argument("--army", type=Path, default=paths.CONFIGS / "locked_army.json",
                        help="path to locked_army.json")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--battle-seconds", type=float,
                        default=float(constants.BATTLE_SECONDS),
                        help="combat-loop horizon (small value = quick dry run)")
    args = parser.parse_args(argv)

    origin = (0, 0)
    screen = (1600, 900)
    army = train_overnight.load_training_army(args.army, include_loadout=True)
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
        import cv2
        from ranked_rl import _root_seams
        from ranked_rl.vision import parse_base

        rect = _root_seams.anomaly_detector().get_bluestacks_rect()
        if not rect:
            print(json.dumps([{"kind": "refused", "detail": {"reason": "BlueStacks window not found"}}], indent=2))
            return 1
        wx, wy, ww, wh = rect
        if abs((ww / float(wh)) - (16.0 / 9.0)) > 0.08:
            print(json.dumps([{"kind": "refused", "detail": {
                "reason": f"BlueStacks viewport {ww}x{wh} is not 16:9; press F11 fullscreen and retry"
            }}], indent=2))
            return 1
        origin = (int(wx), int(wy))
        screen = (int(ww), int(wh))
        calibration = calibrate_diamond.load_calibration()
        cal_w, cal_h = (calibration.get("meta") or {}).get("screen", (1600, 900))
        print(f"[live] viewport=({wx},{wy},{ww},{wh}) scale=({ww/cal_w:.3f},{wh/cal_h:.3f})",
              file=sys.stderr)

        def parse_fn(screenshot, calibration_dict):  # noqa: E306
            frame = (cv2.resize(screenshot, (int(cal_w), int(cal_h)))
                     if screenshot.shape[1] != cal_w or screenshot.shape[0] != cal_h else screenshot)
            return parse_base.parse_base(frame, calibration_dict,
                                         parse_base.DiVitoBackend())
        capture = _root_seams.resource_tracker().capture_screen_rect

    stop = emergency_stop_mod.EmergencyStop()
    executor = executor_mod.SafeExecutor(
        adapters=None if dry_run else executor_mod.DefaultAdapters(),
        stop=stop, dry_run=dry_run, seed=args.seed)
    executor.origin = origin
    executor.screen = screen
    tracker = live_tracker_mod.LiveTracker(capture, screen=screen, poll_interval=0.25)
    planner_fn = (make_v2_planner(args.checkpoint) if args.policy == "v2"
                  else (lambda layout, army_dict, seed=0: planner_search.search(
                      layout, army_dict, budget_seconds=1.0, runs_per_candidate=4, seed=seed)))
    controller = LiveController(
        executor, tracker, army,
        planner_fn=planner_fn,
        parse_fn=parse_fn, seed=args.seed, live_mode=not dry_run, gate=args.gate,
        auto_recalibrate=not dry_run)
    screenshot = capture(origin[0], origin[1], screen[0], screen[1])
    outcome = controller.run_attack(screenshot, calibration, stop,
                                    slots=default_slots(army),
                                    battle_seconds=args.battle_seconds)
    log_text = decision_log_to_json(controller.decisions)
    if not dry_run:
        _save_live_debug(screenshot, controller.active_calibration or calibration, log_text)
        # Wait briefly for the post-battle Victory/Defeat banner, then harvest <2* bases.
        end_stars = None
        for _ in range(15):
            end_frame = capture(origin[0], origin[1], screen[0], screen[1])
            end_stars = count_end_screen_stars(end_frame)
            if end_stars is not None:
                break
            time.sleep(1.0)
        harvest = harvest_failed_layout(
            screenshot, controller.last_layout, end_stars,
            temp_png=paths.LOGS / "last_scout.png")
        controller._decide("harvest", **harvest)
        log_text = decision_log_to_json(controller.decisions)
        (paths.LOGS / "last_run.json").write_text(log_text, encoding="utf-8")
    print(log_text)
    return 1 if outcome.get("refused") else 0


def count_end_screen_stars(frame: np.ndarray) -> Optional[int]:
    """Detect the CoC Victory/Defeat screen via `Return Home` and count lit stars (0..3)."""
    if frame is None or frame.ndim != 3:
        return None
    h, w = frame.shape[:2]
    roi = frame[int(0.81 * h):int(0.91 * h), int(0.43 * w):int(0.57 * w)].astype(np.int16)
    if roi.size == 0:
        return None
    green_frac = float(((roi[:, :, 1] - roi[:, :, 2] > 35)
                        & (roi[:, :, 1] - roi[:, :, 0] > 45)
                        & (roi[:, :, 1] > 140)).mean())
    if green_frac < 0.25:
        return None
    # Lit stars average >200 grayscale; dark unlit star slots stay <=90.
    half = max(8, int(round(18 * min(w / 1600.0, h / 900.0))))
    stars = 0
    for nx, ny in ((0.405, 0.315), (0.500, 0.250), (0.595, 0.315)):
        cx, cy = int(round(nx * w)), int(round(ny * h))
        patch = frame[max(0, cy - half):min(h, cy + half), max(0, cx - half):min(w, cx + half)]
        if patch.size > 0 and float(patch.mean()) >= 150.0:
            stars += 1
    return stars


def harvest_failed_layout(screenshot: np.ndarray, layout: dict | None, stars: Optional[int],
                          out_dir: Path | None = None,
                          temp_png: Path | None = None) -> dict:
    """Keep `.json` + raw `.png` for `<2 star` failed bases; delete temp PNG on `>=2 star`."""
    if stars is None:
        return {"action": "skipped_no_end_screen", "stars": None}
    if stars >= 2:
        deleted = False
        if temp_png is not None and Path(temp_png).is_file():
            Path(temp_png).unlink()
            deleted = True
        return {"action": "deleted_pass", "stars": int(stars), "deleted_png": deleted}
    if not layout or not layout.get("objects"):
        return {"action": "skipped_no_layout", "stars": int(stars)}

    import cv2  # noqa: PLC0415
    from ranked_rl.brain import train_overnight  # noqa: PLC0415
    from ranked_rl.data import import_layouts  # noqa: PLC0415

    target_dir = Path(out_dir) if out_dir else (paths.DATA / "hard_layouts")
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    stem = f"fail_{stamp}_{int(stars)}star"
    png_path = target_dir / f"{stem}.png"
    cv2.imwrite(str(png_path), screenshot)

    apk_meta = train_overnight.load_apk_building_meta()
    objs = import_layouts._to_native_objects(layout["objects"], apk_meta)  # noqa: SLF001
    th_level = int(layout.get("town_hall_level", 17))
    json_path: Optional[Path] = None
    if any(o["code"] == "TH" for o in objs) and len(objs) >= 60:
        json_path = target_dir / f"{stem}.json"
        json_path.write_text(json.dumps({
            "id": stem, "source": "live_fail_harvest",
            "stars": int(stars), "town_hall_level": th_level, "objects": objs,
        }), encoding="utf-8")
    return {"action": "saved_hard", "stars": int(stars),
            "json": str(json_path) if json_path else None,
            "png": str(png_path), "objects": len(objs)}


def _save_live_debug(screenshot: np.ndarray, calibration: dict, log_text: str) -> None:
    """Persist the latest live scout overlay and decision log in gitignored ranked_rl/logs/."""
    try:
        import cv2
        log_dir = paths.REPO_ROOT / "ranked_rl" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "last_run.json").write_text(log_text, encoding="utf-8")
        vis = screenshot.copy()
        meta = calibration.get("meta") or {}
        cal_w, cal_h = meta.get("screen", (1600, 900))
        sx, sy = vis.shape[1] / float(cal_w), vis.shape[0] / float(cal_h)
        corners = calibration.get("corners") or {}
        if len(corners) == 4:
            pts = np.array([[int(round(corners[k][0] * sx)), int(round(corners[k][1] * sy))]
                            for k in ("TOP", "RIGHT", "BOTTOM", "LEFT")], dtype=np.int32)
            cv2.polylines(vis, [pts], True, (255, 255, 0), 2)
        cv2.imwrite(str(log_dir / "last_scout.png"), vis)
    except Exception:  # noqa: BLE001 - debug artifact must never crash an attack
        pass


if __name__ == "__main__":  # pragma: no cover - exercised via the dry-run smoke test
    raise SystemExit(main())
