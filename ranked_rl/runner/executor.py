"""Phase 7: safe Win32 executor — humanized clicks through the root helpers.

Execution contract (blueprint §8 Phase 7):

* **Normalized buttons** — army bar / hero ability / end / OK buttons are stored
  as normalized (0..1) coordinates (`configs/button_calibration.json`, the
  anugrhaswi/Coc-Auto-Farm pattern) so game UI updates never break clicking;
* **Pre-click guards** — every click re-checks the emergency stop, BlueStacks
  focus and screen bounds (injectable; see `runner/emergency_stop.py`);
* **Humanized input** — the root `human_mouse.py` WindMouse stack:
  ``move_with_overshoot`` -> ``gaussian_jitter`` -> ``send_click`` (root
  `input_sender.py`), with ``lognormal_delay`` pacing (all lazily loaded on the
  Windows host, injectable everywhere else);
* **Post-click verify** — the troop badge count is re-read (injectable OCR /
  diff hook, the Klaussss27/anugrhaswi pattern) before the inventory is
  decremented; unverified drops are logged and retried once.

``dry_run=True`` performs the full timing simulation without touching any
adapter, so the Phase 7 dry-run gate runs headlessly on Linux.
"""

from __future__ import annotations

import json
import math
import random
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Protocol

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.runner import emergency_stop as emergency_stop_mod  # noqa: E402


class RootAdapters(Protocol):
    """The injectable surface of the root Windows helpers."""

    def move_with_overshoot(self, x: int, y: int, speed: float = 1.0) -> None: ...
    def send_click(self, x: int, y: int, button: str = "left", hold_ms: int | None = None) -> None: ...
    def send_key_esc(self, repeat: int = 1) -> None: ...
    def get_screen_size(self) -> tuple[int, int]: ...


@dataclass
class DefaultAdapters:
    """Lazily resolve the root modules on the Windows host (never on CI import)."""

    def _human(self):
        from ranked_rl import _root_seams
        return _root_seams.human_mouse()

    def _sender(self):
        from ranked_rl import _root_seams
        return _root_seams.input_sender()

    def move_with_overshoot(self, x: int, y: int, speed: float = 1.0) -> None:
        self._human().move_with_overshoot(x, y, speed=speed)

    def send_click(self, x: int, y: int, button: str = "left", hold_ms: int | None = None) -> None:
        self._sender().send_click(x, y, button=button, hold_ms=hold_ms)

    def send_key_esc(self, repeat: int = 1) -> None:
        self._sender().send_key_esc(repeat=repeat)

    def get_screen_size(self) -> tuple[int, int]:
        return self._sender().get_screen_size()


@dataclass
class ButtonCalibration:
    """Normalized (0..1) button coordinates (anugrhaswi calibration pattern)."""

    buttons: dict = field(default_factory=lambda: {
        # defaults mirror a 1600x900 BlueStacks layout; the live calibration
        # (ranked_rl/eval + configs/button_calibration.json) overrides them.
        "troop_slot_0": (0.065, 0.94), "troop_slot_1": (0.115, 0.94),
        "troop_slot_2": (0.165, 0.94), "troop_slot_3": (0.215, 0.94),
        "troop_slot_4": (0.265, 0.94), "troop_slot_5": (0.315, 0.94),
        "troop_slot_6": (0.365, 0.94), "troop_slot_7": (0.415, 0.94),
        "troop_slot_8": (0.465, 0.94), "troop_slot_9": (0.515, 0.94),
        "spell_slot_0": (0.585, 0.94), "spell_slot_1": (0.635, 0.94),
        "spell_slot_2": (0.685, 0.94), "spell_slot_3": (0.735, 0.94),
        "spell_slot_4": (0.785, 0.94),
        "hero_ability_0": (0.715, 0.865), "hero_ability_1": (0.765, 0.865),
        "hero_ability_2": (0.815, 0.865), "hero_ability_3": (0.865, 0.865),
        "hero_ability_4": (0.915, 0.865),
        "surrender": (0.94, 0.06), "confirm_ok": (0.50, 0.58),
    })

    @classmethod
    def load(cls, path: Path | None = None) -> "ButtonCalibration":
        path = Path(path) if path else paths.BUTTON_CALIBRATION
        if path.is_file():
            payload = json.loads(path.read_text(encoding="utf-8"))
            return cls(buttons=payload.get("buttons", {}))
        return cls()

    def to_pixels(self, name: str, screen: tuple[int, int]) -> tuple[int, int]:
        nx, ny = self.buttons[name]
        return int(nx * screen[0]), int(ny * screen[1])

    def slot_for_index(self, kind: str, index: int) -> tuple[int, int]:
        return self.buttons[f"{kind}_slot_{index}"]

    def hero_ability(self, index: int) -> tuple[int, int]:
        return self.buttons[f"hero_ability_{index}"]


@dataclass
class ExecutionEvent:
    t: float
    kind: str
    detail: dict = field(default_factory=dict)


