"""
anomaly_detector.py — Beep Alert System & Safety Checks
========================================================
Monitors for unexpected events during auto-clicking:
- BlueStacks window focus checks
- Screen bounds validation
- Pixel color verification (popup detection)
- Post-click verification
- Configurable beep alerts using winsound
"""

import ctypes
import time
import winsound
import threading

user32 = ctypes.windll.user32


# ── Beep Functions ─────────────────────────────────────────────────────

def beep_warning(count=3, freq=1000, duration_ms=200, gap_ms=150):
    """Short warning beeps — something needs attention (e.g., focus lost)."""
    for i in range(count):
        winsound.Beep(freq, duration_ms)
        if i < count - 1:
            time.sleep(gap_ms / 1000)


def beep_critical(count=5, freq=2000, duration_ms=100, gap_ms=50):
    """Rapid critical beeps — something is very wrong (e.g., window closed)."""
    for i in range(count):
        winsound.Beep(freq, duration_ms)
        if i < count - 1:
            time.sleep(gap_ms / 1000)


def beep_info(freq=800, duration_ms=400):
    """Single informational beep (e.g., sequence started/stopped)."""
    winsound.Beep(freq, duration_ms)


def beep_success(freq=1200, duration_ms=200):
    """Short high-pitched beep — success/confirmation."""
    winsound.Beep(freq, duration_ms)


def beep_async(beep_func, *args, **kwargs):
    """Run a beep function in a background thread (non-blocking)."""
    t = threading.Thread(target=beep_func, args=args, kwargs=kwargs, daemon=True)
    t.start()
    return t


import os

# ── BlueStacks Focus Check ────────────────────────────────────────────

