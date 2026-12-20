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
    abs_x = int(round(x * 65535 / max(1, screen_w - 1)))
    abs_y = int(round(y * 65535 / max(1, screen_h - 1)))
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


def send_right_click(x, y, hold_ms=None):
    """
    Send a realistic right mouse click.

    Args:
        x, y: Screen coordinates to click.
        hold_ms: Mouse hold duration in ms (None = auto-randomized).
    """
    return send_click(x, y, button="right", hold_ms=hold_ms)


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


def send_hotkey_ctrl_plus(repeat=3, delay_between=0.15):
    """
    Send Ctrl + Plus keyboard shortcut to zoom in in BlueStacks.
    Repeats `repeat` times (default 3).
    """
    VK_CONTROL = 0x11
    VK_OEM_PLUS = 0xBB
    KEYEVENTF_KEYUP = 0x0002

    # Press Ctrl down
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    time.sleep(0.05)
    try:
        for _ in range(repeat):
            # Press Plus down & up
            user32.keybd_event(VK_OEM_PLUS, 0, 0, 0)
            time.sleep(0.04)
            user32.keybd_event(VK_OEM_PLUS, 0, KEYEVENTF_KEYUP, 0)
            time.sleep(delay_between)
    finally:
        # Release Ctrl
        user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def send_mouse_wheel(delta_clicks=1, x=None, y=None, hold_ctrl=False, delay_between=0.04):
    """
    Send mouse wheel event at (x, y).
    :param delta_clicks: Positive = forward/up (Zoom In), Negative = backward/down (Zoom Out).
    :param x, y: Position where wheel event is targeted.
    :param hold_ctrl: If True, holds Ctrl modifier during wheel rotation (Universal pinch-to-zoom).
    :param delay_between: Delay between multiple ticks.
    """
    VK_CONTROL = 0x11
    KEYEVENTF_KEYUP = 0x0002
    MOUSEEVENTF_WHEEL = 0x0800
    WHEEL_DELTA = 120

    if x is not None and y is not None and x > 0 and y > 0:
        set_cursor_pos(x, y)
        time.sleep(0.02)

    if hold_ctrl:
        user32.keybd_event(VK_CONTROL, 0, 0, 0)
        time.sleep(0.03)

    try:
        sign = 1 if delta_clicks >= 0 else -1
        ticks = max(1, abs(int(delta_clicks)))
        dw_data = ctypes.c_ulong(ctypes.c_long(sign * WHEEL_DELTA).value)
        for i in range(ticks):
            user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, dw_data, 0)
            if i < ticks - 1 and delay_between > 0:
                time.sleep(delay_between)
    finally:
        if hold_ctrl:
            user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
            time.sleep(0.02)


def send_key_esc(repeat=1, delay_between=0.15):
    """
    Send ESC key to BlueStacks. Deselects active building/wall,
    closes Builder Menu or any open popups cleanly.
    """
    VK_ESCAPE = 0x1B
    KEYEVENTF_KEYUP = 0x0002
    for _ in range(repeat):
        user32.keybd_event(VK_ESCAPE, 0, 0, 0)
        time.sleep(0.04)
        user32.keybd_event(VK_ESCAPE, 0, KEYEVENTF_KEYUP, 0)
        if repeat > 1:
            time.sleep(delay_between)


def send_hotkey_ctrl_shift_1():
    """
    Send Ctrl + Shift + 1 to BlueStacks (Home shortcut).
    Exits the active game to BlueStacks Android home screen.
    """
    VK_CONTROL = 0x11
    VK_SHIFT = 0x10
    VK_KEY_1 = 0x31
    KEYEVENTF_KEYUP = 0x0002

    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    time.sleep(0.04)
    user32.keybd_event(VK_SHIFT, 0, 0, 0)
    time.sleep(0.04)
    try:
        user32.keybd_event(VK_KEY_1, 0, 0, 0)
        time.sleep(0.06)
        user32.keybd_event(VK_KEY_1, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.04)
    finally:
        user32.keybd_event(VK_SHIFT, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.02)
        user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def send_hotkey_ctrl_shift_5():
    """
    Send Ctrl + Shift + 5 to BlueStacks (Recent Apps shortcut).
    Opens the Android task switcher to clear background apps.
    """
    VK_CONTROL = 0x11
    VK_SHIFT = 0x10
    VK_KEY_5 = 0x35
    KEYEVENTF_KEYUP = 0x0002

    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    time.sleep(0.04)
    user32.keybd_event(VK_SHIFT, 0, 0, 0)
    time.sleep(0.04)
    try:
        user32.keybd_event(VK_KEY_5, 0, 0, 0)
        time.sleep(0.06)
        user32.keybd_event(VK_KEY_5, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.04)
    finally:
        user32.keybd_event(VK_SHIFT, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.02)
        user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


# ── Generic Custom Hotkey Engine ──────────────────────────────────────

