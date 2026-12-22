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
    assert badges and badges[0] == ex.buttons.to_pixels("troop_slot_0", SCREEN)


def test_button_calibration_and_default_slots_match_coc_bar():
    army = {"units": [], "spells": [], "heroes": []}
    slots = live_controller.default_slots(army)
    assert slots["troop"] == {4000007: 0, 4000005: 1, 4000132: 2, 4000001: 3}
    assert slots["siege"] == {4000087: 0}
    assert slots["hero"] == {28000007: 0, 28000001: 1, 28000002: 2, 28000004: 3}
    assert slots["spell"] == {26000120: 0}

    btns = executor.ButtonCalibration.load()
    assert btns.to_pixels("troop_slot_0", SCREEN) == (164, 816)
    assert btns.to_pixels("next", SCREEN) == (1449, 636)
    for idx in range(4):
        assert btns.buttons[f"hero_ability_{idx}"] == btns.buttons[f"hero_slot_{idx}"]

    ex = executor.SafeExecutor(adapters=FakeAdapters(), stop=_ok_stop(), dry_run=True, seed=0)
    ex.screen = SCREEN
    res = ex.execute_plan([{"kind": "siege_release", "id": 4000087, "t_seconds": 0.0}],
                          _calibration(), slots=slots)
    assert res["executed"] == 1 and res["skipped"] == 0
    assert any(e.kind == "move" and e.detail.get("button") == "siege_slot_0" for e in ex.events)
    assert not any(e.detail.get("button") == "confirm_ok" for e in ex.events)

    res_missing = ex.execute_plan([{"kind": "siege_release", "id": 4000087, "t_seconds": 0.0}],
                                  _calibration(), slots={})
    assert res_missing["executed"] == 0 and res_missing["skipped"] == 1


def test_diamond_calibration_and_unclamped_border_deploy():
    from ranked_rl.vision import calibrate_diamond

    cal = calibrate_diamond.load_calibration()
    assert calibrate_diamond.round_trip_error(cal) < 1e-6
    assert cal["iso_consistency"] < 5.0

    # Native tile (1.5, 25) -> vision (-1.5, 22), outside the NW grass edge (0, 22).
    edge_px = calibrate_diamond.tile_to_pixel((0.0, 22.0), cal)
    drop_px = calibrate_diamond.tile_to_pixel((-1.5, 22.0), cal)
    assert drop_px[0] < edge_px[0] - 10 and drop_px[1] < edge_px[1] - 10

    adapters = FakeAdapters()
    ex = executor.SafeExecutor(adapters=adapters, stop=_ok_stop(), dry_run=False, seed=0)
    ex.screen = SCREEN
    assert ex.click_tile(1.5, 25.0, cal, kind="troop", count=1)
    click_x, click_y = adapters.calls[1][1], adapters.calls[1][2]
    assert abs(click_x - round(drop_px[0])) <= 2 and abs(click_y - round(drop_px[1])) <= 2


def test_executor_scales_to_1920x1080_with_origin_and_blocks_hud_overlap():
    from ranked_rl.vision import calibrate_diamond

    cal = calibrate_diamond.load_calibration()
    adapters = FakeAdapters()
    ex = executor.SafeExecutor(adapters=adapters, stop=_ok_stop(), dry_run=False, seed=0)
    ex.origin = (10, 20)
    ex.screen = (1920, 1080)

    # troop_slot_1 (0.1781, 0.9067) must hit 1920x1080 card (~352, 999), not 1600x900 Surrender.
    assert ex.click_button("troop_slot_1", kind="select")
    bx, by = adapters.calls[1][1], adapters.calls[1][2]
    assert abs(bx - (10 + int(0.1781 * 1920))) <= 2
    assert abs(by - (20 + int(0.9067 * 1080))) <= 2

    # NW border drop scales by 1.2x plus window origin.
    drop_1600 = calibrate_diamond.tile_to_pixel((-1.5, 22.0), cal)
    assert ex.click_tile(1.5, 25.0, cal, kind="troop", count=1)
    tx, ty = adapters.calls[3][1], adapters.calls[3][2]
    assert abs(tx - (10 + round(drop_1600[0] * 1.2))) <= 2
    assert abs(ty - (20 + round(drop_1600[1] * 1.2))) <= 2

    # Bottom tip behind hero cards (44, 44) cannot slide along a single edge -> blocked.
    calls_before = len(adapters.calls)
    assert not ex.click_tile(47.0, 47.0, cal, kind="troop", count=1)
    assert len(adapters.calls) == calls_before
    assert any(e.kind == "hud_blocked" for e in ex.events)

    # Outer SE/SW border drops (e.g. Archer at grid (45.5, 32.8)) slide up clear of cards.
    for nx, ny in ((48.5, 35.8), (35.8, 48.5)):
        assert ex.click_tile(nx, ny, cal, kind="troop", count=1)
        cy = adapters.calls[-1][2]
        assert cy <= 20 + int(0.80 * 1080) + 2
    assert sum(1 for e in ex.events if e.kind == "hud_clamped") == 2

    res = ex.execute_plan([{"kind": "troop", "id": 4000001, "x": 48.5, "y": 35.8, "t_seconds": 0.0}],
                          cal, slots={"troop": {4000001: 3}})
    assert res["executed"] == 1 and res["skipped"] == 0 and res["hud_clamped"] == 3