def get_foreground_window_info():
    """Get the hwnd, title, and pid of the currently active foreground window."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0, "", 0

    pid = ctypes.c_ulong(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

    # Resolve root parent window in case an internal rendering control is focused
    root_hwnd = user32.GetAncestor(hwnd, 2)  # GA_ROOT = 2
    active_hwnd = root_hwnd if root_hwnd else hwnd

    length = user32.GetWindowTextLengthW(active_hwnd)
    if length == 0:
        return active_hwnd, "", pid.value
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(active_hwnd, buf, length + 1)
    return active_hwnd, buf.value, pid.value


def get_foreground_window_title():
    """Get the title of the currently active foreground window."""
    _, title, _ = get_foreground_window_info()
    return title


def check_bluestacks_focus():
    """
    Check if BlueStacks is the active foreground window.
    Excludes our own Auto-Clicker window and checks process/parent windows.

    Returns:
        True if BlueStacks is focused, False otherwise.
    """
    hwnd, title, pid = get_foreground_window_info()
    if not hwnd:
        return False

    # 1. Ignore if our own Auto-Clicker or helper tools are the active window
    if pid == os.getpid():
        return False
    title_lower = title.lower()
    if any(k in title_lower for k in ["auto-clicker", "loot tracker", "wall dumper", "test suite"]):
        return False

    # 2. Check process image name (in case game title e.g. 'clash of clan gameing face' replaces BlueStacks title)
    try:
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32
        h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if h_proc:
            exe_buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(1024)
            if kernel32.QueryFullProcessImageNameW(h_proc, 0, exe_buf, ctypes.byref(size)):
                exe_name = os.path.basename(exe_buf.value).lower()
                kernel32.CloseHandle(h_proc)
                if any(k in exe_name for k in ["hd-player", "bluestacks", "bsplayer"]):
                    return True
            else:
                kernel32.CloseHandle(h_proc)
    except Exception:
        pass

    # 3. Check title keywords (excluding non-emulator processes)
    bluestacks_keywords = ["bluestacks", "hd-player", "bluestacks app player"]
    if any(kw in title_lower for kw in bluestacks_keywords):
        return True

    return False


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


def find_bluestacks_window():
    """
    Find the BlueStacks main top-level window handle.
    Bulletproof detection:
    - Never picks Python helper windows (HUD, Loot Tracker, Auto-Clicker)
    - Never picks Windows Explorer or browser windows named 'bluestacks'
    - Specifically matches hd-player.exe / bluestacks.exe processes
    - Handles custom instance names (e.g. 'clash of clan gameing face')
    - Requires genuine game window dimensions (w >= 640 and h >= 400)
    - Selects the largest viewport window if multiple handles exist
    - Enumerates interactive desktop directly via EnumDesktopWindows (works with Tkinter)
    """
    candidates = []
    current_pid = os.getpid()
    kernel32 = ctypes.windll.kernel32

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def enum_callback(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd) or user32.GetParent(hwnd) != 0:
            return True

        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == current_pid:
            return True

        # Resolve process image name
        exe_name = ""
        try:
            h_proc = kernel32.OpenProcess(0x1000, False, pid.value)
            if h_proc:
                exe_buf = ctypes.create_unicode_buffer(1024)
                size = ctypes.c_ulong(1024)
                if kernel32.QueryFullProcessImageNameW(h_proc, 0, exe_buf, ctypes.byref(size)):
                    exe_name = os.path.basename(exe_buf.value).lower()
                kernel32.CloseHandle(h_proc)
        except Exception:
            pass

        # Exclude known non-emulator processes immediately
        if any(bad in exe_name for bad in [
            "python", "explorer", "chrome", "msedge", "firefox", "brave", "opera",
            "discord", "notepad", "code", "antigravity", "cmd", "conhost", "powershell", "windowsterminal"
        ]):
            return True

        length = user32.GetWindowTextLengthW(hwnd)
        title = ""
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value

        title_lower = title.lower()
        # Exclude our own project tool windows
        if any(tool in title_lower for tool in ["auto-clicker", "loot tracker", "wall dumper", "test suite", "overlay"]):
            return True

        rect = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        w = rect.right - rect.left
        h = rect.bottom - rect.top

        # Real game window must have substantial resolution
        if w < 640 or h < 400:
            return True

        is_bs = any(k in exe_name for k in ["hd-player", "bluestacks", "bsplayer"])
        if not is_bs and any(k in title_lower for k in ["bluestacks", "hd-player", "clash of clan"]):
            is_bs = True

        if not is_bs:
            class_buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, class_buf, 256)
            c_name = class_buf.value.lower()
            if any(cn in c_name for cn in ["qt5qwindowicon", "qt6qwindowicon", "bluestacksapp"]):
                is_bs = True

        if is_bs:
            candidates.append((w * h, hwnd, (rect.left, rect.top, w, h)))

        return True

    h_desk = None
    try:
        h_desk = user32.OpenInputDesktop(0, False, 0x01FF)
    except Exception:
        pass

    if h_desk:
        user32.EnumDesktopWindows(h_desk, enum_callback, 0)
        try:
            user32.CloseDesktop(h_desk)
        except Exception:
            pass
    else:
        user32.EnumWindows(enum_callback, 0)

    global _last_bluestacks_hwnd, _last_bluestacks_rect
    if candidates:
        # Pick the window with the largest screen area (main emulator viewport)
        candidates.sort(key=lambda c: c[0], reverse=True)
        _last_bluestacks_hwnd = candidates[0][1]
        _last_bluestacks_rect = candidates[0][2]
        return _last_bluestacks_hwnd
    _last_bluestacks_hwnd = None
    _last_bluestacks_rect = None
    return None


_last_bluestacks_hwnd = None
_last_bluestacks_rect = None


def get_window_rect(hwnd):
    """
    Get (x, y, width, height) of a window.
    Always queries live Win32 GetWindowRect so position shifts and resizes are detected immediately.
    Returns None if hwnd is invalid.
    """
    global _last_bluestacks_rect, _last_bluestacks_hwnd
    if not hwnd:
        return None
    rect = RECT()
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w >= 200 and h >= 200:
            if hwnd == _last_bluestacks_hwnd:
                _last_bluestacks_rect = (rect.left, rect.top, w, h)
            return rect.left, rect.top, w, h

    # If direct query failed (e.g. desktop isolation), fallback to cached rect from discovery
    if _last_bluestacks_rect and (_last_bluestacks_hwnd == hwnd or not hwnd):
        return _last_bluestacks_rect

    return None


def move_window_to(hwnd, x, y, w, h):
    """
    Move and resize a window to the specified screen coordinates and size.
    Returns True if successful, False otherwise.
    """
    if not hwnd:
        return False
    return bool(user32.MoveWindow(hwnd, int(x), int(y), int(w), int(h), True))


def get_bluestacks_rect():
    """
    Get current (x, y, w, h) of the BlueStacks window if running.
    Always returns the live screen coordinates of the window.
    Returns None if BlueStacks is not found.
    """
    hwnd = find_bluestacks_window()
    if hwnd:
        rect = get_window_rect(hwnd)
        if rect:
            return rect
    global _last_bluestacks_rect
    if _last_bluestacks_rect:
        return _last_bluestacks_rect
    return None


def is_bluestacks_running():
    """Check if BlueStacks window exists (even if not focused)."""
    return find_bluestacks_window() is not None


def focus_bluestacks_window():
    """Brings BlueStacks window to foreground if running."""
    hwnd = find_bluestacks_window()
    if hwnd:
        try:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            return True
        except Exception:
            pass
    return False


# ── Screen Bounds Check ───────────────────────────────────────────────

def check_screen_bounds(x, y):
    """
    Check if coordinates are within the screen boundaries.

    Returns:
        True if within bounds, False if off-screen.
    """
    SM_CXSCREEN = 0
    SM_CYSCREEN = 1
    screen_w = user32.GetSystemMetrics(SM_CXSCREEN)
    screen_h = user32.GetSystemMetrics(SM_CYSCREEN)
    return 0 <= x < screen_w and 0 <= y < screen_h


# ── Pixel Color Functions ─────────────────────────────────────────────

def get_pixel_color(x, y):
    """
    Get the RGB color of a pixel at screen coordinates.

    Returns:
        (R, G, B) tuple.
    """
    hdc = user32.GetDC(0)
    gdi32 = ctypes.windll.gdi32
    color = gdi32.GetPixel(hdc, x, y)
    user32.ReleaseDC(0, hdc)

    if color == -1:  # CLR_INVALID
        return (0, 0, 0)

    # Windows GetPixel returns COLORREF (0x00BBGGRR)
    r = color & 0xFF
    g = (color >> 8) & 0xFF
    b = (color >> 16) & 0xFF
    return (r, g, b)


def rgb_to_hsv(r, g, b):
    """
    Convert RGB (0-255 each) to HSV (Hue 0-360, Saturation 0.0-1.0, Value 0.0-1.0).
    """
    rn, gn, bn = r / 255.0, g / 255.0, b / 255.0
    cmax = max(rn, gn, bn)
    cmin = min(rn, gn, bn)
    diff = cmax - cmin

    if diff == 0:
        h = 0.0
    elif cmax == rn:
        h = (60.0 * ((gn - bn) / diff) + 360.0) % 360.0
    elif cmax == gn:
        h = (60.0 * ((bn - rn) / diff) + 120.0) % 360.0
    else:
        h = (60.0 * ((rn - gn) / diff) + 240.0) % 360.0

    s = 0.0 if cmax == 0 else diff / cmax
    v = cmax
    return h, s, v


def color_name_hint(r, g, b):
    """
    Return a friendly color name hint for logs and UI previews.
    Safe for Windows cp1252 console outputs.
    """
    h, s, v = rgb_to_hsv(r, g, b)
    if v < 0.15:
        return "[Dark/Black]"
    if s < 0.15:
        return "[White/Light]" if v > 0.75 else "[Gray]"
    if 345 <= h or h < 15:
        return "[Red]"
    if 15 <= h < 45:
        return "[Orange]"
    if 45 <= h < 70:
        return "[Yellow/Gold]"
    if 70 <= h < 165:
        return "[Green]"
    if 165 <= h < 260:
        return "[Blue/Cyan]"
    if 260 <= h < 315:
        return "[Purple]"
    return "[Pink]"


def sample_patch_dominant_color(x, y, radius=2):
    """
    Sample a (2r+1)x(2r+1) patch (e.g. 5x5 = 25 pixels) around (x, y)
    and return the median RGB color. This eliminates accidental single-pixel
    noise, font antialiasing, or edge artifacts during capture.
    """
    hdc = user32.GetDC(0)
    gdi32 = ctypes.windll.gdi32
    try:
        pixels = []
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                col = gdi32.GetPixel(hdc, x + dx, y + dy)
                if col != -1:
                    r = col & 0xFF
                    g = (col >> 8) & 0xFF
                    b = (col >> 16) & 0xFF
                    pixels.append((r, g, b))
        if not pixels:
            return get_pixel_color(x, y)
        med_r = sorted(p[0] for p in pixels)[len(pixels) // 2]
        med_g = sorted(p[1] for p in pixels)[len(pixels) // 2]
        med_b = sorted(p[2] for p in pixels)[len(pixels) // 2]
        return (med_r, med_g, med_b)
    finally:
        user32.ReleaseDC(0, hdc)


def match_single_color(actual, ref, tolerance=30, mode="rgb_hue"):
    """
    Compare two RGB colors using tolerance and optional Hue invariance.

    Modes:
        'rgb': Strict per-channel max diff <= tolerance.
        'hue': Checks Hue angle diff <= 25° (ignores brightness & light sheen).
        'rgb_hue': Matches if RGB passes OR if Hue matches with healthy saturation.

    Returns:
        (matched: bool, max_diff: int, info: str)
    """
    diffs = [abs(a - e) for a, e in zip(actual, ref)]
    max_diff = max(diffs)

    # 1. Direct RGB tolerance
    if max_diff <= tolerance:
        return True, max_diff, "rgb_ok"

    # 2. Perceptual Hue matching (immune to game lighting sheens & brightness pulses)
    if mode in ("hue", "rgb_hue"):
        h_a, s_a, v_a = rgb_to_hsv(*actual)
        h_r, s_r, v_r = rgb_to_hsv(*ref)

        # Only apply hue matching if reference has noticeable color (not gray/white)
        if s_r >= 0.20:
            h_diff = min(abs(h_a - h_r), 360.0 - abs(h_a - h_r))
            if h_diff <= 25.0 and s_a >= 0.18 and v_a >= 0.20:
                return True, max_diff, f"hue_ok({h_diff:.1f}deg)"

    return False, max_diff, "mismatch"


def check_pixel_in_radius(x, y, reference_rgb, tolerance=30, radius=5, mode="rgb_hue"):
    """
    Bulletproof pixel check: inspects (x, y) and searches up to +/- radius pixels.
    Solves 1-3px BlueStacks window misalignments and coordinates landing on text edges.

    Returns:
        (matched: bool, best_diff: int, best_coord: (px, py), info: str)
    """
    if reference_rgb is None:
        return True, 0, (x, y), "no_ref"

    hdc = user32.GetDC(0)
    gdi32 = ctypes.windll.gdi32
    try:
        # Step 1: Center pixel test (fast path)
        c_center = gdi32.GetPixel(hdc, x, y)
        if c_center != -1:
            center_rgb = (c_center & 0xFF, (c_center >> 8) & 0xFF, (c_center >> 16) & 0xFF)
            m, diff, info = match_single_color(center_rgb, reference_rgb, tolerance, mode)
            if m:
                return True, diff, (x, y), f"center_{info}"
            best_diff = diff
            best_coord = (x, y)
            best_info = info
        else:
            best_diff = 999
            best_coord = (x, y)
            best_info = "invalid_dc"

        if radius <= 0:
            return False, best_diff, best_coord, best_info

        # Step 2: Search surrounding neighborhood in concentric square rings
        # Fast path: capture the (2*radius + 1) x (2*radius + 1) patch in a single BitBlt call
        try:
            from resource_tracker import capture_screen_rect
            patch = capture_screen_rect(x - radius, y - radius, 2 * radius + 1, 2 * radius + 1)
        except Exception:
            patch = None

        if patch is not None and patch.shape[0] == (2 * radius + 1) and patch.shape[1] == (2 * radius + 1):
            for r in range(1, radius + 1):
                # Top and bottom edges of ring r
                for dx in range(-r, r + 1):
                    for dy in (-r, r):
                        px, py = x + dx, y + dy
                        b, g, r_val = patch[dy + radius, dx + radius]
                        cur_rgb = (int(r_val), int(g), int(b))
                        m, diff, info = match_single_color(cur_rgb, reference_rgb, tolerance, mode)
                        if diff < best_diff:
                            best_diff = diff
                            best_coord = (px, py)
                            best_info = info
                        if m:
                            return True, diff, (px, py), f"radius_{r}px_{info}"

                # Left and right edges of ring r
                for dy in range(-r + 1, r):
                    for dx in (-r, r):
                        px, py = x + dx, y + dy
                        b, g, r_val = patch[dy + radius, dx + radius]
                        cur_rgb = (int(r_val), int(g), int(b))
                        m, diff, info = match_single_color(cur_rgb, reference_rgb, tolerance, mode)
                        if diff < best_diff:
                            best_diff = diff
                            best_coord = (px, py)
                            best_info = info
                        if m:
                            return True, diff, (px, py), f"radius_{r}px_{info}"
        else:
            # Fallback to direct GetPixel if memory capture is unavailable
            for r in range(1, radius + 1):
                # Top and bottom edges of ring r
                for dx in range(-r, r + 1):
                    for dy in (-r, r):
                        px, py = x + dx, y + dy
                        c = gdi32.GetPixel(hdc, px, py)
                        if c == -1:
                            continue
                        cur_rgb = (c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF)
                        m, diff, info = match_single_color(cur_rgb, reference_rgb, tolerance, mode)
                        if diff < best_diff:
                            best_diff = diff
                            best_coord = (px, py)
                            best_info = info
                        if m:
                            return True, diff, (px, py), f"radius_{r}px_{info}"

                # Left and right edges of ring r
                for dy in range(-r + 1, r):
                    for dx in (-r, r):
                        px, py = x + dx, y + dy
                        c = gdi32.GetPixel(hdc, px, py)
                        if c == -1:
                            continue
                        cur_rgb = (c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF)
                        m, diff, info = match_single_color(cur_rgb, reference_rgb, tolerance, mode)
                        if diff < best_diff:
                            best_diff = diff
                            best_coord = (px, py)
                            best_info = info
                        if m:
                            return True, diff, (px, py), f"radius_{r}px_{info}"

        return False, best_diff, best_coord, best_info
    finally:
        user32.ReleaseDC(0, hdc)


def check_pixel_color(x, y, reference_rgb, tolerance=30):
    """
    Check if pixel at (x,y) matches reference color.
    Retained for simple backwards compatibility.
    """
    matched, _, _, _ = check_pixel_in_radius(x, y, reference_rgb, tolerance=tolerance, radius=0, mode="rgb")
    return matched


def pixel_changed(x, y, before_rgb, tolerance=30):
    """
    Check if a pixel color has changed from a previous value.
    Used for post-click verification (verify the click had an effect).
    """
    if before_rgb is None:
        return True  # Can't verify without reference

    actual = get_pixel_color(x, y)
    total_diff = sum(abs(a - b) for a, b in zip(actual, before_rgb))
    return total_diff > tolerance


# ── Combined Check Runner ─────────────────────────────────────────────

class CheckResult:
    """Result of running safety checks for an operation."""

    def __init__(self, passed=True, check_name="", message=""):
        self.passed = passed
        self.check_name = check_name
        self.message = message

    def __bool__(self):
        return self.passed

    def __repr__(self):
        status = "PASS" if self.passed else "FAIL"
        return f"CheckResult({status}: {self.check_name} — {self.message})"


def run_pre_click_checks(x, y, checks_config):
    """
    Run all enabled pre-click safety checks for an operation.

    Args:
        x, y: Target click coordinates.
        checks_config: Dict with check settings:
            {
                "check_focus": bool,
                "check_bounds": bool,
                "check_pixel": bool,
                "reference_color": (R,G,B) or None,
                "pixel_tolerance": int,
                "pixel_radius": int (optional, default 5),
                "pixel_mode": str (optional, default 'rgb_hue'),
                "anchor_x": int (optional),
                "anchor_y": int (optional),
            }

    Returns:
        CheckResult — first failing check, or passing result if all pass.
    """
    # Check BlueStacks focus
    if checks_config.get("check_focus", True):
        if not check_bluestacks_focus():
            return CheckResult(False, "BlueStacks Focus",
                               "BlueStacks is not the active window")

    # Check screen bounds
    if checks_config.get("check_bounds", True):
        # Skip bounds check for non-click operations or dummy zero coordinates without pixel requirements
        if not checks_config.get("is_non_click", False) and not (x <= 0 and y <= 0 and not checks_config.get("check_pixel", False)):
            if not check_screen_bounds(x, y):
                return CheckResult(False, "Screen Bounds",
                                   f"Target ({x},{y}) is outside screen boundaries")

    # Check pixel color with bulletproof radius & hue matching (Pixel 1 + optional Pixel 2)
    if checks_config.get("check_pixel", False):
        ref = checks_config.get("reference_color")
        tol = checks_config.get("pixel_tolerance", 30)
        radius = checks_config.get("pixel_radius", 5)
        mode = checks_config.get("pixel_mode", "rgb_hue")
        px = checks_config.get("anchor_x", x)
        py = checks_config.get("anchor_y", y)

        if ref is None:
            return CheckResult(False, "Pixel 1 Color",
                               f"No reference color captured for Pixel 1 at ({px},{py})! Please edit this op and capture color.")

        matched1, best_diff1, best_coord1, match_info1 = check_pixel_in_radius(
            px, py, ref, tolerance=tol, radius=radius, mode=mode
        )

        # Optional secondary pixel check (Compound AND / OR)
        check_p2 = checks_config.get("check_pixel2", False)
        if check_p2:
            ref2 = checks_config.get("pixel2_color")
            tol2 = checks_config.get("pixel2_tolerance", 30)
            radius2 = checks_config.get("pixel2_radius", 5)
            mode2 = checks_config.get("pixel2_mode", "rgb_hue")
            px2 = checks_config.get("pixel2_x", x)
            py2 = checks_config.get("pixel2_y", y)
            logic = str(checks_config.get("pixel_logic", "AND")).upper()

            if ref2 is None:
                return CheckResult(False, "Pixel 2 Color",
                                   f"No reference color captured for Pixel 2 at ({px2},{py2})!")

            matched2, best_diff2, best_coord2, match_info2 = check_pixel_in_radius(
                px2, py2, ref2, tolerance=tol2, radius=radius2, mode=mode2
            )

            if logic == "AND":
                if not (matched1 and matched2):
                    fails = []
                    if not matched1:
                        fails.append(f"P1 at ({px},{py}) mismatch (best diff {best_diff1}, tol {tol})")
                    if not matched2:
                        fails.append(f"P2 at ({px2},{py2}) mismatch (best diff {best_diff2}, tol {tol2})")
                    return CheckResult(False, "Pixel Condition (AND)", " AND ".join(fails))
            else:  # "OR" or "WATCH"
                if not (matched1 or matched2):
                    return CheckResult(
                        False, f"Pixel Condition ({logic})",
                        f"Neither matched: P1 ({px},{py}) diff {best_diff1}, P2 ({px2},{py2}) diff {best_diff2}"
                    )
        else:
            if not matched1:
                actual = get_pixel_color(px, py)
                ref_hint = color_name_hint(*ref)
                act_hint = color_name_hint(*actual)
                return CheckResult(
                    False, "Pixel Color",
                    f"Expected ~{ref} {ref_hint}, got {actual} {act_hint} at ({px},{py}) "
                    f"(Best diff within +/-{radius}px: {best_diff1}, Tol: {tol})"
                )

    return CheckResult(True, "All", "All pre-click checks passed")


def run_post_click_check(x, y, before_rgb, tolerance=30):
    """
    Verify that a click had an effect by checking if the pixel changed.

    Args:
        x, y: Click coordinates.
        before_rgb: Pixel color captured before the click.
        tolerance: Minimum color difference to count as changed.

    Returns:
        CheckResult.
    """
    if before_rgb is None:
        return CheckResult(True, "Post-Click", "No reference — skipped")

    if pixel_changed(x, y, before_rgb, tolerance):
        return CheckResult(True, "Post-Click", "Pixel changed — click registered")
    else:
        return CheckResult(False, "Post-Click",
                           "Pixel unchanged — click may not have registered")