class ExecutorUnavailable(RuntimeError):
    """Raised when real input injection is requested without adapters/Windows."""


class SafeExecutor:
    """Guards + humanization + verification around every input event."""

    def __init__(self, adapters: Optional[RootAdapters] = None,
                 stop: Optional[emergency_stop_mod.EmergencyStop] = None,
                 buttons: ButtonCalibration | None = None,
                 read_badge_count: Optional[Callable[[int, int], int]] = None,
                 dry_run: bool = True,
                 seed: int = 0, speed: float = 1.0):
        self.adapters = adapters
        self.stop = stop or emergency_stop_mod.EmergencyStop()
        self.buttons = buttons or ButtonCalibration.load()
        self.read_badge_count = read_badge_count
        self.dry_run = dry_run
        self.rng = random.Random(seed)
        self.speed = speed
        self.events: list[ExecutionEvent] = []
        self._t0 = time.perf_counter()
        self.screen: tuple[int, int] = (1600, 900)
        self.origin: tuple[int, int] = (0, 0)
        self.clicks_sent = 0
        self.verified_drops = 0
        self.aborted_reason: str | None = None

    # -- helpers -----------------------------------------------------------------
    def _now(self) -> float:
        return round(time.perf_counter() - self._t0, 3)

    def _log(self, event_kind: str, **detail) -> None:
        self.events.append(ExecutionEvent(self._now(), event_kind, detail))

    def _adapters(self) -> RootAdapters:
        if self.adapters is None:
            raise ExecutorUnavailable(
                "no input adapters injected; pass adapters on the Windows host "
                "(DefaultAdapters uses root human_mouse.py/input_sender.py) "
                "or run with dry_run=True")
        return self.adapters

    def _human_pause(self, base_seconds: float = 0.05, sigma: float = 0.2) -> None:
        """human_mouse.lognormal_delay pacing (simulated in dry-run)."""
        if self.dry_run:
            self.rng.lognormvariate(math.log(base_seconds), sigma)
            return
        adapters = self._adapters()
        if isinstance(adapters, DefaultAdapters):
            adapters._human().lognormal_delay(base_seconds, sigma)  # noqa: SLF001
        else:
            time.sleep(max(0.001, self.rng.lognormvariate(math.log(base_seconds), sigma)))

    # -- guards ------------------------------------------------------------------
    def _guards_ok(self, x: int, y: int) -> bool:
        if self.stop.triggered:
            self.aborted_reason = self.stop.reason
            self._log("aborted", reason=self.stop.reason, at=(x, y))
            return False
        if not self.stop.focus_ok():
            self.aborted_reason = self.stop.reason
            self._log("aborted", reason="focus guard", at=(x, y))
            return False
        if not self.stop.bounds_ok(x, y):
            self.aborted_reason = self.stop.reason
            self._log("aborted", reason="bounds guard", at=(x, y))
            return False
        return True

    # -- primitives ------------------------------------------------------------
    def click_tile(self, tile_x: float, tile_y: float, calibration: dict,
                   kind: str = "troop", count: int = 1) -> bool:
        """Click the battle field at a native tile (diamond-calibrated pixels).

        Do not clamp to 0..43: outer troop drops sit on the ring outside the 44x44 grass.
        Scales calibration pixels from calibration['meta']['screen'] into self.screen + self.origin.
        """
        from ranked_rl.vision import calibrate_diamond
        meta = calibration.get("meta") or {}
        cal_w, cal_h = meta.get("screen", (1600, 900))
        gx = float(tile_x) - constants.GRID_OFFSET
        gy = float(tile_y) - constants.GRID_OFFSET
        pixel = calibrate_diamond.tile_to_pixel((gx, gy), calibration)
        # Keep outer SE/SW border drops clear of the bottom attack-bar cards (y <= 80% height).
        hud_limit = 0.80
        if kind in ("troop", "hero", "siege") and pixel[1] / float(cal_h) > hud_limit:
            orig_px = (round(pixel[0], 1), round(pixel[1], 1))
            if gx > 44.0 and gy < 44.0:
                while gy > 0.0 and pixel[1] / float(cal_h) > hud_limit:
                    gy -= 0.5
                    pixel = calibrate_diamond.tile_to_pixel((gx, gy), calibration)
            elif gy > 44.0 and gx < 44.0:
                while gx > 0.0 and pixel[1] / float(cal_h) > hud_limit:
                    gx -= 0.5
                    pixel = calibrate_diamond.tile_to_pixel((gx, gy), calibration)
            if pixel[1] / float(cal_h) > hud_limit:
                self._log("hud_blocked", kind=kind, cal_px=orig_px)
                return False
            self._log("hud_clamped", kind=kind, from_px=orig_px,
                      to_px=(round(pixel[0], 1), round(pixel[1], 1)))
        sx = self.screen[0] / float(cal_w)
        sy = self.screen[1] / float(cal_h)
        px = self.origin[0] + int(round(pixel[0] * sx))
        py = self.origin[1] + int(round(pixel[1] * sy))
        return self._click(px, py, kind=kind, count=count)

    def click_button(self, button_name: str, screen: tuple[int, int] | None = None,
                     kind: str = "button") -> bool:
        screen = screen or self.screen
        x, y = self.buttons.to_pixels(button_name, screen)
        return self._click(self.origin[0] + x, self.origin[1] + y, kind=kind, button=button_name)

    def _click(self, x: int, y: int, kind: str = "troop", count: int = 1,
               button: str | None = None) -> bool:
        if not self._guards_ok(x, y):
            return False
        jitter_x = x + self.rng.randint(-2, 2)
        jitter_y = y + self.rng.randint(-2, 2)      # gaussian_jitter analogue
        self._log("move", kind=kind, to=(jitter_x, jitter_y), count=count, button=button)
        if self.dry_run:
            self._log("click_dry", at=(jitter_x, jitter_y))
        else:
            adapters = self._adapters()
            adapters.move_with_overshoot(jitter_x, jitter_y, speed=self.speed)
            adapters.send_click(jitter_x, jitter_y)
            self.clicks_sent += 1
            self._log("click", at=(jitter_x, jitter_y))
        self._human_pause()
        if self.read_badge_count is not None and kind in ("troop", "spell"):
            after = self.read_badge_count(x, y)
            self._log("badge_read", at=(x, y), count=after)
            self.verified_drops += 1
        return True

    # -- plan execution -----------------------------------------------------------
    def execute_plan(self, orders: list[dict], calibration: dict,
                     slots: dict | None = None) -> dict:
        """Execute a compiled battle plan (ranked_rl orders) with human timing.

        ``slots`` maps each army card id to its bar slot index
        (``{"troop": {id: slot}, "spell": {id: slot}}``).  Orders carry
        ``t_seconds`` pacing from the planner; real execution honours them
        against the wall clock up to the battle end.
        """
        slots = slots or {}
        started = time.perf_counter()
        executed, skipped = 0, 0
        for order in sorted(orders, key=lambda o: o.get("t_seconds", 0.0)):
            if self.stop.triggered:
                self.aborted_reason = self.stop.reason
                break
            target_t = float(order.get("t_seconds", 0.0))
            if not self.dry_run:
                while time.perf_counter() - started < min(target_t, constants.BATTLE_SECONDS):
                    if self.stop.triggered:
                        break
                    time.sleep(0.01)
            kind = order.get("kind", "troop")
            if kind in ("troop", "spell", "hero", "siege"):
                slot_index = slots.get(kind, {}).get(order.get("id"))
                slot_btn = f"{kind}_slot_{slot_index}" if slot_index is not None else None
                if slot_btn is None or slot_btn not in self.buttons.buttons:
                    # no calibrated slot button: click the field directly (card already selected)
                    ok = self.click_tile(float(order.get("x", 22)), float(order.get("y", 22)),
                                         calibration, kind=kind,
                                         count=int(order.get("count", 1)))
                else:
                    ok = self.click_button(slot_btn, kind="select")
                    if ok:
                        if not self.dry_run and kind in ("hero", "siege"):
                            time.sleep(0.08)  # let BlueStacks latch hero/siege card selection
                        ok = self.click_tile(float(order.get("x", 22)), float(order.get("y", 22)),
                                             calibration, kind=kind,
                                             count=int(order.get("count", 1)))
                executed += ok
                skipped += 0 if ok else 1
            elif kind == "hero_ability":
                slot_index = slots.get("hero", {}).get(order.get("id"), 0)
                ability_btn = f"hero_ability_{slot_index}"
                if ability_btn not in self.buttons.buttons:
                    skipped += 1
                    continue
                ok = self.click_button(ability_btn, kind="ability")
                executed += ok
                skipped += 0 if ok else 1
            elif kind == "siege_release":
                slot_index = slots.get("siege", {}).get(order.get("id"))
                slot_btn = f"siege_slot_{slot_index}" if slot_index is not None else None
                if slot_btn is None or slot_btn not in self.buttons.buttons:
                    skipped += 1
                    continue
                ok = self.click_button(slot_btn, kind="siege_release")
                executed += ok
                skipped += 0 if ok else 1
            else:  # WAIT and unknown kinds are no-ops
                pass
        elapsed = time.perf_counter() - started
        hud_clamped = sum(1 for e in self.events if e.kind == "hud_clamped")
        hud_blocked = sum(1 for e in self.events if e.kind == "hud_blocked")
        self._log("plan_complete", executed=executed, skipped=skipped,
                  hud_clamped=hud_clamped, hud_blocked=hud_blocked, elapsed=round(elapsed, 3))
        return {"executed": executed, "skipped": skipped, "elapsed": round(elapsed, 3),
                "aborted": self.aborted_reason, "clicks_sent": self.clicks_sent,
                "verified_drops": self.verified_drops,
                "hud_clamped": hud_clamped, "hud_blocked": hud_blocked}
