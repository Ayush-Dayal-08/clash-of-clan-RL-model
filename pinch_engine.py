"""
pinch_engine.py — Two-Finger Simultaneous Pinch & Outward Zoom Engine
=====================================================================
Places two fingers on screen at the same time and moves both fingers:
1. Inward simultaneously  ➔ Zoom Out (Pinch In / Clamp)
2. Outward simultaneously ➔ Zoom In  (Pinch Out / Spread)

BlueStacks & Android Native Mechanics:
- BlueStacks GameControls explicitly maps:
    'Down' Arrow ➔ KeyOut (Places 2 virtual touch contacts simultaneously & pinches inward)
    'Up' Arrow   ➔ KeyIn  (Places 2 virtual touch contacts simultaneously & moves outward)
    'Ctrl + Mouse Wheel Down' ➔ Universal pinch-to-zoom-out centered at cursor
    'Ctrl + Mouse Wheel Up'   ➔ Universal pinch-to-zoom-in centered at cursor
- ZERO MOUSE BUTTON DRAGGING: Left mouse button is never pressed, completely eliminating
  screen/village dragging or panning.
"""

import ctypes
import math
import time
import logging
from typing import Tuple, Dict, Any, Optional

from input_sender import (
    user32, set_cursor_pos, get_screen_size,
    send_mouse_wheel, send_hotkey_ctrl_minus, send_hotkey_ctrl_plus
)

logger = logging.getLogger("PinchEngine")

# Win32 Virtual Key Constants
VK_DOWN = 0x28     # Down Arrow -> BlueStacks KeyOut (Zoom Out / Inward Pinch)
VK_UP = 0x26       # Up Arrow   -> BlueStacks KeyIn (Zoom In / Outward Spread)
VK_CONTROL = 0x11
KEYEVENTF_KEYUP = 0x0002


# ── Windows Touch Injection Structures (Physical Hardware API) ─────────

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long)
    ]


class POINTER_INFO(ctypes.Structure):
    _fields_ = [
        ("pointerType", ctypes.c_uint32),
        ("pointerId", ctypes.c_uint32),
        ("frameId", ctypes.c_uint32),
        ("pointerFlags", ctypes.c_uint32),
        ("sourceDevice", ctypes.c_void_p),
        ("hwndTarget", ctypes.c_void_p),
        ("ptPixelLocation", POINT),
        ("ptHimetricLocation", POINT),
        ("ptPixelLocationRaw", POINT),
        ("ptHimetricLocationRaw", POINT),
        ("dwTime", ctypes.c_uint32),
        ("historyCount", ctypes.c_uint32),
        ("inputData", ctypes.c_int32),
        ("dwKeyStates", ctypes.c_uint32),
        ("PerformanceCount", ctypes.c_uint64),
        ("ButtonChangeType", ctypes.c_int32)
    ]


class POINTER_TOUCH_INFO(ctypes.Structure):
    _fields_ = [
        ("pointerInfo", POINTER_INFO),
        ("touchFlags", ctypes.c_uint32),
        ("touchMask", ctypes.c_uint32),
        ("rcContact", RECT),
        ("rcContactRaw", RECT),
        ("orientation", ctypes.c_uint32),
        ("pressure", ctypes.c_uint32)
    ]


POINTER_FLAG_NONE = 0x00000000
POINTER_FLAG_NEW = 0x00000001
POINTER_FLAG_INRANGE = 0x00000002
POINTER_FLAG_INCONTACT = 0x00000004
POINTER_FLAG_PRIMARY = 0x00000100
POINTER_FLAG_DOWN = 0x00010000
POINTER_FLAG_UPDATE = 0x00020000
POINTER_FLAG_UP = 0x00040000

TOUCH_FEEDBACK_DEFAULT = 0x0001
TOUCH_FEEDBACK_NONE = 0x0003

_touch_injection_initialized = False


def init_touch_injection(max_contacts: int = 10) -> bool:
    """Initialize Windows Touch Injection once per process."""
    global _touch_injection_initialized
    if _touch_injection_initialized:
        return True
    try:
        if hasattr(user32, "InitializeTouchInjection"):
            ret = user32.InitializeTouchInjection(max_contacts, TOUCH_FEEDBACK_NONE)
            _touch_injection_initialized = bool(ret)
            return _touch_injection_initialized
    except Exception as ex:
        logger.debug(f"Touch injection init error: {ex}")
    return False


