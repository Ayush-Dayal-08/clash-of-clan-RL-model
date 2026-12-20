"""Phase 7: global F12 emergency stop + focus/bounds abort guard.

Three independent abort sources (blueprint §8 Phase 7 and risk register):

1. **Hotkey** — a global hotkey (default F12) watched by an injectable
   ``HotkeyWatcher``; the default implementation lazily tries the ``keyboard``
   package on the Windows host and degrades to a no-op with a warning on
   headless Linux (tests inject their own watcher or call ``trigger`` directly).
2. **Focus guard** — ``check_bluestacks_focus`` from the root
   ``anomaly_detector.py`` (lazy, injectable): clicking outside BlueStacks is
   aborted immediately.
3. **Bounds guard** — ``check_screen_bounds(x, y)`` before every click.

Every component is injectable so the dry-run tests pass headlessly; nothing
imports Win32 at module import time.
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

DEFAULT_HOTKEY = "f12"


class HotkeyWatcher:
    """Watches a global hotkey; injectable start/stop contract.

    Default implementation: try the ``keyboard`` package (Windows host); on
    headless systems it logs one warning and becomes a no-op — the controller
    still aborts on focus/bounds guards and programmatic ``trigger()`` calls.
    """

    def __init__(self, hotkey: str = DEFAULT_HOTKEY):
        self.hotkey = hotkey
        self._callback: Optional[Callable[[str], None]] = None
        self._handle = None
        self._failed = False

    def start(self, callback: Callable[[str], None]) -> bool:
        self._callback = callback
        try:
            import keyboard  # type: ignore # noqa: PLC0415 - lazy, Windows host
        except ImportError:
            if not self._failed:
                print(f"[emergency_stop] hotkey watcher unavailable (no `keyboard` "
                      f"package); F12 kill switch requires it on the Windows host. "
                      f"Install with: pip install keyboard", file=sys.stderr)
                self._failed = True
            return False
        self._handle = keyboard.add_hotkey(self.hotkey, lambda: self._callback("hotkey"))
        return True

    def stop(self) -> None:
        if self._handle is None:
            return
        try:
            import keyboard  # type: ignore # noqa: PLC0415

            keyboard.remove_hotkey(self._handle)
        except (ImportError, KeyError, ValueError):
            pass
        self._handle = None


class EmergencyStop:
    """Thread-safe kill switch with focus/bounds guards (all injectable)."""

    def __init__(self, hotkey: str = DEFAULT_HOTKEY,
                 watcher: Optional[HotkeyWatcher] = None,
                 check_focus: Optional[Callable[[], bool]] = None,
                 check_bounds: Optional[Callable[[int, int], bool]] = None):
        self.watcher = watcher or HotkeyWatcher(hotkey)
        # default adapters resolve lazily from the root anomaly_detector.py
        self._lazy_check_focus = check_focus
        self._lazy_check_bounds = check_bounds
        self._lock = threading.Lock()
        self._reason: Optional[str] = None
        self._triggered_at: Optional[float] = None
        self.focus_failures = 0
        self.bounds_failures = 0

    # -- wiring -----------------------------------------------------------------
    def _default_check_focus(self) -> bool:
        """Lazy import of the root anomaly_detector (Windows-only module)."""
        if self._lazy_check_focus is not None:
            return bool(self._lazy_check_focus())
        if sys.platform != "win32":
            return True  # headless runs have no BlueStacks to focus
        from ranked_rl._root_seams import anomaly_detector  # noqa: PLC0415
        return bool(anomaly_detector().check_bluestacks_focus())

    def _default_check_bounds(self, x: int, y: int) -> bool:
        if self._lazy_check_bounds is not None:
            return bool(self._lazy_check_bounds(x, y))
        if sys.platform != "win32":
            return True
        from ranked_rl._root_seams import anomaly_detector  # noqa: PLC0415
        return bool(anomaly_detector().check_screen_bounds(x, y))

    # -- lifecycle ------------------------------------------------------------
    def arm(self) -> bool:
        """Install the hotkey watcher; returns True when the hotkey is live."""
        return self.watcher.start(self.trigger)

    def disarm(self) -> None:
        self.watcher.stop()

    # -- state ------------------------------------------------------------------
    @property
    def triggered(self) -> bool:
        with self._lock:
            return self._reason is not None

    @property
    def reason(self) -> Optional[str]:
        with self._lock:
            return self._reason

    def trigger(self, reason: str = "manual") -> None:
        with self._lock:
            if self._reason is None:
                self._reason = reason
                self._triggered_at = time.time()

    # -- guards (called before every input) -------------------------------------
    def focus_ok(self) -> bool:
        if self.triggered:
            return False
        if not self._default_check_focus():
            self.focus_failures += 1
            self.trigger(f"focus lost ({self.focus_failures} consecutive checks)")
            return False
        return True

    def bounds_ok(self, x: int, y: int) -> bool:
        if self.triggered:
            return False
        if not self._default_check_bounds(x, y):
            self.bounds_failures += 1
            self.trigger(f"click out of bounds at ({x}, {y})")
            return False
        return True

    def status(self) -> dict:
        return {"triggered": self.triggered, "reason": self.reason,
                "focus_failures": self.focus_failures,
                "bounds_failures": self.bounds_failures,
                "triggered_at": self._triggered_at}