VK_MAP = {
    # Modifiers (including user shorthand like 'crt', 'sht')
    "ctrl": 0x11, "control": 0x11, "crt": 0x11, "ctl": 0x11, "lctrl": 0xA2, "rctrl": 0xA3,
    "shift": 0x10, "sht": 0x10, "shft": 0x10, "lshift": 0xA0, "rshift": 0xA1,
    "alt": 0x12, "menu": 0x12, "opt": 0x12, "option": 0x12, "lalt": 0xA4, "ralt": 0xA5,
    "win": 0x5B, "windows": 0x5B, "cmd": 0x5B,
    # Navigation & control
    "esc": 0x1B, "escape": 0x1B,
    "enter": 0x0D, "return": 0x0D,
    "space": 0x20, "spacebar": 0x20,
    "tab": 0x09,
    "backspace": 0x08, "back": 0x08,
    "delete": 0x2E, "del": 0x2E,
    "insert": 0x2D, "ins": 0x2D,
    "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pgup": 0x21,
    "pagedown": 0x22, "pgdn": 0x22,
    # Navigation & control (Arrow keys with all standard aliases)
    "up": 0x26, "arrowup": 0x26, "arrow_up": 0x26, "arrow-up": 0x26, "uparrow": 0x26, "up_arrow": 0x26, "up-arrow": 0x26, "↑": 0x26,
    "down": 0x28, "arrowdown": 0x28, "arrow_down": 0x28, "arrow-down": 0x28, "downarrow": 0x28, "down_arrow": 0x28, "down-arrow": 0x28, "↓": 0x28,
    "left": 0x25, "arrowleft": 0x25, "arrow_left": 0x25, "arrow-left": 0x25, "leftarrow": 0x25, "left_arrow": 0x25, "left-arrow": 0x25, "←": 0x25,
    "right": 0x27, "arrowright": 0x27, "arrow_right": 0x27, "arrow-right": 0x27, "rightarrow": 0x27, "right_arrow": 0x27, "right-arrow": 0x27, "→": 0x27,
    "arrow": 0x28, "arrows": 0x28,
    # Symbols & punctuation
    "minus": 0xBD, "-": 0xBD,
    "plus": 0xBB, "=": 0xBB, "+": 0xBB,
    "comma": 0xBC, ",": 0xBC,
    "period": 0xBE, ".": 0xBE,
    "slash": 0xBF, "/": 0xBF,
    "backslash": 0xDC, "\\": 0xDC,
    "semicolon": 0xBA, ";": 0xBA,
    "quote": 0xDE, "'": 0xDE,
    "bracketleft": 0xDB, "[": 0xDB,
    "bracketright": 0xDD, "]": 0xDD,
    "tilde": 0xC0, "`": 0xC0,
}

# Digits 0-9 & Numpad
for _i in range(10):
    VK_MAP[str(_i)] = 0x30 + _i
    VK_MAP[f"numpad{_i}"] = 0x60 + _i

# Letters A-Z
for _i in range(26):
    VK_MAP[chr(ord('a') + _i)] = 0x41 + _i

# Function keys F1-F24
for _i in range(1, 25):
    VK_MAP[f"f{_i}"] = 0x70 + (_i - 1)

# Reverse lookup for display names
VK_NAME_MAP = {
    0x11: "Ctrl", 0x10: "Shift", 0x12: "Alt", 0x5B: "Win",
    0x1B: "Esc", 0x0D: "Enter", 0x20: "Space", 0x09: "Tab",
    0x08: "Backspace", 0x2E: "Delete", 0x24: "Home", 0x23: "End",
    0x21: "PageUp", 0x22: "PageDown",
    0x26: "Up", 0x28: "Down", 0x25: "Left", 0x27: "Right",
    0xBD: "Minus", 0xBB: "Plus",
}
for _i in range(10):
    VK_NAME_MAP[0x30 + _i] = str(_i)
for _i in range(26):
    VK_NAME_MAP[0x41 + _i] = chr(ord('A') + _i)
for _i in range(1, 25):
    VK_NAME_MAP[0x70 + (_i - 1)] = f"F{_i}"

# Extended key set: Windows requires KEYEVENTF_EXTENDEDKEY (0x0001) for arrows and navigation keys
EXTENDED_VKS = {
    0x26,  # VK_UP
    0x28,  # VK_DOWN
    0x25,  # VK_LEFT
    0x27,  # VK_RIGHT
    0x2D,  # VK_INSERT
    0x2E,  # VK_DELETE
    0x24,  # VK_HOME
    0x23,  # VK_END
    0x21,  # VK_PRIOR (PageUp)
    0x22,  # VK_NEXT (PageDown)
    0xA3,  # VK_RCONTROL
    0xA5,  # VK_RMENU (RAlt)
    0x5B,  # VK_LWIN
    0x5C,  # VK_RWIN
    0x5D,  # VK_APPS
    0x6F,  # VK_DIVIDE
}