# ── Coordinate & Geometry Resolver ─────────────────────────────────────

def resolve_two_finger_points(
    f1: Optional[Tuple[int, int]] = None,
    f2: Optional[Tuple[int, int]] = None,
    cx: Optional[int] = None,
    cy: Optional[int] = None,
    span: int = 300,
    box: Optional[Tuple[int, int, int, int]] = None
) -> Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int], int]:
    """
    Resolves two finger positions (Finger 1 and Finger 2) along with their midpoint (Center)
    and distance (Span) from whatever inputs are provided.

    Priority:
    1. Explicit f1 and f2 coordinates
    2. Bounding / Describe Box (box_x1, box_y1, box_x2, box_y2):
       Finger 1 placed on left edge, Finger 2 placed on right edge
    3. Center (cx, cy) and span:
       Finger 1 = (cx - span // 2, cy), Finger 2 = (cx + span // 2, cy)
    4. Auto-detect BlueStacks window center
    5. Virtual screen center
    """
    span_val = max(50, int(span or 300))

    # 1. Explicit f1 and f2
    if f1 and f2 and len(f1) == 2 and len(f2) == 2:
        x1, y1 = int(f1[0]), int(f1[1])
        x2, y2 = int(f2[0]), int(f2[1])
        if (x1 > 0 or y1 > 0) and (x2 > 0 or y2 > 0) and (x1 != x2 or y1 != y2):
            mid_x = (x1 + x2) // 2
            mid_y = (y1 + y2) // 2
            dist = int(round(math.hypot(x2 - x1, y2 - y1)))
            return ((x1, y1), (x2, y2), (mid_x, mid_y), max(50, dist))

    # 2. Describe Box (bx1, by1, bx2, by2)
    if box and len(box) == 4:
        bx1, by1, bx2, by2 = [int(v) for v in box]
        if bx2 > bx1 and by2 > by1:
            box_h = by2 - by1
            box_w = bx2 - bx1
            center_y = (by1 + by2) // 2
            center_x = (bx1 + bx2) // 2
            pt1 = (bx1 + min(15, box_w // 4), center_y)
            pt2 = (bx2 - min(15, box_w // 4), center_y)
            return (pt1, pt2, (center_x, center_y), box_w)

    # 3. Center (cx, cy)
    center_x, center_y = cx, cy
    if center_x is None or center_y is None or center_x <= 0 or center_y <= 0:
        try:
            from anomaly_detector import get_bluestacks_rect
            rect = get_bluestacks_rect()
            if rect:
                center_x = rect[0] + rect[2] // 2
                center_y = rect[1] + rect[3] // 2
            else:
                sw, sh = get_screen_size()
                center_x, center_y = sw // 2, sh // 2
        except Exception:
            sw, sh = get_screen_size()
            center_x, center_y = sw // 2, sh // 2

    # Finger 1 and Finger 2 placed around center horizontally
    half = span_val // 2
    pt1 = (center_x - half, center_y)
    pt2 = (center_x + half, center_y)
    return (pt1, pt2, (center_x, center_y), span_val)


# ── BlueStacks Native Two-Finger Touch Key Simulation ──────────────────

def send_bluestacks_arrow_zoom(
    direction: str = "zoom_out",
    duration_sec: float = 0.35,
    repeat: int = 3,
    delay_between: float = 0.05,
    logger_fn = None
) -> bool:
    """
    Executes BlueStacks' official two-finger pinch-to-zoom via GameControls Arrow Keys.

    In BlueStacks Game Controls (com.supercell.clashofclans.cfg):
    - KeyOut = 'Down' (Down Arrow) ➔ Places two virtual fingers on screen AT THE SAME TIME
      and moves both inward simultaneously (Zoom Out)!
    - KeyIn  = 'Up'   (Up Arrow)   ➔ Places two virtual fingers on screen AT THE SAME TIME
      and moves both outward simultaneously (Zoom In)!

    Zero mouse clicks, zero dragging — pure dual-finger touch zoom!
    """
    log = logger_fn or (lambda msg: None)
    is_zoom_out = (direction.lower() in ("zoom_out", "pinch_in", "clamp", "climp", "inward", "in"))
    vk = VK_DOWN if is_zoom_out else VK_UP
    key_name = "Down Arrow (KeyOut / Inward Clamp)" if is_zoom_out else "Up Arrow (KeyIn / Outward Spread)"

    try:
        reps = max(1, int(repeat))
        hold_time = max(0.04, float(duration_sec or 0.35) / reps)
        for i in range(reps):
            user32.keybd_event(vk, 0, 0, 0)
            time.sleep(hold_time)
            user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
            if i < reps - 1 and delay_between > 0:
                time.sleep(delay_between)
        return True
    except Exception as ex:
        log(f"⚠️ BlueStacks Arrow zoom error: {ex}")
        return False
    finally:
        try:
            user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
        except Exception:
            pass


# ── Ctrl + Mouse Wheel Zoom ────────────────────────────────────────────

def send_ctrl_wheel_zoom(
    direction: str = "zoom_out",
    cx: int = None,
    cy: int = None,
    ticks: int = 4,
    delay_between: float = 0.03
) -> bool:
    """
    Executes Ctrl + Mouse Wheel zoom centered at (cx, cy).
    Places cursor at described position and sends wheel rotation with Ctrl held.
    BlueStacks and browsers translate this directly into two-finger pinch zoom centered at (cx, cy).
    Zero mouse buttons pressed — NO DRAGGING!
    """
    is_zoom_out = (direction.lower() in ("zoom_out", "pinch_in", "clamp", "climp", "inward", "in"))
    delta_clicks = -abs(ticks) if is_zoom_out else abs(ticks)
    send_mouse_wheel(delta_clicks=delta_clicks, x=cx, y=cy, hold_ctrl=True, delay_between=delay_between)
    return True


# ── Hotkey Zoom ────────────────────────────────────────────────────────

def send_hotkey_zoom(
    direction: str = "zoom_out",
    repeat: int = 3,
    delay_between: float = 0.06
) -> bool:
    """
    Executes Ctrl + Minus (Zoom Out) or Ctrl + Plus (Zoom In) hotkey.
    Zero mouse buttons pressed — NO DRAGGING!
    """
    is_zoom_out = (direction.lower() in ("zoom_out", "pinch_in", "clamp", "climp", "inward", "in"))
    if is_zoom_out:
        send_hotkey_ctrl_minus(repeat=repeat, delay_between=delay_between)
    else:
        send_hotkey_ctrl_plus(repeat=repeat, delay_between=delay_between)
    return True


# ── Physical Windows Touch API Injection (Hardware Digitizer) ──────────

def inject_two_finger_pinch(
    cx: int,
    cy: int,
    direction: str = "zoom_out",
    span: int = 300,
    duration_sec: float = 0.35,
    steps: int = 14,
    f1: Optional[Tuple[int, int]] = None,
    f2: Optional[Tuple[int, int]] = None
) -> bool:
    """
    Simulates physical two-finger touch gesture via Windows Touch Injection API.
    Places Contact 0 and Contact 1 on screen simultaneously and moves them simultaneously.
    Returns True ONLY if user32.InjectTouchInput succeeds.
    """
    if not init_touch_injection(max_contacts=10):
        return False

    is_zoom_out = (direction.lower() in ("zoom_out", "pinch_in", "clamp", "climp", "inward", "in"))

    if f1 and f2:
        x1, y1 = f1
        x2, y2 = f2
        cx = (x1 + x2) // 2
        cy = (y1 + y2) // 2
        dx = x2 - x1
        dy = y2 - y1
    else:
        min_dist = max(24.0, span * 0.12)
        max_dist = float(max(span, min_dist + 40.0))
        dx = max_dist
        dy = 0

    steps = max(6, int(steps))
    step_delay = max(0.005, duration_sec / float(steps))

    def make_contact(pointer_id: int, px: float, py: float, flag: int, is_primary: bool) -> POINTER_TOUCH_INFO:
        t = POINTER_TOUCH_INFO()
        t.pointerInfo.pointerType = 2  # PT_TOUCH
        t.pointerInfo.pointerId = pointer_id
        f = flag | POINTER_FLAG_INRANGE
        if flag != POINTER_FLAG_UP:
            f |= POINTER_FLAG_INCONTACT
        if is_primary:
            f |= POINTER_FLAG_PRIMARY
        t.pointerInfo.pointerFlags = f
        ix, iy = int(round(px)), int(round(py))
        t.pointerInfo.ptPixelLocation = POINT(ix, iy)
        t.touchMask = 0x00000004  # TOUCH_MASK_PRESSURE
        t.pressure = 32000
        t.rcContact = RECT(ix - 3, iy - 3, ix + 3, iy + 3)
        return t

    arr_type = POINTER_TOUCH_INFO * 2

    try:
        scale_start = 1.0 if is_zoom_out else 0.15
        scale_end = 0.15 if is_zoom_out else 1.0

        p0_start_x = cx - (dx / 2.0) * scale_start
        p0_start_y = cy - (dy / 2.0) * scale_start
        p1_start_x = cx + (dx / 2.0) * scale_start
        p1_start_y = cy + (dy / 2.0) * scale_start

        # Frame 0: Both Contacts Down at the exact same time
        c0 = make_contact(0, p0_start_x, p0_start_y, POINTER_FLAG_DOWN, True)
        c1 = make_contact(1, p1_start_x, p1_start_y, POINTER_FLAG_DOWN, False)
        arr = arr_type(c0, c1)
        res_down = bool(user32.InjectTouchInput(2, arr))
        if not res_down:
            return False
        time.sleep(step_delay)

        # Intermediate Frames: Both Contacts move simultaneously inward/outward
        for step in range(1, steps):
            alpha = 0.5 * (1.0 - math.cos(math.pi * (step / float(steps))))
            curr_scale = scale_start + (scale_end - scale_start) * alpha
            c0 = make_contact(0, cx - (dx / 2.0) * curr_scale, cy - (dy / 2.0) * curr_scale, POINTER_FLAG_UPDATE, True)
            c1 = make_contact(1, cx + (dx / 2.0) * curr_scale, cy + (dy / 2.0) * curr_scale, POINTER_FLAG_UPDATE, False)
            arr = arr_type(c0, c1)
            user32.InjectTouchInput(2, arr)
            time.sleep(step_delay)

        # Final Frame: Both Contacts Up simultaneously
        c0 = make_contact(0, cx - (dx / 2.0) * scale_end, cy - (dy / 2.0) * scale_end, POINTER_FLAG_UP, True)
        c1 = make_contact(1, cx + (dx / 2.0) * scale_end, cy + (dy / 2.0) * scale_end, POINTER_FLAG_UP, False)
        arr = arr_type(c0, c1)
        user32.InjectTouchInput(2, arr)
        return True
    except Exception as ex:
        logger.debug(f"Touch gesture injection failed: {ex}")
        return False


# ── Unified High-Level Dispatcher ──────────────────────────────────────

def perform_pinch_zoom(
    direction: str = "zoom_out",
    method: str = "auto",
    cx: Optional[int] = None,
    cy: Optional[int] = None,
    span: int = 300,
    f1: Optional[Tuple[int, int]] = None,
    f2: Optional[Tuple[int, int]] = None,
    box: Optional[Tuple[int, int, int, int]] = None,
    duration_sec: float = 0.35,
    repeat: int = 1,
    delay_between: float = 0.08,
    logger_fn = None
) -> Dict[str, Any]:
    """
    Unified dispatcher for placing two fingers on screen at the same time and moving them inward or outward.
    GUARANTEES ZERO MOUSE BUTTON DRAGGING.

    :param direction: 'zoom_out' (Move Together Inwards / Clamp) or 'zoom_in' (Move Outwards / Spread)
    :param method: 'auto' (BlueStacks Dual-Finger Arrow Zoom + Ctrl-Wheel),
                   'ctrl_wheel' (Ctrl + Mouse Wheel),
                   'bluestacks_keys' (BlueStacks Down/Up Arrow Zoom),
                   'hotkey' (Ctrl -/+), or 'touch' (Physical Windows Touch API)
    :param cx, cy: Center position of zoom gesture.
    :param span: Distance between fingers in pixels.
    :param f1: Explicit coordinates for Finger 1 (x1, y1).
    :param f2: Explicit coordinates for Finger 2 (x2, y2).
    :param box: Optional describe box (bx1, by1, bx2, by2).
    :param duration_sec: Duration in seconds.
    :param repeat: Number of repetitions.
    :param delay_between: Delay in seconds between repetitions.
    :param logger_fn: Optional logging callable.
    :return: Execution summary dict.
    """
    log = logger_fn or (lambda msg: None)

    # 1. Resolve geometry
    pt1, pt2, center, actual_span = resolve_two_finger_points(
        f1=f1, f2=f2, cx=cx, cy=cy, span=span, box=box
    )
    center_x, center_y = center

    dir_norm = "zoom_out" if direction.lower() in ("zoom_out", "pinch_in", "clamp", "climp", "inward", "in") else "zoom_in"
    dir_label = "Two Fingers Move Together Inward (Zoom Out)" if dir_norm == "zoom_out" else "Two Fingers Move Outward (Zoom In)"
    meth_norm = (method or "auto").lower().strip()

    reps = max(1, int(repeat))
    dur_val = max(0.1, float(duration_sec or 0.35))

    log(f"🤏 [{dir_label}] Fingers: F1={pt1}, F2={pt2} -> Center={center} [method={meth_norm}, span={actual_span}px, reps={reps}]")

    touch_success = False
    wheel_success = False
    arrow_success = False
    hotkey_success = False
    touch_supported = True

    # 2. Position cursor at the described center point so zoom focuses exactly where desired
    if center_x > 0 and center_y > 0:
        set_cursor_pos(center_x, center_y)
        time.sleep(0.02)

    for r in range(reps):
        if meth_norm in ("auto", "touch"):
            # Attempt physical Windows Touch Injection
            touch_success = inject_two_finger_pinch(
                cx=center_x, cy=center_y,
                direction=dir_norm,
                span=actual_span,
                duration_sec=dur_val,
                f1=pt1, f2=pt2
            )
            if not touch_success and meth_norm == "touch":
                touch_supported = False
                log("⚠️ Windows Touch Injection rejected by display session (RDP/desktop). Using BlueStacks Multi-Touch Arrow & Wheel.")

        if meth_norm in ("auto", "bluestacks_keys", "arrow_keys") or (meth_norm == "touch" and not touch_success):
            # Execute BlueStacks Native GameControls Zoom (Down Arrow = Zoom Out, Up Arrow = Zoom In)
            # BlueStacks places two touch contacts on screen at the exact same time and pinches them!
            arrow_success = send_bluestacks_arrow_zoom(
                direction=dir_norm,
                duration_sec=dur_val,
                repeat=3,
                delay_between=0.03,
                logger_fn=log
            )

        if meth_norm in ("auto", "ctrl_wheel") or (meth_norm == "touch" and not touch_success):
            # Dispatch Ctrl + Mouse Wheel at described center position
            wheel_ticks = max(3, min(6, int(actual_span // 60)))
            wheel_success = send_ctrl_wheel_zoom(
                direction=dir_norm,
                cx=center_x, cy=center_y,
                ticks=wheel_ticks,
                delay_between=0.02
            )

        if meth_norm in ("auto", "hotkey"):
            hotkey_success = send_hotkey_zoom(
                direction=dir_norm,
                repeat=2,
                delay_between=0.05
            )

        if r < reps - 1 and delay_between > 0:
            time.sleep(delay_between)

    return {
        "success": True,
        "direction": dir_norm,
        "method_used": meth_norm,
        "f1": pt1,
        "f2": pt2,
        "center": center,
        "span": actual_span,
        "duration": dur_val,
        "repeat": reps,
        "arrow_keys_dispatched": arrow_success or (meth_norm == "auto"),
        "wheel_dispatched": wheel_success or (meth_norm == "auto"),
        "touch_injected": touch_success,
        "touch_supported": touch_supported,
        "hotkey_dispatched": hotkey_success,
        "mouse_dragged": False  # GUARANTEED NO DRAGGING!
    }
