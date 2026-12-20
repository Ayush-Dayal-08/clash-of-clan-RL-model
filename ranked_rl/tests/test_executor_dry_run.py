"""Phase 7 gates (dry-run, fully headless): injectable adapter calls, hero HP
bar triggers, CC/Tesla/Tornado reactions, rubble confirmation, troop consumption
checks, F12 emergency stop, and the < 8-10 s scout budget."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from ranked_rl import constants  # noqa: E402
from ranked_rl.brain import planner_search  # noqa: E402
from ranked_rl.runner import (emergency_stop, executor, live_controller)  # noqa: E402
from ranked_rl.vision import live_tracker  # noqa: E402

SCREEN = (1600, 900)


# -------------------------------------------------------------------------------------
# Fakes: adapters, frames, calibration
# -------------------------------------------------------------------------------------
class FakeAdapters:
    """Records every call the executor delegates to the root Windows helpers."""

    def __init__(self):
        self.calls = []

    def move_with_overshoot(self, x, y, speed=1.0):
        self.calls.append(("move", x, y))

    def send_click(self, x, y, button="left", hold_ms=None):
        self.calls.append(("click", x, y))

    def send_key_esc(self, repeat=1):
        self.calls.append(("esc", repeat))

    def get_screen_size(self):
        self.calls.append(("screen",))
        return SCREEN


def _calibration():
    from ranked_rl.vision import calibrate_diamond
    return calibrate_diamond.compute_homography({
        "TOP": (440.0, 40.0), "RIGHT": (860.0, 460.0),
        "BOTTOM": (440.0, 880.0), "LEFT": (20.0, 460.0)})


def _button_frame(hero_hp=0.9, cc_change=False, rubble=False) -> np.ndarray:
    """Synthetic BlueStacks-like frame: HUD hero bars + castle ROI + field."""
    frame = np.full((SCREEN[1], SCREEN[0], 3), 40, dtype=np.uint8)   # dark grey
    # hero HP bars: saturated (bright) for the filled portion
    for index, (hero, (nx, ny, nw, nh)) in enumerate(live_tracker.HERO_BAR_REGIONS.items()):
        x, y = int(nx * SCREEN[0]), int(ny * SCREEN[1])
        w, h = int(nw * SCREEN[0]), max(2, int(nh * SCREEN[1]))
        fill = int(w * hero_hp if index == 0 else w * 0.95)
        frame[y:y + h, x:x + fill] = (60, 220, 60)         # saturated green
    # clan castle region: idle vs. changed
    cx, cy, cw, ch = live_tracker.CC_TRIGGER_REGION
    frame[int(cy * SCREEN[1]):int((cy + ch) * SCREEN[1]),
          int(cx * SCREEN[0]):int((cx + cw) * SCREEN[0])] = \
        (200, 200, 120) if cc_change else (80, 80, 80)
    # battlefield troop pack: a bright blob
    frame[500:540, 800:860] = (220, 90, 200)
    # a living building patch (bright) vs. rubble (dark), placed BELOW the
    # battlefield crop so it never pollutes the pack-centroid signal
    frame[700:730, 500:540] = (30, 30, 30) if rubble else (200, 150, 120)
    return frame


class FakeCapture:
    def __init__(self):
        self.frames = [_button_frame()]
        self.count = 0

    def __call__(self, x, y, w, h):
        self.count += 1
        return self.frames[min(self.count - 1, len(self.frames) - 1)]


# -------------------------------------------------------------------------------------
# Emergency stop + guards
# -------------------------------------------------------------------------------------
def test_emergency_stop_trigger_and_guards():
    stop = emergency_stop.EmergencyStop(check_focus=lambda: True,
                                        check_bounds=lambda x, y: True)
    assert not stop.triggered
    assert stop.focus_ok() and stop.bounds_ok(10, 10)
    stop.trigger("hotkey f12")
    assert stop.triggered and stop.reason == "hotkey f12"
    assert not stop.focus_ok()        # guards refuse everything after the kill switch
    status = stop.status()
    assert status["triggered"] and status["reason"] == "hotkey f12"


def test_focus_guard_triggers_stop():
    stop = emergency_stop.EmergencyStop(check_focus=lambda: False,
                                        check_bounds=lambda x, y: True)
    assert not stop.focus_ok()
    assert stop.triggered and "focus" in stop.reason


def test_bounds_guard_triggers_stop():
    stop = emergency_stop.EmergencyStop(check_focus=lambda: True,
                                        check_bounds=lambda x, y: 0 <= x < 1920)
    assert not stop.bounds_ok(-5, 10)                    # outside the screen
    assert stop.triggered and "bounds" in stop.reason


def _ok_stop() -> emergency_stop.EmergencyStop:
    return emergency_stop.EmergencyStop(check_focus=lambda: True,
                                        check_bounds=lambda x, y: True)


def test_default_adapters_refuse_on_linux():
    stop = emergency_stop.EmergencyStop()   # headless defaults: guards pass on Linux
    if sys.platform != "win32":
        assert stop.focus_ok() and stop.bounds_ok(10, 10)
    else:
        assert isinstance(stop._default_check_focus(), bool)
        assert isinstance(stop._default_check_bounds(10, 10), bool)


# -------------------------------------------------------------------------------------
# Safe executor: dry-run vs live adapters
# -------------------------------------------------------------------------------------
def test_dry_run_executor_performs_zero_adapter_calls():
    adapters = FakeAdapters()
    ex = executor.SafeExecutor(adapters=adapters, stop=_ok_stop(), dry_run=True, seed=0)
    result = ex.execute_plan([
        {"kind": "troop", "id": 1, "x": 22, "y": 10, "count": 2, "t_seconds": 0.0},
        {"kind": "hero", "id": 2, "x": 20, "y": 8, "count": 1, "t_seconds": 0.05},
    ], _calibration())
    assert result["executed"] == 2 and result["skipped"] == 0
    assert adapters.calls == []                      # ZERO input injection in dry-run
    assert result["clicks_sent"] == 0
    kinds = [event.kind for event in ex.events]
    assert "move" in kinds and "click_dry" in kinds and "plan_complete" in kinds


def test_live_executor_uses_humanized_adapter_sequence():
    adapters = FakeAdapters()
    ex = executor.SafeExecutor(adapters=adapters, stop=_ok_stop(), dry_run=False, seed=0)
    ex.screen = SCREEN
    ok = ex.click_tile(23, 23, _calibration(), kind="troop", count=1)
    assert ok
    # humanized ordering: move_with_overshoot BEFORE send_click
    assert adapters.calls[0][0] == "move" and adapters.calls[1][0] == "click"
    assert ex.clicks_sent == 1


def test_executor_without_adapters_raises_clearly():
    ex = executor.SafeExecutor(adapters=None, stop=_ok_stop(), dry_run=False)
    with pytest.raises(executor.ExecutorUnavailable):
        ex.click_button("confirm_ok")


def test_executor_stops_on_kill_switch():
    adapters = FakeAdapters()
    stop = _ok_stop()
    ex = executor.SafeExecutor(adapters=adapters, stop=stop, dry_run=False, seed=0)
    ex.screen = SCREEN
    stop.trigger("hotkey f12")
    assert not ex.click_button("confirm_ok")
    assert ex.clicks_sent == 0 and ex.aborted_reason == "hotkey f12"


def test_badge_verification_hook_records_consumption():
    badges = []
    ex = executor.SafeExecutor(adapters=FakeAdapters(), stop=_ok_stop(), dry_run=True,
                               read_badge_count=lambda x, y: badges.append((x, y)) or 5)
    ex.screen = SCREEN
    ex.click_button("troop_slot_0", kind="troop")
    assert ex.verified_drops == 1
    assert badges and badges[0] == (int(0.065 * SCREEN[0]), int(0.94 * SCREEN[1]))


def test_normalized_button_calibration_roundtrip():
    buttons = executor.ButtonCalibration()
    assert buttons.to_pixels("confirm_ok", SCREEN) == (int(0.50 * 1600), int(0.58 * 900))
    assert buttons.slot_for_index("troop", 3) == buttons.buttons["troop_slot_3"]


# -------------------------------------------------------------------------------------
# Live tracker: the four 2-5 Hz signals
# -------------------------------------------------------------------------------------
def test_hero_hp_bars_and_ability_threshold():
    tracker = live_tracker.LiveTracker(FakeCapture(), screen=SCREEN,
                                        poll_interval=0.25,
                                        hero_hp_threshold=0.35)
    healthy = tracker.hero_hp_ratios(_button_frame(hero_hp=0.9))
    assert 0.5 <= next(iter(healthy.values())) <= 1.0
    assert tracker.heroes_needing_ability(healthy) == []
    bleeding = tracker.hero_hp_ratios(_button_frame(hero_hp=0.2))
    low = tracker.heroes_needing_ability(bleeding)
    assert "barbarian_king" in low                     # first bar driven to 0.2


def test_cc_emergence_detector_fires_on_change():
    capture = FakeCapture()
    tracker = live_tracker.LiveTracker(capture, screen=SCREEN, poll_interval=0.25)
    baseline = _button_frame(cc_change=False)
    tracker.cc_emergence(baseline)                     # records the baseline
    assert not tracker.cc_emergence(baseline)          # unchanged -> no event
    changed = _button_frame(cc_change=True)
    assert tracker.cc_emergence(changed)               # large ROI change -> event


def test_pack_centroid_tracks_troop_blob():
    tracker = live_tracker.LiveTracker(FakeCapture(), screen=SCREEN, poll_interval=0.25)
    centroid = tracker.pack_centroid(_button_frame())
    assert centroid is not None
    cx, cy = centroid
    assert 800 <= cx <= 860 and 500 <= cy <= 540        # the synthetic blob region


def test_rubble_confirmation_requires_patch_change():
    tracker = live_tracker.LiveTracker(FakeCapture(), screen=SCREEN, poll_interval=0.25)
    patches = {"town_hall": (500, 700, 40, 30)}
    alive = _button_frame(rubble=False)
    assert tracker.rubble_confirmed(alive, patches) == set()      # baseline recorded
    assert "town_hall" not in tracker.rubble_confirmed(alive, patches)
    destroyed = _button_frame(rubble=True)
    assert "town_hall" in tracker.rubble_confirmed(destroyed, patches)


def test_poll_enforces_2_to_5_hz_window():
    with pytest.raises(ValueError):
        live_tracker.LiveTracker(FakeCapture(), poll_interval=0.1)   # 10 Hz: illegal
    with pytest.raises(ValueError):
        live_tracker.LiveTracker(FakeCapture(), poll_interval=1.0)  # 1 Hz: illegal
    tracker = live_tracker.LiveTracker(FakeCapture(), poll_interval=0.4)   # 2.5 Hz
    signals = tracker.poll()
    assert 0 <= signals.t and 2.0 <= 1 / 0.4 <= 5.0


# -------------------------------------------------------------------------------------
# Live controller: scout budget, plan lock, combat reactions, kill switch
# -------------------------------------------------------------------------------------
def _controller(fake_capture, live_mode=False, gate=None):
    army = {"units": [{"id": 4000110, "name": "Root Rider", "level": 3, "count": 5}],
            "spells": [], "heroes": [{"id": 28000001, "name": "Archer Queen", "level": 65}],
            "siege": None}
    ex = executor.SafeExecutor(adapters=FakeAdapters(), stop=_ok_stop(), dry_run=True, seed=0)
    ex.screen = SCREEN
    tracker = live_tracker.LiveTracker(fake_capture, screen=SCREEN, poll_interval=0.25)
    controller = live_controller.LiveController(
        ex, tracker, army, planner_fn=lambda layout, army_dict, seed=0: planner_search.search(
            layout, army_dict, budget_seconds=0.2, runs_per_candidate=2, seed=seed,
            random_samples=2),
        parse_fn=_parse_fn, live_mode=live_mode, gate=gate)
    return controller, ex


def _parse_fn(screenshot, calibration):
    from ranked_rl.vision import parse_base
    layout_truth = {"TH": [(20, 20)], "CN": [(10, 10), (32, 12)], "CC": [(26, 21)],
                    "W": [(17, 17), (18, 17), (19, 17)]}
    backend = parse_base.SyntheticBackend(layout_truth, calibration)
    return parse_base.parse_base(screenshot, calibration, backend)


def test_scout_meets_budget_and_locks_plan():
    controller, ex = _controller(FakeCapture())
    started = time.perf_counter()
    report = controller.scout(np.zeros((SCREEN[1], SCREEN[0], 3), np.uint8),
                              _calibration(),
                              emergency_stop.EmergencyStop())
    assert report["scout_seconds"] < 8.0                 # < 8-10 s first-drop target
    assert report["within_scout_window"]                 # inside the 30 s window
    assert report["g5_latency_ok"]                      # G5: < 10 s
    assert controller.opening_plan is not None
    assert any(d.kind == "plan_locked" for d in controller.decisions)
    assert time.perf_counter() - started < 30.0


def test_full_dry_run_attack_flow():
    capture = FakeCapture()
    # later frames show hero bleeding -> combat loop reacts with an ability
    capture.frames += [_button_frame(hero_hp=0.9), _button_frame(hero_hp=0.9),
                       _button_frame(hero_hp=0.1), _button_frame(hero_hp=0.1)]
    controller, ex = _controller(capture)
    stop = emergency_stop.EmergencyStop(check_focus=lambda: True,
                                        check_bounds=lambda x, y: True)
    outcome = controller.run_attack(np.zeros((SCREEN[1], SCREEN[0], 3), np.uint8),
                                    _calibration(), stop, battle_seconds=1.0)
    assert "refused" not in outcome
    assert outcome["scout"]["within_scout_window"]
    assert outcome["execution"]["executed"] >= 1
    assert outcome["combat"]["polls"] >= 1
    kinds = [d.kind for d in controller.decisions]
    for expected in ("parse", "trap_prior", "plan_locked", "opening_executed",
                     "combat_complete"):
        assert expected in kinds
    assert "hero_ability" in kinds                       # reactive HP-bar trigger


def test_live_mode_requires_explicit_gate():
    controller, _ = _controller(FakeCapture(), live_mode=True, gate=None)
    outcome = controller.run_attack(np.zeros((SCREEN[1], SCREEN[0], 3), np.uint8),
                                     _calibration(),
                                     emergency_stop.EmergencyStop())
    assert outcome["refused"] is True
    assert any(d.kind == "refused" for d in controller.decisions)


def test_kill_switch_aborts_combat_loop():
    capture = FakeCapture()
    controller, _ = _controller(capture)
    stop = emergency_stop.EmergencyStop(check_focus=lambda: True,
                                        check_bounds=lambda x, y: True)
    controller.scout(np.zeros((SCREEN[1], SCREEN[0], 3), np.uint8),
                     _calibration(), stop)
    stop.trigger("hotkey f12")
    summary = controller.combat_loop(stop, poll_interval=0.25, battle_seconds=5.0)
    assert summary["aborted"]
    assert any(d.kind == "combat_aborted" for d in controller.decisions)


def test_every_decision_is_logged_for_continual_improvement():
    controller, _ = _controller(FakeCapture())
    controller.scout(np.zeros((SCREEN[1], SCREEN[0], 3), np.uint8), _calibration(),
                      emergency_stop.EmergencyStop())
    controller.execute_opening(_calibration())
    serialized = live_controller.decision_log_to_json(controller.decisions)
    assert '"kind": "parse"' in serialized
    assert '"kind": "opening_executed"' in serialized