def test_auto_calibrate_diamond_handles_zoom_pan_and_live_override():
    import cv2
    from ranked_rl.vision import calibrate_diamond

    # Blank frame returns None cleanly.
    assert calibrate_diamond.auto_calibrate_diamond(np.zeros((900, 1600, 3), np.uint8)) is None

    def make_scout(top, right, bottom, left):
        img = np.full((900, 1600, 3), (60, 110, 70), dtype=np.uint8)
        poly = np.array([top, right, bottom, left], dtype=np.int32)
        cv2.polylines(img, [poly], True, (25, 35, 190), 2)
        return img

    # Test two different camera positions/zooms.
    cases = [
        ((800, 30), (1320, 420), (800, 810), (280, 420)),
        ((940, 10), (1420, 370), (940, 730), (460, 370)),
    ]
    for top, right, bottom, left in cases:
        cal = calibrate_diamond.auto_calibrate_diamond(make_scout(top, right, bottom, left))
        assert cal is not None and cal["meta"]["source"] == "auto_red_line"
        red_c = cal["meta"]["red_corners"]
        for name, expected in zip(("TOP", "RIGHT", "BOTTOM", "LEFT"), (top, right, bottom, left)):
            assert abs(red_c[name][0] - expected[0]) <= 3.0
            assert abs(red_c[name][1] - expected[1]) <= 3.0

    # Verify LiveController uses recalibrated corners instead of stale input calibration.
    img = make_scout(*cases[1])
    stale_cal = calibrate_diamond.compute_homography({
        "TOP": (400.0, 20.0), "RIGHT": (700.0, 245.0),
        "BOTTOM": (400.0, 470.0), "LEFT": (100.0, 245.0)})
    ctrl = live_controller.LiveController(
        executor.SafeExecutor(adapters=FakeAdapters(), stop=_ok_stop(), dry_run=True),
        live_tracker.LiveTracker(FakeCapture(), screen=SCREEN, poll_interval=0.25),
        {"units": [], "spells": [], "heroes": []},
        planner_fn=lambda layout, army, seed=0: {"plan": []},
        parse_fn=_parse_fn,
        auto_recalibrate=True)
    report = ctrl.scout(img, stale_cal, _ok_stop())
    assert report["calibration_mode"] == "auto_red_line"
    assert ctrl.active_calibration["corners"]["LEFT"][0] > 400.0


