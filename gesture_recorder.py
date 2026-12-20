"""
gesture_recorder.py — Exact Screen Movement, Click, Touch & Keystroke Recorder & Replayer
=========================================================================================
Records live user input on screen with millisecond precision using native Win32
Low-Level Hooks (WH_MOUSE_LL + WH_KEYBOARD_LL) with ZERO third-party dependencies,
and replays the exact positions, drags, swipes, scrolls, clicks, and keystrokes.

Features:
- Captures mouse/touch moves, left/right/middle clicks, drags/swipes, scroll wheels,
  and keyboard keys (including modifiers & arrow keys).
- Works across physical mouse, touchpad, touchscreen (Windows pointer-to-mouse),
  and Remote Desktop (RDP) sessions.
- Adaptive move sampling: ultra-smooth high-frequency capture while dragging (100Hz / 2px),
  compact sampling while hovering (40Hz / 6px).
- Safe replay: always releases any held mouse buttons or keys on stop/pause/error,
  honors stop_event and pause_event, supports speed multiplier and BlueStacks offset.
"""

import ctypes
from ctypes import wintypes
import math
import threading
import time
import logging
from typing import List, Dict, Any, Optional, Tuple, Callable

from input_sender import user32, set_cursor_pos

logger = logging.getLogger("GestureRecorder")

# ── Win32 Constants ────────────────────────────────────────────────────

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14

WM_QUIT = 0x0012

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_MOUSEHWHEEL = 0x020E

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

VK_ESCAPE = 0x1B
VK_F9 = 0x78

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x01000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

LLKHF_EXTENDED = 0x01

# Windows Pen/Touch origin signature in dwExtraInfo
MI_WP_SIGNATURE = 0xFF515700
SIGNATURE_MASK = 0xFFFFFF00

# 64-bit safe types
LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

