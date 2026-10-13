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

    # 1. Ignore if our own Auto-Clicker is the active window
    if pid == os.getpid():
        return False
    title_lower = title.lower()
    if "auto-clicker" in title_lower:
        return False

    # 2. Check title keywords
    bluestacks_keywords = ["bluestacks", "hd-player", "bluestacks app player", "bluestacks x"]
    if any(kw in title_lower for kw in bluestacks_keywords):
        return True

    # 3. Check process image name (in case game title e.g. 'Clash of Clans' replaces BlueStacks title)
    try:
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32
        h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if h_proc:
            exe_buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(1024)
            if kernel32.QueryFullProcessImageNameW(h_proc, 0, exe_buf, ctypes.byref(size)):
                exe_name = exe_buf.value.lower()
                kernel32.CloseHandle(h_proc)
                if any(k in exe_name for k in ["hd-player", "bluestacks"]):
                    return True
            else:
                kernel32.CloseHandle(h_proc)
    except Exception:
        pass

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
    Returns: Window handle (HWND) or None if not found.
    """
    result = []
    current_pid = os.getpid()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def enum_callback(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True

        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == current_pid:
            return True

        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.lower()
            if "auto-clicker" in title:
                return True
            if any(kw in title for kw in ["bluestacks", "hd-player", "bluestacks app player"]):
                result.append(hwnd)
                return False

        # Process name check (in case game title e.g. 'Clash of Clans' replaces title)
        try:
            h_proc = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)
            if h_proc:
                exe_buf = ctypes.create_unicode_buffer(1024)
                size = ctypes.c_ulong(1024)
                if ctypes.windll.kernel32.QueryFullProcessImageNameW(h_proc, 0, exe_buf, ctypes.byref(size)):
                    exe_name = exe_buf.value.lower()
                    ctypes.windll.kernel32.CloseHandle(h_proc)
                    if any(k in exe_name for k in ["hd-player", "bluestacks"]):
                        rect = RECT()
                        user32.GetWindowRect(hwnd, ctypes.byref(rect))
                        # Only accept if it has a real window size
                        if (rect.right - rect.left) > 200 and (rect.bottom - rect.top) > 200:
                            result.append(hwnd)
                            return False
                else:
                    ctypes.windll.kernel32.CloseHandle(h_proc)
        except Exception:
            pass

        return True

    user32.EnumWindows(enum_callback, 0)
    return result[0] if result else None


def get_window_rect(hwnd):
    """
    Get (x, y, width, height) of a window.
    Returns None if hwnd is invalid.
    """
    if not hwnd or not user32.IsWindow(hwnd):
        return None
    rect = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w = rect.right - rect.left
    h = rect.bottom - rect.top
    return rect.left, rect.top, w, h


def move_window_to(hwnd, x, y, w, h):
    """
    Move and resize a window to the specified screen coordinates and size.
    Returns True if successful, False otherwise.
    """
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    return bool(user32.MoveWindow(hwnd, int(x), int(y), int(w), int(h), True))


def get_bluestacks_rect():
    """
    Get current (x, y, w, h) of the BlueStacks window if running.
    Returns None if BlueStacks is not found.
    """
    hwnd = find_bluestacks_window()
    if hwnd:
        return get_window_rect(hwnd)
    return None


def is_bluestacks_running():
    """Check if BlueStacks window exists (even if not focused)."""
    return find_bluestacks_window() is not None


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