def test_end_screen_star_counter_and_hard_layout_harvest(tmp_path):
    def make_end_screen(lit: int) -> np.ndarray:
        frame = np.full((900, 1600, 3), 40, dtype=np.uint8)
        frame[int(0.81 * 900):int(0.91 * 900), int(0.43 * 1600):int(0.57 * 1600)] = (40, 210, 60)
        for i, (nx, ny) in enumerate(((0.405, 0.315), (0.500, 0.250), (0.595, 0.315))):
            if i < lit:
                cx, cy = int(nx * 1600), int(ny * 900)
                frame[cy - 25:cy + 25, cx - 25:cx + 25] = 240
        return frame

    # Non-end frame returns None.
    assert live_controller.count_end_screen_stars(np.zeros((900, 1600, 3), np.uint8)) is None
    for s in (0, 1, 2, 3):
        assert live_controller.count_end_screen_stars(make_end_screen(s)) == s

    # <2 star fail saves BOTH raw .png (never deleted) and .json layout.
    layout = {"town_hall_level": 17, "objects": (
        [{"code": "TH", "x": 20, "y": 20}]
        + [{"code": "W", "x": i % 40, "y": 5 + i // 40} for i in range(65)]
    )}
    fail_res = live_controller.harvest_failed_layout(
        make_end_screen(1), layout, stars=1, out_dir=tmp_path / "hard")
    assert fail_res["action"] == "saved_hard"
    assert fail_res["png"] and Path(fail_res["png"]).is_file()
    assert fail_res["json"] and Path(fail_res["json"]).is_file()

    # >=2 star win deletes the temporary scout PNG.
    temp_png = tmp_path / "last_scout.png"
    temp_png.write_bytes(b"png")
    win_res = live_controller.harvest_failed_layout(
        make_end_screen(2), layout, stars=2, out_dir=tmp_path / "hard", temp_png=temp_png)
    assert win_res["action"] == "deleted_pass" and win_res["deleted_png"] is True
    assert not temp_png.exists()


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


def test_v2_planner_loads_checkpoint_shifts_coords_and_skips_combat_on_abort(tmp_path):
    from ranked_rl.brain import v2_strategy

    ckpt = tmp_path / "v2_best.json"
    genome = v2_strategy.default_genome()
    v2_strategy.save_checkpoint(ckpt, {
        "generation": 1, "seed": 0, "population": [genome],
        "best": {"genome": genome, "fitness": 72.88, "mean": 72.88, "p10": 50.0,
                 "rate_2star": 0.56, "rate_3star": 0.31},
    })
    army = {
        "units": [{"id": 4000110, "level": 3, "count": 1},
                  {"id": 4000001, "level": 8, "count": 2}],
        "spells": [{"id": v2_strategy.SPELL_RAGE, "level": 5, "count": 1},
                   {"id": v2_strategy.SPELL_OVERGROWTH, "level": 3, "count": 1}],
        "heroes": [{"id": 28000000, "level": 42}],
        "siege": {"id": 4000087, "level": 5},
    }
    captured_orders = []

    class RecordingExecutor(executor.SafeExecutor):
        def execute_plan(self, orders, calibration, slots=None):
            captured_orders.extend(orders)
            return super().execute_plan(orders, calibration, slots)

    # 1. Normal dry-run: loads v2 checkpoint, shifts vision -> native (+3), handles uncalibrated slots
    stop_ok = _ok_stop()
    ex = RecordingExecutor(adapters=FakeAdapters(), stop=stop_ok, dry_run=True, seed=0)
    ex.screen = SCREEN
    ctrl = live_controller.LiveController(
        ex, live_tracker.LiveTracker(FakeCapture(), screen=SCREEN, poll_interval=0.25),
        army, planner_fn=live_controller.make_v2_planner(ckpt), parse_fn=_parse_fn)
    report = ctrl.scout(np.zeros((SCREEN[1], SCREEN[0], 3), np.uint8), _calibration(), stop_ok)
    assert report["scout_seconds"] < 1.0
    assert any(d.kind == "policy_selected" and d.detail["policy"] == "v2" for d in ctrl.decisions)
    raw_spell = next(o for o in ctrl.opening_plan if o["kind"] == "spell")
    exec_res = ctrl.execute_opening(_calibration(), slots=live_controller.default_slots(army))
    assert exec_res["executed"] >= 1 and exec_res["skipped"] == 0
    shifted_spell = next(o for o in captured_orders if o["kind"] == "spell" and o["id"] == raw_spell["id"])
    assert shifted_spell["x"] == raw_spell["x"] + constants.GRID_OFFSET
    assert shifted_spell["y"] == raw_spell["y"] + constants.GRID_OFFSET

    # 2. Focus loss during opening skips combat_loop instead of sleeping 180s
    stop_fail = emergency_stop.EmergencyStop(check_focus=lambda: False, check_bounds=lambda x, y: True)
    ex_fail = executor.SafeExecutor(adapters=FakeAdapters(), stop=stop_fail, dry_run=True, seed=0)
    ex_fail.screen = SCREEN
    ctrl_fail = live_controller.LiveController(
        ex_fail, live_tracker.LiveTracker(FakeCapture(), screen=SCREEN, poll_interval=0.25),
        army, planner_fn=live_controller.make_v2_planner(tmp_path / "missing.json"),
        parse_fn=_parse_fn)
    outcome = ctrl_fail.run_attack(np.zeros((SCREEN[1], SCREEN[0], 3), np.uint8),
                                   _calibration(), stop_fail,
                                   slots=live_controller.default_slots(army),
                                   battle_seconds=5.0)
    assert outcome["combat"].get("skipped") is True
    assert any(d.kind == "policy_selected" and d.detail["policy"] == "v2_default" for d in ctrl_fail.decisions)
    assert any(d.kind == "combat_skipped" for d in ctrl_fail.decisions)
    assert not any(d.kind == "combat_complete" for d in ctrl_fail.decisions)