# Configure Win32 function prototypes safely on a dedicated WinDLL handle
_u32 = ctypes.WinDLL("user32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

_u32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
_u32.SetWindowsHookExW.restype = wintypes.HHOOK

_u32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
_u32.CallNextHookEx.restype = LRESULT

_u32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
_u32.UnhookWindowsHookEx.restype = wintypes.BOOL

_u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_u32.GetMessageW.restype = wintypes.BOOL

_u32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
_u32.TranslateMessage.restype = wintypes.BOOL

_u32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
_u32.DispatchMessageW.restype = LRESULT

_u32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u32.PostThreadMessageW.restype = wintypes.BOOL

_k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_k32.GetModuleHandleW.restype = wintypes.HMODULE

_k32.GetCurrentThreadId.argtypes = []
_k32.GetCurrentThreadId.restype = wintypes.DWORD


# ── Event Analysis & Cleanup Utilities ─────────────────────────────────

def clean_recorded_events(
    events: List[Dict[str, Any]],
    trim_trailing_hover: bool = True
) -> List[Dict[str, Any]]:
    """
    Cleans raw recorded events:
    1. Trims leading idle hover moves only if desired? No — keeps initial path,
       but trims trailing idle hover moves after the last click/scroll/key (unless recording is move-only).
    2. Normalizes timestamps so the first event starts at t=0.0.
    3. Ensures any button or key left pressed when Stop was hit gets a matching release event.
    """
    if not events:
        return []

    cleaned = [dict(ev) for ev in events]

    # Check if there are any non-move events (clicks, wheels, keys)
    non_move_indices = [i for i, ev in enumerate(cleaned) if ev.get("e") != "move"]

    if trim_trailing_hover and non_move_indices:
        last_action_idx = non_move_indices[-1]
        cleaned = cleaned[:last_action_idx + 1]

    if not cleaned:
        return []

    # Normalize timestamps so t starts at 0.0
    t0 = float(cleaned[0].get("t", 0.0))
    for ev in cleaned:
        ev["t"] = round(max(0.0, float(ev.get("t", 0.0)) - t0), 4)

    # Ensure balanced button/key releases so replay never leaves anything stuck
    held_btns = set()
    held_keys = {}  # vk -> (sc, ext)
    last_x = int(cleaned[-1].get("x", 0))
    last_y = int(cleaned[-1].get("y", 0))
    last_t = float(cleaned[-1].get("t", 0.0))

    for ev in cleaned:
        etype = ev.get("e")
        if etype in ("ldown", "rdown", "mdown"):
            held_btns.add(etype[0])
        elif etype in ("lup", "rup", "mup"):
            held_btns.discard(etype[0])
        elif etype == "kdown":
            vk = int(ev.get("vk", 0))
            if vk:
                held_keys[vk] = (int(ev.get("sc", 0)), bool(ev.get("ext", False)))
        elif etype == "kup":
            held_keys.pop(int(ev.get("vk", 0)), None)
        if "x" in ev and "y" in ev:
            last_x, last_y = int(ev["x"]), int(ev["y"])

    for btn in list(held_btns):
        last_t = round(last_t + 0.01, 4)
        cleaned.append({"t": last_t, "e": f"{btn}up", "x": last_x, "y": last_y})

    for vk, (sc, ext) in list(held_keys.items()):
        last_t = round(last_t + 0.01, 4)
        ev_up = {"t": last_t, "e": "kup", "vk": vk}
        if sc:
            ev_up["sc"] = sc
        if ext:
            ev_up["ext"] = True
        cleaned.append(ev_up)

    return cleaned


def summarize_recorded_events(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Computes human-readable statistics for a list of recorded gesture events.
    """
    if not events:
        return {
            "count": 0,
            "duration": 0.0,
            "clicks": 0,
            "drags": 0,
            "scrolls": 0,
            "keys": 0,
            "moves": 0,
            "touch_events": 0,
            "first_pos": (0, 0),
            "summary_text": "No gesture recorded yet"
        }

    clicks = 0
    drags = 0
    scrolls = 0
    keys = 0
    moves = 0
    touch_events = 0
    first_pos = (0, 0)
    got_first_pos = False

    btn_down_moves = 0
    btn_is_down = False

    for ev in events:
        etype = ev.get("e", "")
        if not got_first_pos and "x" in ev and "y" in ev:
            first_pos = (int(ev["x"]), int(ev["y"]))
            got_first_pos = True
        if ev.get("touch"):
            touch_events += 1

        if etype in ("ldown", "rdown", "mdown"):
            clicks += 1
            btn_is_down = True
            btn_down_moves = 0
        elif etype in ("lup", "rup", "mup"):
            if btn_is_down and btn_down_moves >= 2:
                drags += 1
            btn_is_down = False
            btn_down_moves = 0
        elif etype == "move":
            moves += 1
            if btn_is_down:
                btn_down_moves += 1
        elif etype in ("wheel", "hwheel"):
            scrolls += 1
        elif etype == "kdown":
            keys += 1

    duration = round(float(events[-1].get("t", 0.0)), 2)
    parts = []
    if clicks:
        parts.append(f"{clicks} click{'s' if clicks != 1 else ''}")
    if drags:
        parts.append(f"{drags} drag{'s' if drags != 1 else ''}")
    if scrolls:
        parts.append(f"{scrolls} scroll{'s' if scrolls != 1 else ''}")
    if keys:
        parts.append(f"{keys} key{'s' if keys != 1 else ''}")
    if not parts and moves:
        parts.append(f"{moves} moves")

    detail = ", ".join(parts) if parts else f"{len(events)} events"
    summary_text = f"{len(events)} events ({detail}) | {duration:.2f}s"

    return {
        "count": len(events),
        "duration": duration,
        "clicks": clicks,
        "drags": drags,
        "scrolls": scrolls,
        "keys": keys,
        "moves": moves,
        "touch_events": touch_events,
        "first_pos": first_pos,
        "summary_text": summary_text
    }


def shift_recorded_events(
    events: List[Dict[str, Any]],
    dx: int = 0,
    dy: int = 0,
    base_x: int = 0,
    base_y: int = 0,
    curr_x: int = 0,
    curr_y: int = 0,
    scale_x: float = 1.0,
    scale_y: float = 1.0
) -> List[Dict[str, Any]]:
    """
    Returns a new list of recorded events with mouse/touch (x, y) adjusted by
    either a simple (dx, dy) shift or proportional window scaling.
    """
    if not events:
        return []
    out = []
    use_scale = (scale_x != 1.0 or scale_y != 1.0 or base_x != 0 or base_y != 0)
    for ev in events:
        nev = dict(ev)
        if "x" in nev and "y" in nev:
            if use_scale:
                nev["x"] = int(round(curr_x + (int(nev["x"]) - base_x) * scale_x))
                nev["y"] = int(round(curr_y + (int(nev["y"]) - base_y) * scale_y))
            else:
                nev["x"] = int(nev["x"]) + int(dx)
                nev["y"] = int(nev["y"]) + int(dy)
        out.append(nev)
    return out


# ── Live Gesture Recorder (WH_MOUSE_LL + WH_KEYBOARD_LL) ───────────────

class GestureRecorder:
    """
    Background Win32 Low-Level Hook recorder capturing exact screen movements,
    clicks, drags, touch swipes, scroll wheels, and keyboard keystrokes.

    Stops cleanly when:
    - stop() is called explicitly (e.g. from floating UI Stop button)
    - ESC or F9 is pressed
    - max_duration_sec is reached
    """

    def __init__(
        self,
        record_keyboard: bool = True,
        record_hover_moves: bool = True,
        stop_keys: Tuple[int, ...] = (VK_ESCAPE, VK_F9),
        ignore_rect_fn: Optional[Callable[[], Optional[Tuple[int, int, int, int]]]] = None,
        on_event_fn: Optional[Callable[[int, float], None]] = None,
        on_stop_fn: Optional[Callable[[List[Dict[str, Any]]], None]] = None,
        max_duration_sec: float = 300.0
    ):
        self.record_keyboard = record_keyboard
        self.record_hover_moves = record_hover_moves
        self.stop_keys = set(stop_keys)
        self.ignore_rect_fn = ignore_rect_fn
        self.on_event_fn = on_event_fn
        self.on_stop_fn = on_stop_fn
        self.max_duration_sec = max_duration_sec

        self._events: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        self._running = False
        self._stop_called = False
        self._thread: Optional[threading.Thread] = None
        self._hook_thread_id: Optional[int] = None
        self._ready_event = threading.Event()

        self._start_time: float = 0.0
        self._last_move_time: float = 0.0
        self._last_move_pos: Tuple[int, int] = (-9999, -9999)
        self._buttons_down: set = set()
        self._ignoring_current_click: bool = False

        # Keep strong references to ctypes callbacks
        self._mouse_proc = None
        self._kbd_proc = None
        self._mouse_hook = None
        self._kbd_hook = None

    @property
    def is_recording(self) -> bool:
        return self._running

    @property
    def elapsed(self) -> float:
        if not self._running or self._start_time <= 0:
            return 0.0
        return max(0.0, time.perf_counter() - self._start_time)

    @property
    def event_count(self) -> int:
        with self._lock:
            return len(self._events)

    def _point_in_ignore_rect(self, x: int, y: int) -> bool:
        if not self.ignore_rect_fn:
            return False
        try:
            rect = self.ignore_rect_fn()
            if rect and len(rect) == 4:
                x1, y1, x2, y2 = rect
                return (x1 <= x <= x2) and (y1 <= y <= y2)
        except Exception:
            pass
        return False

    def _append_event(self, ev: Dict[str, Any]):
        with self._lock:
            self._events.append(ev)
            cnt = len(self._events)
        if self.on_event_fn:
            try:
                self.on_event_fn(cnt, ev.get("t", 0.0))
            except Exception:
                pass

    def start(self) -> bool:
        """Starts the low-level input hook thread."""
        if self._running:
            return True
        self._events = []
        self._buttons_down.clear()
        self._ignoring_current_click = False
        self._stop_called = False
        self._last_move_time = 0.0
        self._last_move_pos = (-9999, -9999)
        self._ready_event.clear()
        self._running = True
        self._start_time = time.perf_counter()

        self._thread = threading.Thread(target=self._hook_loop, daemon=True)
        self._thread.start()
        self._ready_event.wait(timeout=2.0)
        return self._running

    def stop(self) -> List[Dict[str, Any]]:
        """Stops recording, unhooks cleanly, and returns cleaned events."""
        if self._stop_called:
            with self._lock:
                return clean_recorded_events(self._events)
        self._stop_called = True
        self._running = False

        tid = self._hook_thread_id
        if tid:
            try:
                _u32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
            except Exception:
                pass

        if self._thread and self._thread.is_alive() and threading.current_thread() != self._thread:
            self._thread.join(timeout=1.5)

        with self._lock:
            cleaned = clean_recorded_events(self._events)

        if self.on_stop_fn:
            cb = self.on_stop_fn
            self.on_stop_fn = None  # Fire once
            try:
                cb(cleaned)
            except Exception as ex:
                logger.debug(f"on_stop_fn callback error: {ex}")

        return cleaned

    def _hook_loop(self):
        self._hook_thread_id = _k32.GetCurrentThreadId()

        def mouse_callback(nCode, wParam, lParam):
            try:
                if nCode >= 0 and self._running:
                    now = time.perf_counter()
                    elapsed = round(now - self._start_time, 4)

                    if elapsed >= self.max_duration_sec:
                        threading.Thread(target=self.stop, daemon=True).start()
                        return _u32.CallNextHookEx(self._mouse_hook, nCode, wParam, lParam)

                    info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    x = int(info.pt.x)
                    y = int(info.pt.y)
                    is_touch = ((int(info.dwExtraInfo) & SIGNATURE_MASK) == MI_WP_SIGNATURE)

                    if wParam == WM_MOUSEMOVE:
                        if not self._ignoring_current_click:
                            is_dragging = len(self._buttons_down) > 0
                            if is_dragging or self.record_hover_moves:
                                min_dt = 0.010 if is_dragging else 0.025
                                min_px = 2 if is_dragging else 6
                                dx = abs(x - self._last_move_pos[0])
                                dy = abs(y - self._last_move_pos[1])
                                if (now - self._last_move_time) >= min_dt and (dx >= min_px or dy >= min_px):
                                    self._last_move_time = now
                                    self._last_move_pos = (x, y)
                                    ev = {"t": elapsed, "e": "move", "x": x, "y": y}
                                    if is_touch:
                                        ev["touch"] = True
                                    self._append_event(ev)

                    elif wParam == WM_LBUTTONDOWN:
                        if self._point_in_ignore_rect(x, y):
                            self._ignoring_current_click = True
                        else:
                            self._ignoring_current_click = False
                            self._buttons_down.add("l")
                            self._last_move_time = now
                            self._last_move_pos = (x, y)
                            ev = {"t": elapsed, "e": "ldown", "x": x, "y": y}
                            if is_touch:
                                ev["touch"] = True
                            self._append_event(ev)

                    elif wParam == WM_LBUTTONUP:
                        if self._ignoring_current_click:
                            self._ignoring_current_click = False
                        else:
                            self._buttons_down.discard("l")
                            self._last_move_time = now
                            self._last_move_pos = (x, y)
                            ev = {"t": elapsed, "e": "lup", "x": x, "y": y}
                            if is_touch:
                                ev["touch"] = True
                            self._append_event(ev)

                    elif wParam == WM_RBUTTONDOWN:
                        if not self._point_in_ignore_rect(x, y):
                            self._buttons_down.add("r")
                            self._append_event({"t": elapsed, "e": "rdown", "x": x, "y": y})

                    elif wParam == WM_RBUTTONUP:
                        if "r" in self._buttons_down:
                            self._buttons_down.discard("r")
                            self._append_event({"t": elapsed, "e": "rup", "x": x, "y": y})

                    elif wParam == WM_MBUTTONDOWN:
                        if not self._point_in_ignore_rect(x, y):
                            self._buttons_down.add("m")
                            self._append_event({"t": elapsed, "e": "mdown", "x": x, "y": y})

                    elif wParam == WM_MBUTTONUP:
                        if "m" in self._buttons_down:
                            self._buttons_down.discard("m")
                            self._append_event({"t": elapsed, "e": "mup", "x": x, "y": y})

                    elif wParam in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
                        if not self._point_in_ignore_rect(x, y):
                            delta = ctypes.c_short((int(info.mouseData) >> 16) & 0xFFFF).value
                            etype = "wheel" if wParam == WM_MOUSEWHEEL else "hwheel"
                            self._append_event({"t": elapsed, "e": etype, "x": x, "y": y, "d": int(delta)})
            except Exception as ex:
                logger.debug(f"mouse_callback error: {ex}")
            return _u32.CallNextHookEx(self._mouse_hook, nCode, wParam, lParam)

        def kbd_callback(nCode, wParam, lParam):
            try:
                if nCode >= 0 and self._running:
                    info = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    vk = int(info.vkCode)
                    sc = int(info.scanCode)
                    ext = bool(info.flags & LLKHF_EXTENDED)

                    # Stop hotkey check (ESC or F9) — do not record stop key!
                    if vk in self.stop_keys:
                        if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                            threading.Thread(target=self.stop, daemon=True).start()
                        return _u32.CallNextHookEx(self._kbd_hook, nCode, wParam, lParam)

                    if self.record_keyboard:
                        elapsed = round(time.perf_counter() - self._start_time, 4)
                        if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                            ev = {"t": elapsed, "e": "kdown", "vk": vk}
                            if sc:
                                ev["sc"] = sc
                            if ext:
                                ev["ext"] = True
                            self._append_event(ev)
                        elif wParam in (WM_KEYUP, WM_SYSKEYUP):
                            ev = {"t": elapsed, "e": "kup", "vk": vk}
                            if sc:
                                ev["sc"] = sc
                            if ext:
                                ev["ext"] = True
                            self._append_event(ev)
            except Exception as ex:
                logger.debug(f"kbd_callback error: {ex}")
            return _u32.CallNextHookEx(self._kbd_hook, nCode, wParam, lParam)

        self._mouse_proc = HOOKPROC(mouse_callback)
        self._kbd_proc = HOOKPROC(kbd_callback)

        h_mod = _k32.GetModuleHandleW(None)
        self._mouse_hook = _u32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc, h_mod, 0)
        self._kbd_hook = _u32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kbd_proc, h_mod, 0)

        if not self._mouse_hook and not self._kbd_hook:
            logger.error(f"Failed to install input hooks (err={ctypes.get_last_error()})")
            self._running = False
            self._ready_event.set()
            return

        self._ready_event.set()

        msg = wintypes.MSG()
        while self._running:
            ret = _u32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret == 0 or ret == -1:
                break
            _u32.TranslateMessage(ctypes.byref(msg))
            _u32.DispatchMessageW(ctypes.byref(msg))

        # Clean up hooks on the same thread that created them
        if self._mouse_hook:
            _u32.UnhookWindowsHookEx(self._mouse_hook)
            self._mouse_hook = None
        if self._kbd_hook:
            _u32.UnhookWindowsHookEx(self._kbd_hook)
            self._kbd_hook = None


# ── Exact Gesture Replayer ─────────────────────────────────────────────

def _dispatch_single_event(
    ev: Dict[str, Any],
    offset_x: int,
    offset_y: int,
    held_buttons: set,
    held_keys: Dict[int, Tuple[int, bool]]
):
    """Dispatches a single recorded mouse/touch/keyboard event via Win32 user32."""
    etype = ev.get("e", "")

    if etype == "move":
        x = int(ev["x"]) + offset_x
        y = int(ev["y"]) + offset_y
        set_cursor_pos(x, y)

    elif etype == "ldown":
        x = int(ev["x"]) + offset_x
        y = int(ev["y"]) + offset_y
        set_cursor_pos(x, y)
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        held_buttons.add("l")

    elif etype == "lup":
        x = int(ev["x"]) + offset_x
        y = int(ev["y"]) + offset_y
        set_cursor_pos(x, y)
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        held_buttons.discard("l")

    elif etype == "rdown":
        x = int(ev["x"]) + offset_x
        y = int(ev["y"]) + offset_y
        set_cursor_pos(x, y)
        user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
        held_buttons.add("r")

    elif etype == "rup":
        x = int(ev["x"]) + offset_x
        y = int(ev["y"]) + offset_y
        set_cursor_pos(x, y)
        user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
        held_buttons.discard("r")

    elif etype == "mdown":
        x = int(ev["x"]) + offset_x
        y = int(ev["y"]) + offset_y
        set_cursor_pos(x, y)
        user32.mouse_event(MOUSEEVENTF_MIDDLEDOWN, 0, 0, 0, 0)
        held_buttons.add("m")

    elif etype == "mup":
        x = int(ev["x"]) + offset_x
        y = int(ev["y"]) + offset_y
        set_cursor_pos(x, y)
        user32.mouse_event(MOUSEEVENTF_MIDDLEUP, 0, 0, 0, 0)
        held_buttons.discard("m")

    elif etype in ("wheel", "hwheel"):
        x = int(ev["x"]) + offset_x
        y = int(ev["y"]) + offset_y
        delta = int(ev.get("d", 0))
        set_cursor_pos(x, y)
        dw_data = ctypes.c_ulong(ctypes.c_long(delta).value)
        flag = MOUSEEVENTF_WHEEL if etype == "wheel" else MOUSEEVENTF_HWHEEL
        user32.mouse_event(flag, 0, 0, dw_data, 0)

    elif etype == "kdown":
        vk = int(ev.get("vk", 0))
        sc = int(ev.get("sc", 0))
        ext = bool(ev.get("ext", False))
        if vk:
            flags = KEYEVENTF_EXTENDEDKEY if ext else 0
            user32.keybd_event(vk, sc, flags, 0)
            held_keys[vk] = (sc, ext)

    elif etype == "kup":
        vk = int(ev.get("vk", 0))
        sc = int(ev.get("sc", 0))
        ext = bool(ev.get("ext", False))
        if vk:
            flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if ext else 0)
            user32.keybd_event(vk, sc, flags, 0)
            held_keys.pop(vk, None)


def _release_all_held(held_buttons: set, held_keys: Dict[int, Tuple[int, bool]]):
    """Guarantees all held mouse buttons and keyboard keys are safely released."""
    btn_up_map = {
        "l": MOUSEEVENTF_LEFTUP,
        "r": MOUSEEVENTF_RIGHTUP,
        "m": MOUSEEVENTF_MIDDLEUP,
    }
    for btn in list(held_buttons):
        try:
            flag = btn_up_map.get(btn)
            if flag:
                user32.mouse_event(flag, 0, 0, 0, 0)
        except Exception:
            pass
    held_buttons.clear()

    for vk, (sc, ext) in list(held_keys.items()):
        try:
            flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if ext else 0)
            user32.keybd_event(vk, sc, flags, 0)
        except Exception:
            pass
    held_keys.clear()


def replay_recorded_events(
    events: List[Dict[str, Any]],
    speed: float = 1.0,
    repeat: int = 1,
    offset_x: int = 0,
    offset_y: int = 0,
    delay_between_repeats: float = 0.25,
    stop_event: Optional[Any] = None,
    pause_event: Optional[Any] = None,
    logger_fn: Optional[Callable[[str], None]] = None
) -> Dict[str, Any]:
    """
    Replays recorded mouse/touch movements, clicks, drags, scrolls, and keystrokes
    with exact timing (scaled by `speed`).

    :param events: List of recorded event dicts.
    :param speed: Playback speed multiplier (1.0 = exact original speed, 2.0 = 2x faster, 0.5 = half speed).
    :param repeat: Number of times to replay the recorded gesture.
    :param offset_x, offset_y: Optional coordinate offset applied to all mouse/touch positions.
    :param delay_between_repeats: Pause in seconds between repetitions.
    :param stop_event: Optional threading.Event; when set, aborts replay cleanly.
    :param pause_event: Optional threading.Event; when cleared (not set), pauses replay cleanly.
    :param logger_fn: Optional logging callable.
    :return: Summary dictionary with execution details.
    """
    log = logger_fn or (lambda msg: None)

    if not events:
        log("⚠️ No recorded events to replay.")
        return {
            "success": False,
            "stopped": False,
            "events_replayed": 0,
            "repeats_completed": 0,
            "reason": "No recorded events"
        }

    spd = max(0.1, min(10.0, float(speed or 1.0)))
    reps = max(1, int(repeat or 1))
    base_t = float(events[0].get("t", 0.0))

    total_replayed = 0
    repeats_done = 0
    was_stopped = False

    held_buttons: set = set()
    held_keys: Dict[int, Tuple[int, bool]] = {}

    try:
        for r in range(reps):
            if stop_event and stop_event.is_set():
                was_stopped = True
                break

            start_wall = time.perf_counter()
            paused_accum = 0.0

            for ev in events:
                if stop_event and stop_event.is_set():
                    was_stopped = True
                    break

                # Wait until exact target timestamp (respecting pause & stop)
                target_rel = max(0.0, (float(ev.get("t", 0.0)) - base_t) / spd)
                while True:
                    if stop_event and stop_event.is_set():
                        was_stopped = True
                        break
                    if pause_event and not pause_event.is_set():
                        pause_t0 = time.perf_counter()
                        while not pause_event.is_set():
                            if stop_event and stop_event.is_set():
                                was_stopped = True
                                break
                            time.sleep(0.05)
                        paused_accum += (time.perf_counter() - pause_t0)
                        if was_stopped:
                            break
                    elapsed = (time.perf_counter() - start_wall) - paused_accum
                    remaining = target_rel - elapsed
                    if remaining <= 0.001:
                        break
                    time.sleep(min(remaining, 0.02))

                if was_stopped:
                    break

                _dispatch_single_event(ev, offset_x, offset_y, held_buttons, held_keys)
                total_replayed += 1

            # Release any held inputs at end of each repeat
            _release_all_held(held_buttons, held_keys)

            if was_stopped:
                break

            repeats_done += 1
            if r < reps - 1 and delay_between_repeats > 0:
                el = 0.0
                while el < delay_between_repeats:
                    if stop_event and stop_event.is_set():
                        was_stopped = True
                        break
                    time.sleep(min(0.05, delay_between_repeats - el))
                    el += 0.05
    finally:
        # Guaranteed cleanup even on exception or abrupt stop
        _release_all_held(held_buttons, held_keys)

    return {
        "success": (not was_stopped) and (total_replayed > 0),
        "stopped": was_stopped,
        "events_replayed": total_replayed,
        "repeats_completed": repeats_done,
        "speed": spd
    }