def parse_hotkey_string(hotkey_str: str):
    """
    Parses a hotkey string (e.g. 'Ctrl + Shift + 5' or 'crt+sht+5' or 'up arrow' or 'arrowup')
    into (modifier_vk_list, main_vk_list).
    """
    if not hotkey_str:
        return [], []

    import re
    s = hotkey_str.strip()
    if s == "+":
        parts = ["plus"]
    else:
        # Normalize composite arrow terms: e.g. "up arrow", "arrow up", "arrow-up" -> "arrowup"
        s = re.sub(r'(?i)\b(?:arrow[\s_-]*up|up[\s_-]*arrow)\b', 'arrowup', s)
        s = re.sub(r'(?i)\b(?:arrow[\s_-]*down|down[\s_-]*arrow)\b', 'arrowdown', s)
        s = re.sub(r'(?i)\b(?:arrow[\s_-]*left|left[\s_-]*arrow)\b', 'arrowleft', s)
        s = re.sub(r'(?i)\b(?:arrow[\s_-]*right|right[\s_-]*arrow)\b', 'arrowright', s)

        # Normalize unicode arrows
        s = s.replace("↑", "arrowup").replace("↓", "arrowdown").replace("←", "arrowleft").replace("→", "arrowright")

        # Preserve isolated/repeated '+' key token before splitting on '+'
        s = re.sub(r'\+\s*\+', '+ plus', s)
        s = re.sub(r'([a-zA-Z0-9])\+\s*$', r'\1+plus', s)
        clean = s.replace("+", " ").replace(",", " ")
        parts = [p.strip().lower() for p in clean.split() if p.strip()]

    modifiers = []
    keys = []
    MODIFIER_VKS = {0x11, 0xA2, 0xA3, 0x10, 0xA0, 0xA1, 0x12, 0xA4, 0xA5, 0x5B}

    for p in parts:
        vk = VK_MAP.get(p)
        if vk is None and len(p) == 1:
            res = user32.VkKeyScanW(ord(p))
            if res != -1:
                vk = res & 0xFF

        if vk is not None:
            if vk in MODIFIER_VKS:
                if vk not in modifiers:
                    modifiers.append(vk)
            else:
                if vk not in keys:
                    keys.append(vk)

    return modifiers, keys


def format_hotkey_string(hotkey_str: str) -> str:
    """Returns a clean canonical representation like 'Ctrl + Shift + 5'."""
    modifiers, keys = parse_hotkey_string(hotkey_str)
    if not modifiers and not keys:
        return hotkey_str.strip() or "None"

    tokens = []
    # Standard order: Ctrl, Shift, Alt, Win
    for m in (0x11, 0x10, 0x12, 0x5B):
        if m in modifiers:
            tokens.append(VK_NAME_MAP.get(m, "Mod"))
    for k in keys:
        tokens.append(VK_NAME_MAP.get(k, f"Key(0x{k:02X})"))

    return " + ".join(tokens)


def send_custom_hotkey(hotkey_str: str, repeat: int = 1, delay_between: float = 0.1) -> bool:
    """
    Sends an arbitrary Windows keyboard shortcut (e.g. 'Ctrl+Shift+5', 'Ctrl+Minus', 'Esc', 'Up', 'Down', 'Left', 'Right').
    Presses modifiers down, triggers the main keys with proper hardware scan codes & extended flags,
    and guarantees modifiers are released.
    :param hotkey_str: Key combination string (e.g., 'ctrl+shift+5', 'esc', 'up', 'down', 'alt+f4')
    :param repeat: Number of times to trigger the key combo
    :param delay_between: Delay in seconds between repetitions
    :return: True if successfully dispatched, False if unparseable
    """
    modifiers, keys = parse_hotkey_string(hotkey_str)
    if not modifiers and not keys:
        return False

    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002

    for r in range(max(1, repeat)):
        # Press all modifiers down
        for mod in modifiers:
            ext = KEYEVENTF_EXTENDEDKEY if mod in EXTENDED_VKS else 0
            sc = user32.MapVirtualKeyW(mod, 0)
            user32.keybd_event(mod, sc, ext, 0)
            time.sleep(0.02)

        try:
            time.sleep(0.03)
            # Press and release main keys with extended flag support
            for key in keys:
                ext = KEYEVENTF_EXTENDEDKEY if key in EXTENDED_VKS else 0
                sc = user32.MapVirtualKeyW(key, 0)
                user32.keybd_event(key, sc, ext, 0)
                time.sleep(0.05)
                user32.keybd_event(key, sc, ext | KEYEVENTF_KEYUP, 0)
                time.sleep(0.03)
        finally:
            # Release modifiers in reverse order
            for mod in reversed(modifiers):
                ext = KEYEVENTF_EXTENDEDKEY if mod in EXTENDED_VKS else 0
                sc = user32.MapVirtualKeyW(mod, 0)
                user32.keybd_event(mod, sc, ext | KEYEVENTF_KEYUP, 0)
                time.sleep(0.02)

        if r < repeat - 1 and delay_between > 0:
            time.sleep(delay_between)

    return True



