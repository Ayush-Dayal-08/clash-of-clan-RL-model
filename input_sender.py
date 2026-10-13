"""
input_sender.py — Low-Level Windows Mouse Input
================================================
Uses ctypes + user32.dll SendInput to inject hardware-level mouse events.
These are indistinguishable from real physical mouse input by any application.
"""

import ctypes
import ctypes.wintypes
import time
import random
import math
import atexit

# Set Windows timer resolution to 1ms to eliminate sleep overhead & lag
try:
    ctypes.windll.winmm.timeBeginPeriod(1)
    atexit.register(lambda: ctypes.windll.winmm.timeEndPeriod(1))
except Exception:
    pass

# ── Windows API Constants ──────────────────────────────────────────────
user32 = ctypes.windll.user32

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_ABSOLUTE = 0x8000


# ── Windows Structures ─────────────────────────────────────────────────
class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_ulong),
        ("union", _INPUT_UNION),
    ]


# ── Helper Functions ───────────────────────────────────────────────────

def get_screen_size():
    """Get primary screen resolution."""
    SM_CXSCREEN = 0
    SM_CYSCREEN = 1
    w = user32.GetSystemMetrics(SM_CXSCREEN)
    h = user32.GetSystemMetrics(SM_CYSCREEN)
    return w, h


def _to_absolute(x, y):
    """Convert screen pixel coordinates to normalized absolute coordinates (0-65535)."""
    screen_w, screen_h = get_screen_size()
    abs_x = int(x * 65536 / screen_w)
    abs_y = int(y * 65536 / screen_h)
    return abs_x, abs_y


def _send_input(input_struct):
    """Send a single INPUT struct to Windows with fallback to mouse_event."""
    result = user32.SendInput(1, ctypes.byref(input_struct), ctypes.sizeof(INPUT))
    if result != 1:
        mi = input_struct.union.mi
        user32.mouse_event(mi.dwFlags, mi.dx, mi.dy, mi.mouseData, 0)


def get_cursor_pos():
    """Get current cursor position."""
    point = ctypes.wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def set_cursor_pos(x, y):
    """Move cursor to absolute screen position."""
    user32.SetCursorPos(int(x), int(y))
    abs_x, abs_y = _to_absolute(x, y)
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.union.mi.dx = abs_x
    inp.union.mi.dy = abs_y
    inp.union.mi.mouseData = 0
    inp.union.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE
    inp.union.mi.time = 0
    inp.union.mi.dwExtraInfo = None
    _send_input(inp)


def mouse_down(x, y, button="left"):
    """Press mouse button down at position."""
    set_cursor_pos(x, y)
    abs_x, abs_y = _to_absolute(x, y)

    flag = MOUSEEVENTF_LEFTDOWN
    if button == "right":
        flag = MOUSEEVENTF_RIGHTDOWN

    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.union.mi.dx = abs_x
    inp.union.mi.dy = abs_y
    inp.union.mi.mouseData = 0
    inp.union.mi.dwFlags = flag | MOUSEEVENTF_ABSOLUTE
    inp.union.mi.time = 0
    inp.union.mi.dwExtraInfo = None
    _send_input(inp)


def mouse_up(x, y, button="left"):
    """Release mouse button at position."""
    abs_x, abs_y = _to_absolute(x, y)

    flag = MOUSEEVENTF_LEFTUP
    if button == "right":
        flag = MOUSEEVENTF_RIGHTUP

    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.union.mi.dx = abs_x
    inp.union.mi.dy = abs_y
    inp.union.mi.mouseData = 0
    inp.union.mi.dwFlags = flag | MOUSEEVENTF_ABSOLUTE
    inp.union.mi.time = 0
    inp.union.mi.dwExtraInfo = None
    _send_input(inp)


# ── Main Click Function ───────────────────────────────────────────────

def send_click(x, y, button="left", hold_ms=None):
    """
    Send a realistic mouse click with variable hold duration + contact slip.

    Args:
        x, y: Screen coordinates to click.
        button: "left" or "right".
        hold_ms: Mouse hold duration in ms. None = auto-randomize (60-130ms typical).

    Returns:
        (press_x, press_y, release_x, release_y) — actual coordinates used.
    """
    if hold_ms is None:
        # Log-normal distribution: positively skewed, matches human finger data
        # Mean ~80ms, with occasional long holds up to 180ms
        hold_ms = random.lognormvariate(math.log(80), 0.25)
        hold_ms = max(40, min(hold_ms, 200))

    # Press down
    mouse_down(x, y, button)

    # Hold for realistic duration
    time.sleep(hold_ms / 1000.0)

    # Contact slip: release 0-2px away (simulates soft finger compression)
    slip_x = x + random.choice([-1, 0, 0, 0, 1])  # Weighted toward 0
    slip_y = y + random.choice([-1, 0, 0, 0, 1])
    mouse_up(slip_x, slip_y, button)

    return x, y, slip_x, slip_y


def send_double_click(x, y, hold_ms=None, gap_ms=None):
    """
    Send a realistic double-click.

    Args:
        x, y: Screen coordinates.
        hold_ms: Per-click hold duration (None = auto).
        gap_ms: Gap between clicks (None = auto 80-150ms).
    """
    if gap_ms is None:
        gap_ms = random.gauss(110, 20)
        gap_ms = max(60, min(gap_ms, 180))

    send_click(x, y, "left", hold_ms)
    time.sleep(gap_ms / 1000.0)
    # Second click with slight position variance
    x2 = x + random.choice([-1, 0, 0, 1])
    y2 = y + random.choice([-1, 0, 0, 1])
    send_click(x2, y2, "left", hold_ms)


def send_hotkey_ctrl_minus(repeat=3, delay_between=0.15):
    """
    Send Ctrl + Minus keyboard shortcut to zoom out in BlueStacks.
    Repeats `repeat` times (default 3) to reach maximum zoom-out limit.
    """
    VK_CONTROL = 0x11
    VK_OEM_MINUS = 0xBD
    KEYEVENTF_KEYUP = 0x0002

    # Press Ctrl down
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    time.sleep(0.05)
    try:
        for _ in range(repeat):
            # Press Minus down & up
            user32.keybd_event(VK_OEM_MINUS, 0, 0, 0)
            time.sleep(0.04)
            user32.keybd_event(VK_OEM_MINUS, 0, KEYEVENTF_KEYUP, 0)
            time.sleep(delay_between)
    finally:
        # Release Ctrl
        user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)

