"""
BlueStacks Auto-Clicker — Main GUI Application
================================================
Full-featured auto-clicker with:
- Custom click positions with per-operation timing
- Insert at any position number (shifts sequence forward)
- Duplicate, reorder, edit, remove operations
- Per-operation safety checks (focus, bounds, pixel, post-click)
- Configurable failure behavior (pause+beep, beep only, wait&retry, skip)
- Human-like clicking (WindMouse, log-normal timing, contact slip)
- Loop modes: Infinite, Count, Duration
- Save/Load sequences as JSON
- Mouse position tracker
- Visual position picker
- Activity log with timestamps
"""

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import threading
import time
import copy
import json
import sys
import ctypes
import os
import math
import random
import numpy as np
from typing import Optional, Dict, Any, List

from input_sender import (
    get_cursor_pos, set_cursor_pos, send_click, send_double_click,
    get_screen_size, send_hotkey_ctrl_minus,
    send_custom_hotkey, parse_hotkey_string, format_hotkey_string
)
from human_mouse import (
    move_human, move_with_overshoot, lognormal_delay, gaussian_jitter,
    drag_with_curve
)
from anomaly_detector import (
    beep_warning, beep_critical, beep_info, beep_success, beep_async,
    check_bluestacks_focus, focus_bluestacks_window, check_screen_bounds, get_pixel_color,
    check_pixel_color, run_pre_click_checks, run_post_click_check,
    is_bluestacks_running, find_bluestacks_window, get_window_rect,
    move_window_to, get_bluestacks_rect,
    sample_patch_dominant_color, check_pixel_in_radius, color_name_hint, rgb_to_hsv
)
from resource_tracker import BlueStacksResourceReader, LootSessionTracker
from floating_hud import FloatingLootHUD
from wall_dumper import WallDumperEngine
from telegram_bot import (
    TelegramBotService,
    load_telegram_config,
    save_telegram_config,
    get_telegram_service
)
from home_village import (
    RaidLootScanner, BaseLayoutScanner, BaseDecisionEngine, HomeVillageStorageReader
)

def get_windows_clipboard_text():
    """Reads raw unicode text from Windows clipboard using user32/kernel32 ctypes."""
    import ctypes.wintypes as wt

    CF_UNICODETEXT = 13
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    user32.OpenClipboard.argtypes = [wt.HWND]
    user32.OpenClipboard.restype = wt.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wt.BOOL
    user32.GetClipboardData.argtypes = [wt.UINT]
    user32.GetClipboardData.restype = wt.HANDLE

    kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
    kernel32.GlobalLock.restype = wt.LPVOID
    kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
    kernel32.GlobalUnlock.restype = wt.BOOL

    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                handle = user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return None
                ptr = kernel32.GlobalLock(handle)
                if not ptr:
                    return None
                try:
                    return ctypes.c_wchar_p(ptr).value
                finally:
                    kernel32.GlobalUnlock(handle)
            finally:
                user32.CloseClipboard()
        time.sleep(0.05)
    return None

# ── Data Model ─────────────────────────────────────────────────────────

# Failure / Mismatch behavior constants (Flow Control)
FAIL_PAUSE_BEEP = "pause_beep"
FAIL_BEEP_ONLY = "beep_only"
FAIL_WAIT_RETRY = "wait_retry"
FAIL_SKIP = "skip"
FAIL_JUMP = "jump"

FAIL_OPTIONS = [
    (FAIL_WAIT_RETRY, "Wait & Retry"),
    (FAIL_SKIP, "Skip to Next Op (ELIF)"),
    (FAIL_JUMP, "Jump to Step # (ELSE)"),
    (FAIL_PAUSE_BEEP, "Pause + Beep"),
    (FAIL_BEEP_ONLY, "Beep Only (continue)"),
]

# Timeout behavior constants (Flow control when wait_retry times out)
TIMEOUT_JUMP = "jump"
TIMEOUT_NEXT = "next"
TIMEOUT_RESTART = "restart"
TIMEOUT_PAUSE_BEEP = "pause_beep"
TIMEOUT_STOP = "stop"

TIMEOUT_OPTIONS = [
    (TIMEOUT_JUMP, "Jump to Step # (ELSE)"),
    (TIMEOUT_NEXT, "Continue to Next Op (Skip)"),
    (TIMEOUT_RESTART, "Restart Loop from Step 1"),
    (TIMEOUT_PAUSE_BEEP, "Pause + Beep"),
    (TIMEOUT_STOP, "Stop Sequence"),
]

# Success / Match behavior constants (Flow Control)
SUCCESS_NEXT = "next"
SUCCESS_JUMP = "jump"
SUCCESS_RESTART = "restart"
SUCCESS_STOP = "stop"

SUCCESS_OPTIONS = [
    (SUCCESS_NEXT, "Continue to Next Op"),
    (SUCCESS_JUMP, "Jump to Step #"),
    (SUCCESS_RESTART, "Restart Loop from Step 1"),
    (SUCCESS_STOP, "Stop Sequence"),
]

# Capacity Trigger resource target constants
CAP_RES_BOTH = "both"
CAP_RES_GOLD = "gold"
CAP_RES_ELIXIR = "elixir"
CAP_RES_AND = "both_and"
CAP_RES_DARK = "dark_elixir"
CAP_RES_ANY3 = "any_three"
CAP_RES_ALL3 = "all_three"

CAPACITY_RESOURCE_OPTIONS_BUILDER = [
    (CAP_RES_BOTH, "🪙 Gold OR 🧪 Elixir (Either reaches limit)"),
    (CAP_RES_GOLD, "🪙 Gold Only (Gold reaches limit)"),
    (CAP_RES_ELIXIR, "🧪 Elixir Only (Elixir reaches limit)"),
    (CAP_RES_AND, "🪙 Gold AND 🧪 Elixir (Both reach limit)"),
]

CAPACITY_RESOURCE_OPTIONS_HOME = [
    (CAP_RES_ANY3, "🪙 Gold OR 🧪 Elixir OR 💧 Dark Elixir (Any reaches limit)"),
    (CAP_RES_BOTH, "🪙 Gold OR 🧪 Elixir (Either reaches limit)"),
    (CAP_RES_GOLD, "🪙 Gold Only (Gold reaches limit)"),
    (CAP_RES_ELIXIR, "🧪 Elixir Only (Elixir reaches limit)"),
    (CAP_RES_DARK, "💧 Dark Elixir Only (Dark reaches limit)"),
    (CAP_RES_AND, "🪙 Gold AND 🧪 Elixir (Both reach limit)"),
    (CAP_RES_ALL3, "🪙 Gold AND 🧪 Elixir AND 💧 Dark Elixir (All reach limit)"),
]

CAPACITY_RESOURCE_OPTIONS = CAPACITY_RESOURCE_OPTIONS_HOME

# Hotkey Verification Mode constants
HOTKEY_VERIFY_NONE = "none"
HOTKEY_VERIFY_FOCUS = "focus"
HOTKEY_VERIFY_SCREEN_CHANGE = "screen_change"
HOTKEY_VERIFY_PIXEL_MATCH = "pixel_match"
HOTKEY_VERIFY_PIXEL_DISAPPEAR = "pixel_disappear"

HOTKEY_VERIFY_OPTIONS = [
    (HOTKEY_VERIFY_NONE, "⚡ None (Send hotkey & proceed directly)"),
    (HOTKEY_VERIFY_FOCUS, "🪟 Verify Window Active (Pass if BlueStacks window is active/focused)"),
    (HOTKEY_VERIFY_SCREEN_CHANGE, "🔄 Verify Screen Change / Motion (Pass if UI updates after keystroke)"),
    (HOTKEY_VERIFY_PIXEL_MATCH, "🎯 Verify Target Pixel Match (Pass if expected pixel appears)"),
    (HOTKEY_VERIFY_PIXEL_DISAPPEAR, "🚫 Verify Target Pixel Disappears (Pass if pixel changes/dialog closes)"),
]

HOTKEY_PRESETS = [
    ("-- Quick Presets --", ""),
    ("Up Arrow (↑)", "up"),
    ("Down Arrow (↓)", "down"),
    ("Left Arrow (←)", "left"),
    ("Right Arrow (→)", "right"),
    ("Ctrl + Up Arrow (Scroll Up)", "ctrl+up"),
    ("Ctrl + Down Arrow (Scroll Down)", "ctrl+down"),
    ("Ctrl + Shift + 5 (BlueStacks Recent Apps)", "ctrl+shift+5"),
    ("Ctrl + Shift + 1 (BlueStacks Home Screen)", "ctrl+shift+1"),
    ("Ctrl + Shift + 2 (BlueStacks Back)", "ctrl+shift+2"),
    ("Ctrl + Shift + 4 (BlueStacks Settings)", "ctrl+shift+4"),
    ("Esc (Close Dialog / Cancel / Return)", "esc"),
    ("Ctrl + Minus (Zoom Out)", "ctrl+minus"),
    ("Ctrl + Plus (Zoom In)", "ctrl+plus"),
    ("Enter (Confirm / OK)", "enter"),
    ("Space (Spacebar)", "space"),
    ("Tab (Next Field)", "tab"),
]


class ClickAction:
    """Represents a single click operation in the sequence with IF/ELIF/ELSE workflow routing."""

    def __init__(self, x=0, y=0, delay_to_next=1.0, click_type="left",
                 randomize_pos=0, randomize_time=0.0, repeat=1,
                 description="",
                 # Basic safety checks
                 check_focus=True, check_bounds=True, verify_click=False,
                 # Drag end coordinates (used when click_type == "drag")
                 drag_to_x=0, drag_to_y=0,
                 # Pixel Condition 1 (Primary)
                 check_pixel=False, reference_color=None, pixel_tolerance=30,
                 pixel_radius=5, pixel_mode="rgb_hue",
                 # Pixel Condition 2 (Secondary Optional AND/OR)
                 check_pixel2=False, pixel2_x=0, pixel2_y=0, pixel2_color=None,
                 pixel2_tolerance=30, pixel2_radius=5, pixel2_mode="rgb_hue",
                 pixel_logic="AND",
                 # Dynamic Wait Timeout (seconds, 0 = unlimited)
                 wait_timeout=0.0,
                 timeout_action=TIMEOUT_JUMP,
                 # Workflow Flow Control (IF / ELIF / ELSE)
                 on_success=SUCCESS_NEXT, jump_target=1,
                 on_failure=FAIL_WAIT_RETRY, fail_jump_target=1,
                 # Capacity Trigger Settings
                 capacity_resource=CAP_RES_BOTH,
                 capacity_gold_limit=0,
                 capacity_elixir_limit=0,
                 capacity_dark_elixir_limit=0,
                  # Custom Hotkey Settings
                  hotkey_keys="ctrl+shift+5",
                  hotkey_verification=HOTKEY_VERIFY_NONE,
                  # Home Village Raid & Base Scanner Settings
                  raid_min_gold=350000,
                  raid_min_elixir=350000,
                  raid_min_dark_elixir=3500,
                  raid_min_score=60.0,
                  raid_action_mode="50_25_25",
                  # Home Village Own Storage Settings
                  storage_limit_gold=0,
                  storage_limit_elixir=0,
                  storage_limit_dark_elixir=0,
                  storage_rule="Read Only (Pass if detected)",
                  # Record Info Screen Box Settings
                  box_x1=0,
                  box_y1=0,
                  box_x2=0,
                  box_y2=0,
                  max_scrolls=40,
                  village_mode="auto",
                  # Upgrade Specific Building
                  target_building="",
                  # Priority Upgrade Settings
                  account_slot="auto",
                  auto_open=True,
                  # Setting / Describe Box Settings
                  setting_query="720P | Smart Ratio | 5s",
                  setting_strategy="auto",
                  setting_click_target="center",
                  # Two-Finger Pinch / Zoom Settings
                  pinch_direction="zoom_out",
                  pinch_method="auto",
                  pinch_span=300,
                  pinch_duration=0.35,
                  pinch_x1=0,
                  pinch_y1=0,
                  pinch_x2=0,
                  pinch_y2=0,
                  # Recorded Gesture / Macro Replay Settings
                  recorded_events=None,
                  record_speed=1.0,
                  record_include_keyboard=True,
                  record_include_hover=True):
        self.x = x
        self.y = y
        self.delay_to_next = delay_to_next
        self.click_type = click_type
        self.randomize_pos = randomize_pos
        self.randomize_time = randomize_time
        self.repeat = repeat
        self.description = description
        # Drag coordinates
        self.drag_to_x = drag_to_x
        self.drag_to_y = drag_to_y
        # Record Info Box Settings
        self.box_x1 = box_x1
        self.box_y1 = box_y1
        self.box_x2 = box_x2
        self.box_y2 = box_y2
        self.max_scrolls = max_scrolls
        self.village_mode = village_mode
        self.target_building = target_building
        # Safety
        self.check_focus = check_focus
        self.check_bounds = check_bounds
        self.verify_click = verify_click
        # Pixel 1
        self.check_pixel = check_pixel
        self.reference_color = reference_color
        self.pixel_tolerance = pixel_tolerance
        self.pixel_radius = pixel_radius
        self.pixel_mode = pixel_mode
        # Pixel 2
        self.check_pixel2 = check_pixel2
        self.pixel2_x = pixel2_x
        self.pixel2_y = pixel2_y
        self.pixel2_color = pixel2_color
        self.pixel2_tolerance = pixel2_tolerance
        self.pixel2_radius = pixel2_radius
        self.pixel2_mode = pixel2_mode
        self.pixel_logic = pixel_logic
        # Dynamic Wait Timeout
        self.wait_timeout = wait_timeout
        self.timeout_action = timeout_action
        # Flow Control
        self.on_success = on_success
        self.jump_target = jump_target
        self.on_failure = on_failure
        self.fail_jump_target = fail_jump_target
        # Capacity Trigger
        self.capacity_resource = capacity_resource
        self.capacity_gold_limit = capacity_gold_limit
        self.capacity_elixir_limit = capacity_elixir_limit
        self.capacity_dark_elixir_limit = capacity_dark_elixir_limit
        # Hotkey Settings
        self.hotkey_keys = hotkey_keys
        self.hotkey_verification = hotkey_verification
        # Home Village Raid Settings
        self.raid_min_gold = raid_min_gold
        self.raid_min_elixir = raid_min_elixir
        self.raid_min_dark_elixir = raid_min_dark_elixir
        self.raid_min_score = raid_min_score
        self.raid_action_mode = raid_action_mode
        # Home Village Own Storage Settings
        self.storage_limit_gold = storage_limit_gold
        self.storage_limit_elixir = storage_limit_elixir
        self.storage_limit_dark_elixir = storage_limit_dark_elixir
        self.storage_rule = storage_rule
        # Priority Upgrade Settings
        self.account_slot = account_slot
        self.auto_open = auto_open
        # Setting / Describe Box Settings
        self.setting_query = setting_query
        self.setting_strategy = setting_strategy
        self.setting_click_target = setting_click_target
        # Two-Finger Pinch / Zoom Settings
        self.pinch_direction = pinch_direction
        self.pinch_method = pinch_method
        self.pinch_span = pinch_span
        self.pinch_duration = pinch_duration
        self.pinch_x1 = pinch_x1
        self.pinch_y1 = pinch_y1
        self.pinch_x2 = pinch_x2
        self.pinch_y2 = pinch_y2
        # Recorded Gesture / Macro Replay Settings
        self.recorded_events = [dict(ev) for ev in recorded_events] if recorded_events else []
        self.record_speed = float(record_speed) if record_speed else 1.0
        self.record_include_keyboard = bool(record_include_keyboard)
        self.record_include_hover = bool(record_include_hover)

    def to_dict(self):
        d = vars(self).copy()
        if d.get("reference_color") is not None:
            d["reference_color"] = list(d["reference_color"])
        if d.get("pixel2_color") is not None:
            d["pixel2_color"] = list(d["pixel2_color"])
        if d.get("recorded_events") is not None:
            d["recorded_events"] = [dict(ev) for ev in d["recorded_events"]]
        return d

    @classmethod
    def from_dict(cls, d):
        d = d.copy()
        if d.get("reference_color") is not None:
            d["reference_color"] = tuple(d["reference_color"])
        if d.get("pixel2_color") is not None:
            d["pixel2_color"] = tuple(d["pixel2_color"])
        valid_keys = {
            "x", "y", "delay_to_next", "click_type",
            "randomize_pos", "randomize_time", "repeat", "description",
            "drag_to_x", "drag_to_y",
            "check_focus", "check_bounds", "verify_click",
            "check_pixel", "reference_color", "pixel_tolerance", "pixel_radius", "pixel_mode",
            "check_pixel2", "pixel2_x", "pixel2_y", "pixel2_color", "pixel2_tolerance", "pixel2_radius", "pixel2_mode",
            "pixel_logic", "wait_timeout", "timeout_action",
            "on_success", "jump_target", "on_failure", "fail_jump_target",
            "capacity_resource", "capacity_gold_limit", "capacity_elixir_limit", "capacity_dark_elixir_limit",
            "hotkey_keys", "hotkey_verification",
            "raid_min_gold", "raid_min_elixir", "raid_min_dark_elixir",
            "raid_min_score", "raid_action_mode",
            "storage_limit_gold", "storage_limit_elixir", "storage_limit_dark_elixir", "storage_rule",
            "box_x1", "box_y1", "box_x2", "box_y2", "max_scrolls", "village_mode",
            "target_building", "account_slot", "auto_open",
            "setting_query", "setting_strategy", "setting_click_target",
            "pinch_direction", "pinch_method", "pinch_span", "pinch_duration",
            "pinch_x1", "pinch_y1", "pinch_x2", "pinch_y2",
            "recorded_events", "record_speed", "record_include_keyboard", "record_include_hover"
        }
        filtered = {k: v for k, v in d.items() if k in valid_keys}
        return cls(**filtered)


# ── Position Picker Overlay ────────────────────────────────────────────

class PositionPicker:
    """Transparent overlay to pick screen positions with crosshair."""

    def __init__(self, root, callback):
        self.callback = callback
        self.overlay = tk.Toplevel(root)
        self.overlay.attributes("-fullscreen", True)
        self.overlay.attributes("-alpha", 0.25)
        self.overlay.attributes("-topmost", True)
        self.overlay.configure(bg="blue")
        self.overlay.config(cursor="crosshair")
        self.overlay.overrideredirect(True)

        label = tk.Label(
            self.overlay,
            text="🎯 CLICK anywhere to capture position\nPress ESC to cancel",
            font=("Arial", 22, "bold"), bg="blue", fg="white"
        )
        label.place(relx=0.5, rely=0.5, anchor="center")

        self.overlay.bind("<Button-1>", self._on_click)
        self.overlay.bind("<Escape>", lambda e: self.overlay.destroy())
        self.overlay.focus_force()

    def _on_click(self, event):
        x, y = event.x_root, event.y_root
        self.overlay.destroy()
        self.callback(x, y)


class DragPicker:
    """
    Interactive full-screen overlay to capture a drag path (Start -> End).
    Supports BOTH modes:
    1. Drag-and-Release: Mouse down at Start, drag across screen, mouse release at End.
    2. Two-Click Mode: Click Point 1 (Start), move mouse, Click Point 2 (End).
    Draws a live rubberband arrow, direction tags, and distance in pixels.
    """

    def __init__(self, root, callback):
        self.root = root
        self.callback = callback
        self.start = None
        self.is_dragging = False

        self.overlay = tk.Toplevel(root)
        self.overlay.attributes("-fullscreen", True)
        self.overlay.attributes("-alpha", 0.35)
        self.overlay.attributes("-topmost", True)
        self.overlay.configure(bg="#050510")
        self.overlay.config(cursor="crosshair")
        self.overlay.overrideredirect(True)

        self.canvas = tk.Canvas(self.overlay, bg="#050510", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

        # Instructions banner at top center
        sw = self.overlay.winfo_screenwidth()
        self.canvas.create_text(
            sw // 2, 45,
            text="🎯 DRAG PICKER: Click & Drag across screen from Start ➔ End\n"
                 "OR Click Point 1 then Click Point 2  •  Press ESC to Cancel",
            fill="#00ff88", font=("Segoe UI", 16, "bold"), justify="center",
            tags="instr"
        )

        self.overlay.bind("<ButtonPress-1>", self._on_press)
        self.overlay.bind("<B1-Motion>", self._on_drag)
        self.overlay.bind("<ButtonRelease-1>", self._on_release)
        self.overlay.bind("<Motion>", self._on_move)
        self.overlay.bind("<Escape>", lambda e: self.overlay.destroy())
        self.overlay.focus_force()

    def _get_direction(self, dx, dy):
        ns = "Up" if dy < -10 else ("Down" if dy > 10 else "")
        ew = "Left" if dx < -10 else ("Right" if dx > 10 else "")
        return f"{ns}-{ew}" if (ns and ew) else (ns or ew or "Stationary")

    def _draw_path(self, x1, y1, x2, y2):
        self.canvas.delete("drag_path")
        dx = x2 - x1
        dy = y2 - y1
        dist = int(math.hypot(dx, dy))
        direction = self._get_direction(dx, dy)

        # Draw rubberband line with large arrow head
        self.canvas.create_line(
            x1, y1, x2, y2,
            fill="#00ffcc", width=5, arrow=tk.LAST,
            arrowshape=(20, 24, 10), tags="drag_path"
        )

        # Start pin badge
        self.canvas.create_oval(x1 - 10, y1 - 10, x1 + 10, y1 + 10, fill="#00ff88", outline="white", width=2, tags="drag_path")
        self.canvas.create_text(x1, y1 - 20, text=f"START ({x1}, {y1})", fill="#00ff88", font=("Segoe UI", 11, "bold"), tags="drag_path")

        # End pin badge
        self.canvas.create_oval(x2 - 10, y2 - 10, x2 + 10, y2 + 10, fill="#ff0055", outline="white", width=2, tags="drag_path")
        self.canvas.create_text(x2, y2 + 20, text=f"END ({x2}, {y2})", fill="#ff5577", font=("Segoe UI", 11, "bold"), tags="drag_path")

        # Midpoint vector & distance tag
        mx, my = (x1 + x2) // 2, (y1 + y2) // 2
        info_str = f"↔ Distance: {dist}px  |  Vector: ({dx:+d}, {dy:+d})  |  {direction}"
        self.canvas.create_rectangle(mx - 160, my - 16, mx + 160, my + 16, fill="#111122", outline="#00ff88", width=1, tags="drag_path")
        self.canvas.create_text(mx, my, text=info_str, fill="white", font=("Consolas", 10, "bold"), tags="drag_path")

    def _on_press(self, e):
        if self.start is None:
            self.start = (e.x_root, e.y_root)
            self.is_dragging = True
            self._draw_path(e.x_root, e.y_root, e.x_root, e.y_root)
        else:
            self._finish(e.x_root, e.y_root)

    def _on_drag(self, e):
        if self.start:
            self._draw_path(self.start[0], self.start[1], e.x_root, e.y_root)

    def _on_move(self, e):
        if self.start and not self.is_dragging:
            self._draw_path(self.start[0], self.start[1], e.x_root, e.y_root)

    def _on_release(self, e):
        if self.start and self.is_dragging:
            dx = abs(e.x_root - self.start[0])
            dy = abs(e.y_root - self.start[1])
            if (dx + dy) >= 15:
                self._finish(e.x_root, e.y_root)
            else:
                self.is_dragging = False

    def _finish(self, x2, y2):
        x1, y1 = self.start
        self.overlay.destroy()
        if self.callback:
            self.callback(x1, y1, x2, y2)


class BoxPicker:
    """
    Interactive full-screen overlay to capture a screen bounding box (Top-Left -> Bottom-Right).
    Supports BOTH modes:
    1. Drag-and-Release: Mouse down at corner 1, drag rectangle across screen, mouse release at corner 2.
    2. Two-Click Mode: Click Corner 1 (Top-Left), move mouse, Click Corner 2 (Bottom-Right).
    Draws a live rubberband rectangle, dimensions in pixels, and corner tags.
    """

    def __init__(self, root, callback):
        self.root = root
        self.callback = callback
        self.start = None
        self.is_dragging = False

        self.overlay = tk.Toplevel(root)
        self.overlay.attributes("-fullscreen", True)
        self.overlay.attributes("-alpha", 0.35)
        self.overlay.attributes("-topmost", True)
        self.overlay.configure(bg="#050510")
        self.overlay.config(cursor="crosshair")
        self.overlay.overrideredirect(True)

        self.canvas = tk.Canvas(self.overlay, bg="#050510", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

        sw = self.overlay.winfo_screenwidth()
        self.canvas.create_text(
            sw // 2, 45,
            text="📦 BOX PICKER: Click & Drag to select the screen area / dialog to record\n"
                 "OR Click Top-Left Corner then Click Bottom-Right  •  Press ESC to Cancel",
            fill="#00ffcc", font=("Segoe UI", 16, "bold"), justify="center",
            tags="instr"
        )

        self.overlay.bind("<ButtonPress-1>", self._on_press)
        self.overlay.bind("<B1-Motion>", self._on_drag)
        self.overlay.bind("<ButtonRelease-1>", self._on_release)
        self.overlay.bind("<Motion>", self._on_move)
        self.overlay.bind("<Escape>", lambda e: self.overlay.destroy())
        self.overlay.focus_force()

    def _draw_box(self, x1, y1, x2, y2):
        self.canvas.delete("box_rect")
        min_x, max_x = min(x1, x2), max(x1, x2)
        min_y, max_y = min(y1, y2), max(y1, y2)
        bw = max_x - min_x
        bh = max_y - min_y

        self.canvas.create_rectangle(
            min_x, min_y, max_x, max_y,
            outline="#00ffcc", width=3, dash=(6, 3), tags="box_rect"
        )

        self.canvas.create_oval(min_x - 6, min_y - 6, min_x + 6, min_y + 6, fill="#00ff88", outline="white", width=2, tags="box_rect")
        self.canvas.create_text(min_x + 5, min_y - 14, text=f"TL ({min_x}, {min_y})", fill="#00ff88", font=("Segoe UI", 10, "bold"), anchor="w", tags="box_rect")

        self.canvas.create_oval(max_x - 6, max_y - 6, max_x + 6, max_y + 6, fill="#ff0055", outline="white", width=2, tags="box_rect")
        self.canvas.create_text(max_x - 5, max_y + 14, text=f"BR ({max_x}, {max_y})", fill="#ff5577", font=("Segoe UI", 10, "bold"), anchor="e", tags="box_rect")

        mx, my = (min_x + max_x) // 2, (min_y + max_y) // 2
        info_str = f"📦 Size: {bw} × {bh} px  |  ({min_x}, {min_y}) ➔ ({max_x}, {max_y})"
        self.canvas.create_rectangle(mx - 150, my - 15, mx + 150, my + 15, fill="#111122", outline="#00ffcc", width=1, tags="box_rect")
        self.canvas.create_text(mx, my, text=info_str, fill="white", font=("Consolas", 10, "bold"), tags="box_rect")

    def _on_press(self, e):
        if self.start is None:
            self.start = (e.x_root, e.y_root)
            self.is_dragging = True
            self._draw_box(e.x_root, e.y_root, e.x_root, e.y_root)
        else:
            self._finish(e.x_root, e.y_root)

    def _on_drag(self, e):
        if self.start:
            self._draw_box(self.start[0], self.start[1], e.x_root, e.y_root)

    def _on_move(self, e):
        if self.start and not self.is_dragging:
            self._draw_box(self.start[0], self.start[1], e.x_root, e.y_root)

    def _on_release(self, e):
        if self.start and self.is_dragging:
            dx = abs(e.x_root - self.start[0])
            dy = abs(e.y_root - self.start[1])
            if (dx + dy) >= 15:
                self._finish(e.x_root, e.y_root)
            else:
                self.is_dragging = False

    def _finish(self, x2, y2):
        x1, y1 = self.start
        min_x, max_x = min(x1, x2), max(x1, x2)
        min_y, max_y = min(y1, y2), max(y1, y2)
        self.overlay.destroy()
        if self.callback:
            self.callback(min_x, min_y, max_x, max_y)


class ColorEyeDropper:
    """
    Transparent overlay allowing the user to click anywhere on screen
    to inspect live colors and pick the exact target color.
    """

    def __init__(self, root, callback):
        self.root = root
        self.callback = callback
        self.active = True
        self.mouse_was_released = False
        self.last_pos = None

        # Fullscreen transparent overlay to capture clicks
        self.overlay = tk.Toplevel(root)
        self.overlay.attributes("-fullscreen", True)
        self.overlay.attributes("-alpha", 0.01)  # 1% alpha so screen shows through completely
        self.overlay.attributes("-topmost", True)
        self.overlay.configure(bg="black")
        self.overlay.config(cursor="crosshair")
        self.overlay.overrideredirect(True)

        # Floating live color preview HUD (parented to root so it is 100% opaque!)
        self.hud = tk.Toplevel(root)
        self.hud.overrideredirect(True)
        self.hud.attributes("-topmost", True)
        self.hud.attributes("-alpha", 1.0)
        self.hud.configure(bg="#222222")

        self.hud_frame = tk.Frame(
            self.hud, bg="#1a1a2e", bd=2, relief="solid",
            highlightthickness=1, highlightbackground="#00ff88"
        )
        self.hud_frame.pack(padx=1, pady=1)

        self.swatch_preview = tk.Label(
            self.hud_frame, width=4, height=2, bg="#ffffff",
            relief="groove", bd=2
        )
        self.swatch_preview.pack(side="left", padx=6, pady=4)

        self.hud_label = tk.Label(
            self.hud_frame,
            text="Inspecting color...\nClick to pick  •  ESC to cancel",
            font=("Consolas", 9, "bold"), bg="#1a1a2e", fg="#00ff88",
            justify="left", padx=6, pady=4
        )
        self.hud_label.pack(side="left", padx=4, pady=4)

        # Bind events to overlay AND hud widgets
        for w in (self.overlay, self.hud, self.hud_frame, self.swatch_preview, self.hud_label):
            w.bind("<Motion>", self._on_motion)
            w.bind("<Button-1>", self._on_click)
            w.bind("<Escape>", self._cancel)

        self.overlay.focus_force()

        # Start active polling loop for instant 40 FPS responsiveness
        self._poll_mouse()

    def _poll_mouse(self):
        if not self.active:
            return

        try:
            cur_x, cur_y = get_cursor_pos()

            # Check OS-level ESC key (VK_ESCAPE = 0x1B)
            user32 = ctypes.windll.user32
            if user32.GetAsyncKeyState(0x1B) & 0x8000:
                self._cancel()
                return

            # Check OS-level Left Mouse Button (VK_LBUTTON = 0x01)
            lbtn_down = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
            if not lbtn_down:
                self.mouse_was_released = True
            elif self.mouse_was_released and lbtn_down:
                self._pick_at(cur_x, cur_y)
                return

            if (cur_x, cur_y) != self.last_pos:
                self.last_pos = (cur_x, cur_y)
                self._update_hud(cur_x, cur_y)
        except Exception:
            pass

        if self.active and self.overlay.winfo_exists():
            self.overlay.after(25, self._poll_mouse)

    def _update_hud(self, x, y):
        sw = self.overlay.winfo_screenwidth()
        sh = self.overlay.winfo_screenheight()
        hud_x = x + 24
        hud_y = y + 24
        if hud_x + 250 > sw:
            hud_x = max(10, x - 260)
        if hud_y + 80 > sh:
            hud_y = max(10, y - 85)

        self.hud.geometry(f"+{hud_x}+{hud_y}")
        self.hud.lift()

        try:
            c = get_pixel_color(x, y)
            hint = color_name_hint(*c)
            hex_c = f"#{c[0]:02x}{c[1]:02x}{c[2]:02x}"
            self.swatch_preview.config(bg=hex_c)
            self.hud_label.config(
                text=f"Pos: ({x}, {y})  {hex_c}\nRGB: {c} [{hint}]\nClick: Pick  •  ESC: Cancel"
            )
        except Exception:
            pass

    def _on_motion(self, event):
        self._update_hud(event.x_root, event.y_root)

    def _pick_at(self, x, y):
        self._cleanup()
        # Sample 5x5 patch median color around click to eliminate noise
        c = sample_patch_dominant_color(x, y, radius=2)
        self.callback(x, y, c)

    def _on_click(self, event):
        self._pick_at(event.x_root, event.y_root)

    def _cancel(self, event=None):
        self._cleanup()
        self.callback(None, None, None)

    def _cleanup(self):
        self.active = False
        try:
            self.hud.destroy()
        except Exception:
            pass
        try:
            self.overlay.destroy()
        except Exception:
            pass


# ── Mouse Coordinate Tracker ──────────────────────────────────────────

class CoordinateTracker:
    """Always-on-top widget showing live mouse coordinates."""

    def __init__(self, root):
        self.window = tk.Toplevel(root)
        self.window.title("📍 Mouse Position")
        self.window.geometry("240x65+10+10")
        self.window.attributes("-topmost", True)
        self.window.resizable(False, False)

        self.label = tk.Label(
            self.window, text="X: 0  Y: 0",
            font=("Consolas", 16, "bold"), bg="#1a1a2e", fg="#00ff88"
        )
        self.label.pack(expand=True, fill="both", padx=2, pady=2)
        self.window.configure(bg="#1a1a2e")

        self.running = True
        self._update()

    def _update(self):
        if self.running and self.window.winfo_exists():
            try:
                x, y = get_cursor_pos()
                self.label.config(text=f"X: {x}  Y: {y}")
            except Exception:
                pass
            self.window.after(50, self._update)

    def close(self):
        self.running = False
        try:
            self.window.destroy()
        except Exception:
            pass


# ── Draggable Numbered Visual Pins ──────────────────────────────────────

class PinBadge:
    """Individual floating numbered badge on the screen representing an operation target."""

    NORMAL_SIZE = 28
    SELECTED_SIZE = 34
    NORMAL_BG = "#0078d4"       # Standard blue
    SELECTED_BG = "#d50000"     # Vibrant high-visibility red
    HOVER_BG = "#ff5722"        # Orange hover

    def __init__(self, manager, index, action, is_selected=False):
        self.manager = manager
        self.index = index
        self.action = action
        self.is_selected = is_selected
        self.size = self.SELECTED_SIZE if is_selected else self.NORMAL_SIZE

        self.win = tk.Toplevel(manager.app.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 1.0 if is_selected else 0.85)

        x = max(0, action.x - self.size // 2)
        y = max(0, action.y - self.size // 2)
        self.win.geometry(f"{self.size}x{self.size}+{x}+{y}")

        bg = self.SELECTED_BG if is_selected else self.NORMAL_BG
        relief = "solid" if is_selected else "ridge"
        bd = 3 if is_selected else 2
        font = ("Arial", 11, "bold") if is_selected else ("Arial", 10, "bold")

        self.label = tk.Label(
            self.win, text=str(index + 1),
            font=font,
            bg=bg, fg="white",
            relief=relief, bd=bd,
            cursor="fleur"
        )
        self.label.pack(fill="both", expand=True)

        if is_selected:
            self.win.lift()

        self.drag_start_x = 0
        self.drag_start_y = 0

        self.label.bind("<Button-1>", self._on_press)
        self.label.bind("<B1-Motion>", self._on_drag)
        self.label.bind("<ButtonRelease-1>", self._on_release)
        self.label.bind("<Enter>", self._on_enter)
        self.label.bind("<Leave>", self._on_leave)

    def set_selected(self, selected: bool):
        if not self.win.winfo_exists():
            return
        if self.is_selected == selected:
            if selected:
                self.win.lift()
            return

        self.is_selected = selected
        self.size = self.SELECTED_SIZE if selected else self.NORMAL_SIZE
        bg = self.SELECTED_BG if selected else self.NORMAL_BG
        relief = "solid" if selected else "ridge"
        bd = 3 if selected else 2
        font = ("Arial", 11, "bold") if selected else ("Arial", 10, "bold")
        alpha = 1.0 if selected else 0.85

        self.label.config(
            bg=bg, fg="white",
            relief=relief, bd=bd,
            font=font
        )
        try:
            self.win.attributes("-alpha", alpha)
        except Exception:
            pass

        x = max(0, self.action.x - self.size // 2)
        y = max(0, self.action.y - self.size // 2)
        self.win.geometry(f"{self.size}x{self.size}+{x}+{y}")

        if selected:
            self.win.lift()

    def _on_enter(self, event):
        if not self.is_selected:
            self.label.config(bg=self.HOVER_BG)

    def _on_leave(self, event):
        if self.is_selected:
            self.label.config(bg=self.SELECTED_BG)
        else:
            self.label.config(bg=self.NORMAL_BG)

    def _on_press(self, event):
        self.drag_start_x = event.x
        self.drag_start_y = event.y
        # Highlight this pin as selected
        self.manager.select_pin(self.index)
        # Highlight and scroll to operation in treeview
        try:
            children = self.manager.app.tree.get_children()
            if self.index < len(children):
                self.manager.app.tree.selection_set(children[self.index])
                self.manager.app.tree.see(children[self.index])
        except Exception:
            pass

    def _on_drag(self, event):
        dx = event.x - self.drag_start_x
        dy = event.y - self.drag_start_y
        new_x = self.win.winfo_x() + dx
        new_y = self.win.winfo_y() + dy
        self.win.geometry(f"+{new_x}+{new_y}")

    def _on_release(self, event):
        self.label.config(bg=self.SELECTED_BG if self.is_selected else self.NORMAL_BG)
        center_x = self.win.winfo_x() + self.size // 2
        center_y = self.win.winfo_y() + self.size // 2
        self.action.x = center_x
        self.action.y = center_y
        self.manager.app._refresh_tree(sync_pins=False)
        desc = self.action.description or f"Op #{self.index + 1}"
        self.manager.app._log(f"📍 Moved #{self.index + 1} ({desc}) to ({center_x}, {center_y})")

    def update_position(self):
        if self.win.winfo_exists():
            x = max(0, self.action.x - self.size // 2)
            y = max(0, self.action.y - self.size // 2)
            self.win.geometry(f"{self.size}x{self.size}+{x}+{y}")
            self.label.config(text=str(self.index + 1))
            if self.is_selected:
                self.win.lift()

    def destroy(self):
        try:
            self.win.destroy()
        except Exception:
            pass


class TargetPinManager:
    """Manages all floating pin badges on the screen."""

    def __init__(self, app):
        self.app = app
        self.badges: list[PinBadge] = []
        self.visible = False
        self.selected_index: int | None = None

    def toggle(self):
        if self.visible:
            self.hide()
        else:
            self.show()

    def select_pin(self, index: int | None):
        """Highlights the badge at index in red; resets others to blue."""
        self.selected_index = index
        if not self.visible:
            return
        for badge in self.badges:
            badge.set_selected(badge.index == index)

    def show(self):
        self.hide()  # Clear existing
        if not self.app.click_actions:
            messagebox.showinfo("Pins", "No operations to show. Add some operations first.")
            return

        sel = self.app.tree.selection()
        selected_idx = self.app.tree.index(sel[0]) if sel else None
        self.selected_index = selected_idx

        for idx, action in enumerate(self.app.click_actions):
            is_sel = (selected_idx is not None and idx == selected_idx)
            badge = PinBadge(self, idx, action, is_selected=is_sel)
            self.badges.append(badge)

        self.visible = True
        if hasattr(self.app, "pins_btn"):
            self.app.pins_btn.config(text="🎯 Hide Pins")
        hl_msg = f" (Op #{selected_idx + 1} highlighted in RED)" if selected_idx is not None else ""
        self.app._log(f"🎯 Showing {len(self.badges)} draggable target pins on screen{hl_msg}")

    def hide(self):
        for badge in self.badges:
            badge.destroy()
        self.badges.clear()
        self.visible = False
        if hasattr(self.app, "pins_btn"):
            self.app.pins_btn.config(text="🎯 Show Pins")

    def refresh(self):
        if self.visible:
            self.show()

    def update_positions(self):
        if self.visible:
            if len(self.badges) != len(self.app.click_actions):
                self.show()
            else:
                sel = self.app.tree.selection()
                selected_idx = self.app.tree.index(sel[0]) if sel else None
                self.selected_index = selected_idx
                for idx, badge in enumerate(self.badges):
                    badge.index = idx
                    badge.action = self.app.click_actions[idx]
                    badge.update_position()
                    badge.set_selected(selected_idx is not None and idx == selected_idx)


# ── Main Application ──────────────────────────────────────────────────

class AutoClickerApp:
    click_actions: list = []
    clipboard_actions: list = []

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("🎮 BlueStacks Auto-Clicker")
        self.root.geometry("930x860")
        self.root.resizable(True, True)
        self.root.configure(bg="#f0f0f0")

        self.click_actions: list[ClickAction] = []
        self.clipboard_actions: list[ClickAction] = []
        self.is_running = False
        self.is_paused = False
        self.clicker_thread = None
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.pause_event.set()  # Not paused initially
        self.coord_tracker = None
        self.current_step_index = -1
        self.start_step_index = 0
        self.pin_manager = TargetPinManager(self)
        self.baseline_window_rect = None

        # Loot Tracking & Analytics
        self.village_mode = "home"
        self.village_mode_var = tk.StringVar(value="home")
        self.home_storage_reader = HomeVillageStorageReader()
        self.resource_reader = BlueStacksResourceReader()
        self.loot_tracker = LootSessionTracker()
        self.floating_hud = None
        self.auto_track_loot_var = tk.BooleanVar(value=True)
        # Home Village Current Storage Cache
        self.home_gold = 0
        self.home_elixir = 0
        self.home_dark_elixir = 0

        # Automated Wall Dumper (Trial Feature)
        self.wall_dumper = WallDumperEngine(logger=self._log, stop_event=self.stop_event, village_mode=self.village_mode)
        self.auto_wall_dump_var = tk.BooleanVar(value=False)
        self.wall_dump_gold_var = tk.StringVar(value="6000000")
        self.wall_dump_elixir_var = tk.StringVar(value="5000000")
        self.wall_dump_dry_run_var = tk.BooleanVar(value=False)

        # Telegram Bot Remote Service
        self.telegram_bot = get_telegram_service()
        self.telegram_bot.logger = self._log
        self.telegram_bot.set_app(self)
        if self.telegram_bot.config.get("enabled"):
            self.telegram_bot.start()

        # Emergency Stuck Watchdog (Auto-restart game & loop if stuck > 5 min)
        self.emergency_watchdog_var = tk.BooleanVar(value=True)
        self.watchdog_timeout_var = tk.StringVar(value="5")
        self.last_progress_time = time.time()
        self.emergency_restart_requested = False
        self.watchdog_thread = None
        self.visualizer_proc = None
        self.pending_cycle_task = None
        self.last_village_summary = None

        # Multi-Account Slot Tracking (Persistent across sessions)
        self.current_account_slot = self._load_active_account_slot()

        # Settings
        self.human_mode = True
        self.movement_speed = 1.0
        self.overshoot_chance = 0.3
        self.timing_sigma = 0.2
        self.start_countdown_sec = 3
        self.beep_enabled = True

        self._build_ui()
        self._schedule_loot_ui_ticker()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ═══════════════════════════════════════════════════════════════════
    #  UI CONSTRUCTION
    # ═══════════════════════════════════════════════════════════════════

    def _build_ui(self):
        # ── Top Status Bar ──
        status_frame = ttk.Frame(self.root, padding=5)
        status_frame.pack(fill="x")

        self.status_label = ttk.Label(
            status_frame, text="⏹ Stopped", font=("Arial", 13, "bold")
        )
        self.status_label.pack(side="left", padx=5)

        self.step_label = ttk.Label(
            status_frame, text="", font=("Arial", 10)
        )
        self.step_label.pack(side="left", padx=10)

        # ── Village Mode Switch (Home Village vs Builder Base vs Common Work) ──
        self.mode_frame = tk.Frame(status_frame, bg="#d0d7de", bd=1, relief="solid")
        self.mode_frame.pack(side="left", padx=(6, 12))

        self.btn_mode_home = tk.Button(
            self.mode_frame, text="🏰 Home Village",
            font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=2,
            bg="#2e7d32", fg="#ffffff", activebackground="#1b5e20", activeforeground="#ffffff",
            cursor="hand2", command=lambda: self.set_village_mode("home")
        )
        self.btn_mode_home.pack(side="left")

        self.btn_mode_builder = tk.Button(
            self.mode_frame, text="🔨 Builder Base",
            font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=2,
            bg="#f0f0f0", fg="#444444", activebackground="#d97706", activeforeground="#ffffff",
            cursor="hand2", command=lambda: self.set_village_mode("builder")
        )
        self.btn_mode_builder.pack(side="left")

        self.btn_mode_common = tk.Button(
            self.mode_frame, text="🌐 Common Work",
            font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=2,
            bg="#f0f0f0", fg="#444444", activebackground="#1976d2", activeforeground="#ffffff",
            cursor="hand2", command=lambda: self.set_village_mode("common")
        )
        self.btn_mode_common.pack(side="left")

        # ── Active Account Selector (Slot 1-5 with Live TH display) ──
        self.account_frame = tk.Frame(status_frame, bg="#d0d7de", bd=1, relief="solid")
        self.account_frame.pack(side="left", padx=(0, 10))

        tk.Label(
            self.account_frame, text=" 👤", font=("Segoe UI", 8), bg="#ffffff", fg="#333333"
        ).pack(side="left")
        self.account_var = tk.StringVar()
        self.account_cb = ttk.Combobox(
            self.account_frame,
            textvariable=self.account_var,
            state="readonly",
            width=22
        )
        self.account_cb.pack(side="left")
        self.account_cb.bind("<<ComboboxSelected>>", self._on_account_selected)
        self._refresh_account_selector_options()

        ttk.Button(
            status_frame, text="📍 Mouse Tracker", command=self._toggle_tracker
        ).pack(side="right", padx=3)

        ttk.Button(
            status_frame, text="🪟 Window Align", command=self._open_window_align_dialog
        ).pack(side="right", padx=3)

        self.hud_btn = ttk.Button(
            status_frame, text="📊 PiP HUD", command=self._toggle_floating_hud
        )
        self.hud_btn.pack(side="right", padx=3)

        self.pins_btn = ttk.Button(
            status_frame, text="🎯 Show Pins", command=self._toggle_pins
        )
        self.pins_btn.pack(side="right", padx=3)

        ttk.Button(
            status_frame, text="🤖 Telegram", command=self._open_telegram_dialog
        ).pack(side="right", padx=3)

        ttk.Button(
            status_frame, text="🎯 Priorities", command=self._open_priority_manager_dialog
        ).pack(side="right", padx=3)

        # ── Sequence List ──
        list_frame = ttk.LabelFrame(self.root, text="Click Sequence", padding=5)
        list_frame.pack(fill="both", expand=True, padx=5, pady=(5, 2))

        columns = ("idx", "desc", "x", "y", "delay", "type", "rnd_pos",
                    "rnd_time", "repeat", "checks")
        self.tree = ttk.Treeview(
            list_frame, columns=columns, show="headings", height=10, selectmode="extended"
        )

        headers = {
            "idx": ("#", 30), "desc": ("Description", 120),
            "x": ("X", 50), "y": ("Y", 50),
            "delay": ("Next(s)", 55), "type": ("Click", 55),
            "rnd_pos": ("±Pos", 45), "rnd_time": ("±Time", 50),
            "repeat": ("Rep", 35), "checks": ("Logic / Flow", 125),
        }
        for col, (heading, width) in headers.items():
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor="center")

        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        # Row highlighting tags
        self.tree.tag_configure("running", background="#b3ffb3")
        self.tree.tag_configure("broken", background="#ffebee", foreground="#c62828")
        self.tree.tag_configure("normal", background="white")

        # Treeview selection & interaction events
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", lambda e: self._edit_selected())
        self.tree.bind("<Button-3>", self._show_tree_context_menu)
        self.tree.bind("<Button-2>", self._show_tree_context_menu)
        self.tree.bind("<Control-c>", self._copy_selected)
        self.tree.bind("<Control-C>", self._copy_selected)
        self.tree.bind("<Control-v>", self._paste_actions)
        self.tree.bind("<Control-V>", self._paste_actions)
        self.tree.bind("<Control-d>", self._duplicate_selected)
        self.tree.bind("<Control-D>", self._duplicate_selected)
        self.tree.bind("<Control-a>", self._select_all)
        self.tree.bind("<Control-A>", self._select_all)
        self.tree.bind("<Delete>", self._remove_selected)
        self.tree.bind("<Alt-Up>", self._move_up)
        self.tree.bind("<Alt-Down>", self._move_down)
        self.tree.bind("<Control-Up>", self._move_up)
        self.tree.bind("<Control-Down>", self._move_down)
        self.tree.bind("<Shift-Return>", lambda e: self._start_from_selected())
        self.tree.bind("<Shift-KP_Enter>", lambda e: self._start_from_selected())

        # ── Action Buttons ──
        btn_frame = ttk.Frame(self.root, padding=3)
        btn_frame.pack(fill="x", padx=5)

        buttons = [
            ("➕ Add", self._add_click),
            ("📌 Insert", self._insert_at_position),
            ("📄 Copy", self._copy_selected),
            ("📥 Paste", self._paste_actions),
            ("📋 Duplicate", self._duplicate_selected),
            ("✏️ Edit", self._edit_selected),
            ("🗑️ Remove", self._remove_selected),
            ("⬆️ Up", self._move_up),
            ("⬇️ Down", self._move_down),
            ("⚡ Set Column", self._batch_set_column),
            ("🧹 Clear All", self._clear_all),
        ]
        for text, cmd in buttons:
            ttk.Button(btn_frame, text=text, command=cmd).pack(side="left", padx=2)

        # ── Loop Settings ──
        loop_frame = ttk.LabelFrame(self.root, text="Loop Settings", padding=5)
        loop_frame.pack(fill="x", padx=5, pady=3)

        self.loop_mode_var = tk.StringVar(value="infinite")

        ttk.Radiobutton(
            loop_frame, text="Infinite", variable=self.loop_mode_var,
            value="infinite"
        ).pack(side="left", padx=5)

        ttk.Radiobutton(
            loop_frame, text="Count:", variable=self.loop_mode_var,
            value="count"
        ).pack(side="left", padx=5)
        self.loop_count_var = tk.StringVar(value="5")
        ttk.Entry(
            loop_frame, textvariable=self.loop_count_var, width=5
        ).pack(side="left")
        ttk.Label(loop_frame, text="loops").pack(side="left", padx=(2, 15))

        ttk.Radiobutton(
            loop_frame, text="Duration:", variable=self.loop_mode_var,
            value="duration"
        ).pack(side="left", padx=5)
        self.duration_var = tk.StringVar(value="30")
        ttk.Entry(
            loop_frame, textvariable=self.duration_var, width=5
        ).pack(side="left")
        ttk.Label(loop_frame, text="minutes").pack(side="left", padx=2)

        # ── Control Buttons ──
        ctrl_frame = ttk.Frame(self.root, padding=5)
        ctrl_frame.pack(fill="x", padx=5)

        self.start_btn = tk.Button(
            ctrl_frame, text="▶️  START", command=self._start_clicker,
            bg="#28a745", fg="white", font=("Arial", 11, "bold"),
            padx=16, pady=5, relief="raised", cursor="hand2"
        )
        self.start_btn.pack(side="left", padx=4)

        self.start_sel_btn = tk.Button(
            ctrl_frame, text="▶️  From Selected", command=self._start_from_selected,
            bg="#17a2b8", fg="white", font=("Arial", 10, "bold"),
            padx=12, pady=5, relief="raised", cursor="hand2"
        )
        self.start_sel_btn.pack(side="left", padx=4)

        self.pause_btn = tk.Button(
            ctrl_frame, text="⏸️  PAUSE", command=self._pause_clicker,
            bg="#ffc107", fg="black", font=("Arial", 11, "bold"),
            padx=20, pady=5, relief="raised", cursor="hand2", state="disabled"
        )
        self.pause_btn.pack(side="left", padx=5)

        self.stop_btn = tk.Button(
            ctrl_frame, text="⏹️  STOP", command=self._stop_clicker,
            bg="#dc3545", fg="white", font=("Arial", 11, "bold"),
            padx=20, pady=5, relief="raised", cursor="hand2", state="disabled"
        )
        self.stop_btn.pack(side="left", padx=5)

        # Save/Load
        ttk.Button(
            ctrl_frame, text="💾 Save", command=self._save_sequence
        ).pack(side="right", padx=3)
        ttk.Button(
            ctrl_frame, text="📂 Load", command=self._load_sequence
        ).pack(side="right", padx=3)

        # Flow Visualizer, Simulator & Security Bot
        self.flow_viz_btn = tk.Button(
            ctrl_frame, text="🗺️ Flow Studio & Bot", command=self._open_flow_visualizer,
            bg="#0f172a", fg="#38bdf8", font=("Arial", 9, "bold"),
            padx=10, pady=4, relief="ridge", cursor="hand2"
        )
        self.flow_viz_btn.pack(side="right", padx=6)

        # ── Settings Panel ──
        settings_frame = ttk.LabelFrame(self.root, text="⚙️ Settings", padding=5)
        settings_frame.pack(fill="x", padx=5, pady=3)

        self.human_mode_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            settings_frame, text="Human-like movement", variable=self.human_mode_var
        ).pack(side="left", padx=5)

        ttk.Label(settings_frame, text="Speed:").pack(side="left", padx=(15, 2))
        self.speed_var = tk.StringVar(value="1.0")
        ttk.Entry(settings_frame, textvariable=self.speed_var, width=4).pack(side="left")
        ttk.Label(settings_frame, text="x").pack(side="left")

        ttk.Label(settings_frame, text="Overshoot:").pack(side="left", padx=(15, 2))
        self.overshoot_var = tk.StringVar(value="30")
        ttk.Entry(settings_frame, textvariable=self.overshoot_var, width=3).pack(side="left")
        ttk.Label(settings_frame, text="%").pack(side="left")

        ttk.Label(settings_frame, text="Countdown:").pack(side="left", padx=(15, 2))
        self.countdown_var = tk.StringVar(value="3")
        ttk.Entry(settings_frame, textvariable=self.countdown_var, width=3).pack(side="left")
        ttk.Label(settings_frame, text="sec").pack(side="left")

        self.beep_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            settings_frame, text="🔊 Beep alerts", variable=self.beep_var
        ).pack(side="left", padx=(15, 5))

        ttk.Checkbutton(
            settings_frame, text="🚨 Emergency Watchdog (Stuck >", variable=self.emergency_watchdog_var
        ).pack(side="left", padx=(15, 2))
        ttk.Entry(settings_frame, textvariable=self.watchdog_timeout_var, width=3).pack(side="left")
        ttk.Label(settings_frame, text="min ➔ Game Restart)").pack(side="left")

        # ── Live Loot & Farm Analytics Panel ──
        self._build_loot_analytics_panel()

        # ── Log ──
        log_frame = ttk.LabelFrame(self.root, text="Activity Log", padding=3)
        log_frame.pack(fill="both", expand=True, padx=5, pady=(2, 5))

        self.log_text = tk.Text(
            log_frame, height=6, state="disabled",
            font=("Consolas", 9), bg="#1a1a2e", fg="#00ff88",
            insertbackground="#00ff88"
        )
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        log_scroll.pack(side="right", fill="y")

    # ═══════════════════════════════════════════════════════════════════
    #  LOGGING
    # ═══════════════════════════════════════════════════════════════════

    def _log(self, msg):
        ts = time.strftime("%H:%M:%S")
        def _insert():
            self.log_text.config(state="normal")
            self.log_text.insert("end", f"[{ts}] {msg}\n")
            self.log_text.see("end")
            self.log_text.config(state="disabled")
        self.root.after(0, _insert)

    # ═══════════════════════════════════════════════════════════════════
    #  TREE VIEW
    # ═══════════════════════════════════════════════════════════════════

    def _on_tree_select(self, event=None):
        sel = self.tree.selection()
        if not sel:
            if hasattr(self, "pin_manager") and self.pin_manager.visible:
                self.pin_manager.select_pin(None)
            return
        idx = self.tree.index(sel[0])
        if hasattr(self, "pin_manager") and self.pin_manager.visible:
            self.pin_manager.select_pin(idx)

    def _refresh_tree(self, sync_pins=True, selected_indices=None):
        if selected_indices is None:
            sel = self.tree.selection()
            selected_indices = [self.tree.index(item) for item in sel] if sel else []
        elif isinstance(selected_indices, int):
            selected_indices = [selected_indices]
        elif isinstance(selected_indices, (list, tuple)):
            selected_indices = list(selected_indices)

        self.tree.delete(*self.tree.get_children())
        for i, a in enumerate(self.click_actions):
            checks = []
            if a.check_focus:
                checks.append("F")
            if a.check_bounds:
                checks.append("B")
            if a.check_pixel:
                if getattr(a, "check_pixel2", False):
                    logic = getattr(a, "pixel_logic", "AND")
                    if logic == "WATCH":
                        wt = getattr(a, "wait_timeout", 55.0)
                        checks.append(f"WATCH⏳{int(wt)}s")
                    else:
                        checks.append(f"P1{logic}P2")
                else:
                    checks.append("P")
            if a.verify_click:
                checks.append("V")

            # Workflow indicators
            is_broken = False
            total_ops = len(self.click_actions)
            succ = getattr(a, "on_success", "next")
            if succ == "jump":
                jt = getattr(a, "jump_target", 1)
                if jt is None or jt <= 0 or jt > total_ops:
                    checks.append("➔⚠️[DEL]")
                    is_broken = True
                else:
                    checks.append(f"➔#{jt}")
            elif succ == "restart":
                checks.append("➔🔄")
            fail = getattr(a, "on_failure", "")
            if fail == "jump":
                fjt = getattr(a, "fail_jump_target", 1)
                if fjt is None or fjt <= 0 or fjt > total_ops:
                    checks.append("≠➔⚠️[DEL]")
                    is_broken = True
                else:
                    checks.append(f"≠➔#{fjt}")
            elif fail == "skip":
                checks.append("≠⏭")
            elif fail == "pause_beep":
                checks.append("≠⏸🔔")
            elif fail == "beep_only":
                checks.append("≠🔔")
            elif fail == "wait_retry":
                wt = getattr(a, "wait_timeout", 0.0)
                to_act = getattr(a, "timeout_action", "jump")
                to_tgt = getattr(a, "fail_jump_target", 1)
                if wt > 0:
                    if to_act == "jump":
                        if to_tgt is None or to_tgt <= 0 or to_tgt > total_ops:
                            checks.append(f"⏳{int(wt)}s➔⚠️[DEL]")
                            is_broken = True
                        else:
                            checks.append(f"⏳{int(wt)}s➔#{to_tgt}")
                    elif to_act == "restart":
                        checks.append(f"⏳{int(wt)}s➔🔄")
                    elif to_act == "stop":
                        checks.append(f"⏳{int(wt)}s➔⏹")
                    elif to_act == "pause_beep":
                        checks.append(f"⏳{int(wt)}s➔⏸🔔")
                    else:
                        checks.append(f"⏳{int(wt)}s")

            checks_str = ",".join(checks) if checks else "-"

            type_str = a.click_type
            if a.click_type == "drag":
                type_str = f"drag➔({getattr(a, 'drag_to_x', a.x)},{getattr(a, 'drag_to_y', a.y)})"
            elif a.click_type in ("pinch", "zoom", "two_finger_pinch", "clamp", "climp", "pinch_zoom"):
                p_dir = getattr(a, "pinch_direction", "zoom_out") or "zoom_out"
                p_icon = "🤏" if p_dir == "zoom_out" else "👐"
                p_name = "pinch_out(clamp)" if p_dir == "zoom_out" else "pinch_in(spread)"
                p_method = getattr(a, "pinch_method", "auto") or "auto"
                reps = a.repeat if a.repeat > 1 else 1
                cx_str = f"({a.x},{a.y})" if (a.x > 0 or a.y > 0) else "(center)"
                type_str = f"{p_icon} {p_name}➔{cx_str}[{p_method},x{reps}]"
            elif a.click_type in ("record", "record_gesture", "replay_record", "macro_record"):
                evs = getattr(a, "recorded_events", None) or []
                spd = getattr(a, "record_speed", 1.0) or 1.0
                reps = a.repeat if a.repeat > 1 else 1
                if evs:
                    dur = float(evs[-1].get("t", 0.0))
                    type_str = f"🔴 record({len(evs)} ev, {dur:.1f}s, {spd:g}x, x{reps})"
                else:
                    type_str = "🔴 record(empty)"
            elif a.click_type == "zoom_out":
                type_str = f"zoom_out(x{a.repeat})"
            elif a.click_type in ("find_wall_gold", "wall_gold", "cheapest_wall_gold", "wall_upgrade"):
                type_str = "🪙 wall_gold"
            elif a.click_type in ("find_wall_elixir", "wall_elixir", "cheapest_wall_elixir"):
                type_str = "🧪 wall_elixir"
            elif a.click_type in ("upgrade_priority_building", "priority_building"):
                type_str = "🔨 priority_building"
            elif a.click_type in ("upgrade_priority_troop", "priority_troop"):
                type_str = "🧪 priority_troop"
            elif a.click_type in ("upgrade_priority_pet", "priority_pet"):
                type_str = "🐾 priority_pet"
            elif a.click_type in ("record_info", "collect_info", "scan_info"):
                bx1 = getattr(a, "box_x1", 0)
                by1 = getattr(a, "box_y1", 0)
                bx2 = getattr(a, "box_x2", 0)
                by2 = getattr(a, "box_y2", 0)
                if bx1 == 0 and bx2 == 0 and getattr(a, "drag_to_x", 0) > 0:
                    bx1, by1 = a.x, a.y
                    bx2, by2 = a.drag_to_x, a.drag_to_y
                sc = getattr(a, "max_scrolls", getattr(a, "repeat", 40)) or 40
                vm = getattr(a, "village_mode", "auto")
                v_tag = "[CW]" if vm in ("common", "daily", "work") else ("[BB]" if vm == "builder" else ("[HV]" if vm == "home" else ""))
                v_space = f"{v_tag} " if v_tag else ""
                if bx2 > bx1 and by2 > by1:
                    bw = bx2 - bx1
                    bh = by2 - by1
                    type_str = f"📋 record_info➔Box({bx1},{by1})➔({bx2},{by2})[{v_space}{bw}×{bh},{sc}x]"
                else:
                    type_str = f"📋 record_info({v_space}MenuScan,{sc}x)"
            elif a.click_type in ("builder_status", "read_builder_status", "scan_builder_status"):
                bx1 = getattr(a, "box_x1", 0)
                by1 = getattr(a, "box_y1", 0)
                bx2 = getattr(a, "box_x2", 0)
                by2 = getattr(a, "box_y2", 0)
                if bx1 == 0 and bx2 == 0 and getattr(a, "drag_to_x", 0) > 0:
                    bx1, by1 = a.x, a.y
                    bx2, by2 = a.drag_to_x, a.drag_to_y
                vm = getattr(a, "village_mode", "auto")
                v_tag = "[CW]" if vm in ("common", "daily", "work") else ("[BB]" if vm == "builder" else ("[HV]" if vm == "home" else ""))
                v_space = f"{v_tag} " if v_tag else ""
                if bx2 > bx1 and by2 > by1:
                    bw = bx2 - bx1
                    bh = by2 - by1
                    type_str = f"🔨 builder_status➔Box({bx1},{by1})➔({bx2},{by2})[{v_space}{bw}×{bh}]"
                else:
                    type_str = f"🔨 builder_status({v_space}AutoPopupScan)"
            elif a.click_type in ("upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building"):
                tb = getattr(a, "target_building", "") or a.description or "Building"
                bx1 = getattr(a, "box_x1", 0)
                by1 = getattr(a, "box_y1", 0)
                bx2 = getattr(a, "box_x2", 0)
                by2 = getattr(a, "box_y2", 0)
                if bx1 == 0 and bx2 == 0 and getattr(a, "drag_to_x", 0) > 0:
                    bx1, by1 = a.x, a.y
                    bx2, by2 = a.drag_to_x, a.drag_to_y
                vm = getattr(a, "village_mode", "auto")
                v_tag = "[CW]" if vm in ("common", "daily", "work") else ("[BB]" if vm == "builder" else ("[HV]" if vm == "home" else ""))
                v_space = f"{v_tag} " if v_tag else ""
                if bx2 > bx1 and by2 > by1:
                    bw = bx2 - bx1
                    bh = by2 - by1
                    type_str = f"🏗️ upgrade_specific➔Box({bx1},{by1})➔({bx2},{by2})[{v_space}{bw}×{bh}]➔\"{tb}\""
                else:
                    type_str = f"🏗️ upgrade_specific({v_space}MenuScan)➔\"{tb}\""
            elif a.click_type in ("capacity_trigger", "wall_dump_trigger", "trigger_capacity", "limit_trigger"):
                res_t = getattr(a, "capacity_resource", "both")
                prefix = "🪙" if res_t == "gold" else ("🧪" if res_t == "elixir" else "🧱")
                type_str = f"{prefix} capacity_trigger"
            elif a.click_type in ("hotkey", "key", "press_key", "shortcut"):
                hk_display = format_hotkey_string(getattr(a, "hotkey_keys", "ctrl+shift+5"))
                type_str = f"⌨️ {hk_display}"
            elif a.click_type == "raid_decision":
                type_str = f"🎯 raid_decision(≥{getattr(a, 'raid_min_score', 60):.0f})"
            elif a.click_type == "raid_loot_read":
                type_str = "💰 raid_loot_read"
            elif a.click_type == "base_scan":
                type_str = "🏰 base_scan"
            elif a.click_type in ("read_home_storage", "read_my_loot", "home_storage_read"):
                type_str = "🏠 read_home_storage"
            elif a.click_type in ("read_code", "copy_code", "read_and_copy_code"):
                bx1 = getattr(a, "box_x1", 0)
                by1 = getattr(a, "box_y1", 0)
                bx2 = getattr(a, "box_x2", 0)
                by2 = getattr(a, "box_y2", 0)
                if bx1 == 0 and bx2 == 0 and getattr(a, "drag_to_x", 0) > 0:
                    bx1, by1 = a.x, a.y
                    bx2, by2 = a.drag_to_x, a.drag_to_y
                if bx2 > bx1 and by2 > by1:
                    bw = bx2 - bx1
                    bh = by2 - by1
                    type_str = f"🔢 read_code➔Box({bx1},{by1})➔({bx2},{by2})[{bw}×{bh}]"
                else:
                    type_str = f"🔢 read_code➔Box({a.x},{a.y})"
            elif a.click_type in ("setting", "setting_action", "settings"):
                q = getattr(a, "setting_query", "720P") or "setting"
                bx1 = getattr(a, "box_x1", 0)
                bx2 = getattr(a, "box_x2", 0)
                by1 = getattr(a, "box_y1", 0)
                by2 = getattr(a, "box_y2", 0)
                if bx1 == 0 and bx2 == 0 and getattr(a, "drag_to_x", 0) > 0:
                    bx1, by1 = a.x, a.y
                    bx2, by2 = a.drag_to_x, a.drag_to_y
                if bx2 > bx1 and by2 > by1:
                    type_str = f"⚙️ setting➔Box({bx1},{by1})➔\"{q}\""
                else:
                    type_str = f"⚙️ setting➔\"{q}\""
            elif a.click_type in ("none", "check_only"):
                type_str = "check_only"

            tag = "running" if i == self.current_step_index else ("broken" if is_broken else "normal")
            self.tree.insert("", "end", values=(
                i + 1, a.description or "-", a.x, a.y,
                f"{a.delay_to_next:.1f}", type_str,
                a.randomize_pos, f"{a.randomize_time:.1f}",
                a.repeat, checks_str
            ), tags=(tag,))

        # Restore tree selection
        if selected_indices:
            children = self.tree.get_children()
            to_select = [children[i] for i in selected_indices if 0 <= i < len(children)]
            if to_select:
                self.tree.selection_set(to_select)
                try:
                    self.tree.see(to_select[0])
                except Exception:
                    pass

        if sync_pins and hasattr(self, "pin_manager") and self.pin_manager.visible:
            self.pin_manager.update_positions()

    def _select_all(self, event=None):
        children = self.tree.get_children()
        if children:
            self.tree.selection_set(children)
        return "break"

    def _show_tree_context_menu(self, event):
        item = self.tree.identify_row(event.y)
        if item:
            current_sel = self.tree.selection()
            if item not in current_sel:
                self.tree.selection_set(item)

        sel = self.tree.selection()
        if not sel and not self.clipboard_actions:
            return

        menu = tk.Menu(self.root, tearoff=0)
        sel_count = len(sel)
        op_label = f"({sel_count})" if sel_count > 1 else ""

        if sel:
            first_idx = self.tree.index(sel[0])
            menu.add_command(
                label=f"▶️ Start from Here (Step #{first_idx + 1})\tShift+Enter",
                command=self._start_from_selected
            )
            menu.add_separator()
            menu.add_command(label=f"📄 Copy {op_label}\tCtrl+C", command=self._copy_selected)
        paste_state = "normal" if self.clipboard_actions else "disabled"
        menu.add_command(label="📥 Paste\tCtrl+V", command=self._paste_actions, state=paste_state)
        if sel:
            menu.add_command(label=f"📋 Duplicate {op_label}\tCtrl+D", command=self._duplicate_selected)
            menu.add_separator()
            menu.add_command(label="⬆️ Move Up\tAlt+Up", command=self._move_up)
            menu.add_command(label="⬇️ Move Down\tAlt+Down", command=self._move_down)
            menu.add_separator()
            if sel_count == 1:
                menu.add_command(label="✏️ Edit Operation", command=self._edit_selected)
            menu.add_command(label=f"🗑️ Remove {op_label}\tDel", command=self._remove_selected)
            menu.add_separator()
            menu.add_command(label="⚡ Set Column on Selected", command=self._batch_set_column)
        menu.add_command(label="🎯 Select All\tCtrl+A", command=self._select_all)

        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _highlight_step(self, index):
        self.current_step_index = index
        self.root.after(0, lambda: self._refresh_tree(sync_pins=False))
        step_text = f"Step {index + 1}/{len(self.click_actions)}" if index >= 0 else ""
        self.root.after(0, lambda: self.step_label.config(text=step_text))

    # ═══════════════════════════════════════════════════════════════════
    #  TRACKER & PINS
    # ═══════════════════════════════════════════════════════════════════

    def _toggle_tracker(self):
        if self.coord_tracker and self.coord_tracker.window.winfo_exists():
            self.coord_tracker.close()
            self.coord_tracker = None
        else:
            self.coord_tracker = CoordinateTracker(self.root)

    def _toggle_pins(self):
        self.pin_manager.toggle()

    # ═══════════════════════════════════════════════════════════════════
    #  ADD / EDIT / INSERT DIALOG
    # ═══════════════════════════════════════════════════════════════════

    def _open_action_dialog(self, action=None, save_callback=None):
        """Open dialog to add or edit a click action with tabbed IF/ELIF/ELSE workflow routing."""
        dlg = tk.Toplevel(self.root)
        dlg.title("Add Operation" if action is None else "Edit Operation")
        dlg.geometry("600x640")
        dlg.minsize(580, 560)
        dlg.resizable(True, True)
        dlg.grab_set()
        dlg.configure(bg="#f0f0f0")

        is_new = action is None
        if is_new:
            action = ClickAction()

        # Track pixel reference colors
        self._ref_color = action.reference_color
        self._ref_color2 = getattr(action, "pixel2_color", None)

        def rgb_to_hex(rgb):
            if not rgb:
                return "#cccccc"
            return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"

        # ── Capacity Trigger Data Initialization ──
        cur_cap_res = getattr(action, "capacity_resource", CAP_RES_BOTH)
        cap_options = CAPACITY_RESOURCE_OPTIONS_HOME if getattr(self, "village_mode", "home") == "home" else CAPACITY_RESOURCE_OPTIONS_BUILDER
        cap_map = {k: v for k, v in cap_options}
        cap_rev_map = {v: k for k, v in cap_options}
        default_cap_str = cap_map.get(cur_cap_res, cap_options[0][1])
        cap_res_var = tk.StringVar(value=default_cap_str)

        cur_g_lim = getattr(action, "capacity_gold_limit", 0)
        if not cur_g_lim or cur_g_lim <= 0:
            try:
                cur_g_lim = int(str(self.wall_dump_gold_var.get()).replace(",", "").strip())
            except Exception:
                cur_g_lim = 6000000

        cur_e_lim = getattr(action, "capacity_elixir_limit", 0)
        if not cur_e_lim or cur_e_lim <= 0:
            try:
                cur_e_lim = int(str(self.wall_dump_elixir_var.get()).replace(",", "").strip())
            except Exception:
                cur_e_lim = 5000000

        cur_de_lim = getattr(action, "capacity_dark_elixir_limit", 0)
        if not cur_de_lim or cur_de_lim <= 0:
            cur_de_lim = 50000

        cap_gold_var = tk.StringVar(value=f"{cur_g_lim:,}")
        cap_elixir_var = tk.StringVar(value=f"{cur_e_lim:,}")
        cap_dark_var = tk.StringVar(value=f"{cur_de_lim:,}")

        # ── Pinned Bottom Bar ──
        bottom_bar = ttk.Frame(dlg, padding=(10, 8))
        bottom_bar.pack(side="bottom", fill="x")
        ttk.Separator(dlg, orient="horizontal").pack(side="bottom", fill="x")

        # ── Notebook Tabs ──
        nb = ttk.Notebook(dlg)
        nb.pack(side="top", fill="both", expand=True, padx=8, pady=(8, 4))

        tab1 = ttk.Frame(nb, padding=10)
        tab2 = ttk.Frame(nb, padding=10)
        nb.add(tab1, text="🖱️ Click & Timing")
        nb.add(tab2, text="⚡ IF / ELIF / ELSE Logic")

        # ═══════════════════════════════════════════════════════════════════
        #  TAB 1: CLICK, TIMING & BASIC CHECKS
        # ═══════════════════════════════════════════════════════════════════
        tab1.columnconfigure(0, weight=0, minsize=130)
        tab1.columnconfigure(1, weight=1)

        # Description
        ttk.Label(tab1, text="Description:").grid(row=0, column=0, sticky="w", pady=4)
        desc_var = tk.StringVar(value=action.description)
        ttk.Entry(tab1, textvariable=desc_var, width=34).grid(row=0, column=1, sticky="w", pady=4)

        # Position (X, Y)
        pos_title_lbl = ttk.Label(tab1, text="Click Position:")
        pos_title_lbl.grid(row=1, column=0, sticky="w", pady=4)
        pos_frame = ttk.Frame(tab1)
        pos_frame.grid(row=1, column=1, sticky="w", pady=4)
        ttk.Label(pos_frame, text="X:").pack(side="left")
        x_var = tk.StringVar(value=str(action.x))
        x_entry = ttk.Entry(pos_frame, textvariable=x_var, width=6)
        x_entry.pack(side="left", padx=(2, 8))
        ttk.Label(pos_frame, text="Y:").pack(side="left")
        y_var = tk.StringVar(value=str(action.y))
        y_entry = ttk.Entry(pos_frame, textvariable=y_var, width=6)
        y_entry.pack(side="left", padx=(2, 10))

        def pick_position():
            dlg.grab_release()
            dlg.withdraw()

            def on_pick(px, py):
                x_var.set(str(px))
                y_var.set(str(py))
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()

            self.root.after(200, lambda: PositionPicker(self.root, on_pick))

        btn_pick_pos = ttk.Button(pos_frame, text="🎯 Pick from Screen", command=pick_position)
        btn_pick_pos.pack(side="left")
        pos_hint_lbl = ttk.Label(pos_frame, text="", font=("Segoe UI", 8, "italic"), foreground="#888888")
        pos_hint_lbl.pack(side="left", padx=(8, 0))

        # Action Type & Repeat
        ttk.Label(tab1, text="Action Type:").grid(row=2, column=0, sticky="w", pady=4)
        act_frame = ttk.Frame(tab1)
        act_frame.grid(row=2, column=1, sticky="w", pady=4)
        type_var = tk.StringVar(value=action.click_type)
        type_combo = ttk.Combobox(
            act_frame, textvariable=type_var,
            values=[
                "left", "right", "double", "drag", "pinch", "record", "zoom_out", "read_loot",
                "find_wall_gold", "find_wall_elixir",
                "upgrade_priority_building", "upgrade_priority_troop", "upgrade_priority_pet",
                "upgrade a specific building", "capacity_trigger", "hotkey",
                "raid_decision", "raid_loot_read", "base_scan", "read_home_storage", "read_code", "setting", "none"
            ],
            state="readonly", width=22
        )
        type_combo.pack(side="left")
        ttk.Label(act_frame, text="   Repeat:").pack(side="left")
        repeat_var = tk.StringVar(value=str(action.repeat))
        ttk.Entry(act_frame, textvariable=repeat_var, width=4).pack(side="left", padx=2)
        ttk.Label(act_frame, text="time(s)").pack(side="left")

        # Drag Target Coordinates & Controls (Visible when Action Type is 'drag')
        drag_frame = ttk.LabelFrame(tab1, text="↔️ Drag Vector Setup (Start ➔ End)", padding=6)
        drag_frame.grid(row=3, column=0, columnspan=2, sticky="ew", pady=3)

        df_row1 = ttk.Frame(drag_frame)
        df_row1.pack(fill="x", pady=2)
        ttk.Label(df_row1, text="Drag End (To):", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Label(df_row1, text=" X:").pack(side="left")
        drag_x_var = tk.StringVar(value=str(getattr(action, "drag_to_x", action.x)))
        drag_x_entry = ttk.Entry(df_row1, textvariable=drag_x_var, width=6)
        drag_x_entry.pack(side="left", padx=2)
        ttk.Label(df_row1, text=" Y:").pack(side="left")
        drag_y_var = tk.StringVar(value=str(getattr(action, "drag_to_y", action.y + 500)))
        drag_y_entry = ttk.Entry(df_row1, textvariable=drag_y_var, width=6)
        drag_y_entry.pack(side="left", padx=2)

        def pick_drag_path():
            dlg.grab_release()
            dlg.withdraw()

            def on_pick_drag(x1, y1, x2, y2):
                x_var.set(str(x1))
                y_var.set(str(y1))
                drag_x_var.set(str(x2))
                drag_y_var.set(str(y2))
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()
                _update_drag_info()

            self.root.after(200, lambda: DragPicker(self.root, on_pick_drag))

        def pick_drag_end_only():
            dlg.grab_release()
            dlg.withdraw()

            def on_pick_end(px, py):
                drag_x_var.set(str(px))
                drag_y_var.set(str(py))
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()
                _update_drag_info()

            self.root.after(200, lambda: PositionPicker(self.root, on_pick_end))

        def reverse_drag_direction():
            x1, y1 = x_var.get(), y_var.get()
            x2, y2 = drag_x_var.get(), drag_y_var.get()
            x_var.set(x2)
            y_var.set(y2)
            drag_x_var.set(x1)
            drag_y_var.set(y1)
            _update_drag_info()

        def test_drag_live():
            """Physically executes the drag motion on BlueStacks live on screen so the user can verify it."""
            try:
                self._read_settings()
                x1 = int(x_var.get())
                y1 = int(y_var.get())
                x2 = int(drag_x_var.get())
                y2 = int(drag_y_var.get())
            except Exception as e:
                messagebox.showerror(
                    "Invalid Coordinates",
                    f"Please enter valid numeric Start (X, Y) and End (X, Y) coordinates.\nError: {e}",
                    parent=dlg
                )
                return

            dx = x2 - x1
            dy = y2 - y1
            dist = int(round(math.hypot(dx, dy)))
            ns = "Up" if dy < -10 else ("Down" if dy > 10 else "")
            ew = "Left" if dx < -10 else ("Right" if dx > 10 else "")
            dir_str = f"{ns}-{ew}" if (ns and ew) else (ns or ew or "Tap in Place")

            pins_were_visible = False
            if hasattr(self, "pin_manager") and self.pin_manager.visible:
                pins_were_visible = True
                self.pin_manager.hide()

            dlg.grab_release()
            dlg.withdraw()

            def do_live_drag():
                try:
                    # Bring BlueStacks window forward if available
                    try:
                        from anomaly_detector import focus_bluestacks_window
                        focus_bluestacks_window()
                    except Exception:
                        pass
                    time.sleep(0.25)

                    if getattr(self, "human_mode", True):
                        from human_mouse import drag_with_curve
                        spd = getattr(self, "movement_speed", 1.0)
                        drag_with_curve(x1, y1, x2, y2, speed=spd)
                    else:
                        from input_sender import set_cursor_pos, mouse_down, mouse_up
                        try:
                            set_cursor_pos(x1, y1)
                            time.sleep(0.06)
                            mouse_down(x1, y1)
                            time.sleep(0.12)
                            set_cursor_pos(x2, y2)
                            time.sleep(0.08)
                        finally:
                            mouse_up(x2, y2)

                    time.sleep(0.15)
                    try:
                        if getattr(self, "beep_enabled", True):
                            from anomaly_detector import beep_success
                            beep_success()
                    except Exception:
                        pass

                except Exception as ex:
                    messagebox.showerror("Drag Test Error", f"Live drag execution failed:\n{ex}", parent=dlg)
                finally:
                    if pins_were_visible and hasattr(self, "pin_manager"):
                        self.pin_manager.show()
                    dlg.deiconify()
                    dlg.grab_set()
                    dlg.focus_force()
                    drag_info_lbl.config(
                        text=f"✅ Tested Live: ({x1},{y1}) ➔ ({x2},{y2}) [{dist}px, {dir_str}] executed!",
                        foreground="#00e676"
                    )
                    try:
                        if 'drag_tab2_status_lbl' in locals() and drag_tab2_status_lbl.winfo_exists():
                            drag_tab2_status_lbl.config(
                                text=f"✅ Tested Live: ({x1},{y1}) ➔ ({x2},{y2}) [{dist}px, {dir_str}] executed on BlueStacks!",
                                foreground="#00aa66"
                            )
                    except Exception:
                        pass

            self.root.after(150, do_live_drag)

        btn_reverse_drag = ttk.Button(df_row1, text="⇄ Reverse (Straight/Backward)", command=reverse_drag_direction)
        btn_reverse_drag.pack(side="left", padx=4)

        ttk.Button(df_row1, text="🎯 End Only", command=pick_drag_end_only).pack(side="left", padx=4)

        df_row2 = ttk.Frame(drag_frame)
        df_row2.pack(fill="x", pady=(4, 2))
        btn_pick_drag_path = ttk.Button(df_row2, text="🎯 Drag to Pick Path (Start ➔ End)", command=pick_drag_path)
        btn_pick_drag_path.pack(side="left", padx=(0, 6))

        btn_test_drag_tab1 = ttk.Button(df_row2, text="🚀 Test Drag Live on Screen", command=test_drag_live)
        btn_test_drag_tab1.pack(side="left", padx=4)

        df_row3 = ttk.Frame(drag_frame)
        df_row3.pack(fill="x", pady=(3, 2))
        drag_info_lbl = ttk.Label(df_row3, text="", font=("Consolas", 9, "bold"), foreground="#00aa66")
        drag_info_lbl.pack(side="left")

        def _update_drag_info(*_):
            try:
                x1 = int(x_var.get())
                y1 = int(y_var.get())
                x2 = int(drag_x_var.get())
                y2 = int(drag_y_var.get())
                dx = x2 - x1
                dy = y2 - y1
                dist = int(round(math.hypot(dx, dy)))
                ns = "Up" if dy < -10 else ("Down" if dy > 10 else "")
                ew = "Left" if dx < -10 else ("Right" if dx > 10 else "")
                dir_str = f"{ns}-{ew}" if (ns and ew) else (ns or ew or "Tap in Place")
                drag_info_lbl.config(
                    text=f"↔ Vector: ({dx:+d}, {dy:+d}) | Distance: {dist}px | Direction: {dir_str}",
                    foreground="#00aa66" if dist > 0 else "#888888"
                )
                if 'drag_tab2_status_lbl' in locals() and drag_tab2_status_lbl.winfo_exists():
                    drag_tab2_status_lbl.config(
                        text=f"↔ Drag: ({x1},{y1}) ➔ ({x2},{y2}) | Dist: {dist}px | Dir: {dir_str}",
                        foreground="#00aa66" if dist > 0 else "#888888"
                    )
            except Exception:
                drag_info_lbl.config(text="")

        x_var.trace_add("write", _update_drag_info)
        y_var.trace_add("write", _update_drag_info)
        drag_x_var.trace_add("write", _update_drag_info)
        drag_y_var.trace_add("write", _update_drag_info)
        _update_drag_info()

        # Hotkey Configuration Frame (Visible when Action Type is 'hotkey')
        hotkey_input_frame = ttk.LabelFrame(tab1, text="⌨️ Hotkey Command Setup", padding=6)
        hotkey_input_frame.grid(row=3, column=0, columnspan=2, sticky="ew", pady=3)

        # Preset selection
        hk_p_row = ttk.Frame(hotkey_input_frame)
        hk_p_row.pack(fill="x", pady=2)
        ttk.Label(hk_p_row, text="Preset:").pack(side="left")
        hk_preset_var = tk.StringVar(value="")
        hk_preset_combo = ttk.Combobox(
            hk_p_row, textvariable=hk_preset_var,
            values=[name for name, _ in HOTKEY_PRESETS],
            state="readonly", width=34
        )
        hk_preset_combo.pack(side="left", padx=(4, 6))

        # Command text entry
        hk_t_row = ttk.Frame(hotkey_input_frame)
        hk_t_row.pack(fill="x", pady=2)
        ttk.Label(hk_t_row, text="Keys:").pack(side="left")
        cur_hk = getattr(action, "hotkey_keys", "ctrl+shift+5")
        hotkey_var = tk.StringVar(value=cur_hk)
        hotkey_entry = ttk.Entry(hk_t_row, textvariable=hotkey_var, width=22)
        hotkey_entry.pack(side="left", padx=(4, 6))

        hk_preview_badge = tk.Label(
            hk_t_row, text=f"[ {format_hotkey_string(cur_hk)} ]",
            font=("Segoe UI", 9, "bold"), bg="#22272e", fg="#58a6ff",
            padx=6, pady=1
        )
        hk_preview_badge.pack(side="left", padx=2)

        # Modifier Checkboxes + Key Entry for easy configuration
        hk_mod_row = ttk.Frame(hotkey_input_frame)
        hk_mod_row.pack(fill="x", pady=(3, 1))

        mod_ctrl_var = tk.BooleanVar(value=False)
        mod_shift_var = tk.BooleanVar(value=False)
        mod_alt_var = tk.BooleanVar(value=False)
        mod_win_var = tk.BooleanVar(value=False)
        main_key_var = tk.StringVar(value="")

        def _sync_checkboxes_from_str(s):
            mods, keys = parse_hotkey_string(s)
            mod_ctrl_var.set(0x11 in mods)
            mod_shift_var.set(0x10 in mods)
            mod_alt_var.set(0x12 in mods)
            mod_win_var.set(0x5B in mods)
            if keys:
                from input_sender import VK_NAME_MAP
                main_key_var.set(VK_NAME_MAP.get(keys[0], chr(keys[0]) if 0x30 <= keys[0] <= 0x5A else str(keys[0])))
            hk_preview_badge.config(text=f"[ {format_hotkey_string(s)} ]")

        def _sync_str_from_checkboxes(*_):
            tokens = []
            if mod_ctrl_var.get(): tokens.append("ctrl")
            if mod_shift_var.get(): tokens.append("shift")
            if mod_alt_var.get(): tokens.append("alt")
            if mod_win_var.get(): tokens.append("win")
            k = main_key_var.get().strip()
            if k: tokens.append(k)
            new_s = "+".join(tokens) if tokens else ""
            hotkey_var.set(new_s)
            hk_preview_badge.config(text=f"[ {format_hotkey_string(new_s)} ]")

        _sync_checkboxes_from_str(cur_hk)

        def _on_preset_selected(*_):
            choice = hk_preset_var.get()
            for name, val in HOTKEY_PRESETS:
                if name == choice and val:
                    hotkey_var.set(val)
                    _sync_checkboxes_from_str(val)
                    break

        hk_preset_combo.bind("<<ComboboxSelected>>", _on_preset_selected)

        ttk.Checkbutton(hk_mod_row, text="Ctrl", variable=mod_ctrl_var, command=_sync_str_from_checkboxes).pack(side="left")
        ttk.Checkbutton(hk_mod_row, text="Shift", variable=mod_shift_var, command=_sync_str_from_checkboxes).pack(side="left", padx=2)
        ttk.Checkbutton(hk_mod_row, text="Alt", variable=mod_alt_var, command=_sync_str_from_checkboxes).pack(side="left", padx=2)
        ttk.Checkbutton(hk_mod_row, text="Win", variable=mod_win_var, command=_sync_str_from_checkboxes).pack(side="left", padx=2)
        ttk.Label(hk_mod_row, text=" Key:").pack(side="left", padx=(4, 1))
        key_ent = ttk.Entry(hk_mod_row, textvariable=main_key_var, width=6)
        key_ent.pack(side="left", padx=2)
        key_ent.bind("<KeyRelease>", lambda e: _sync_str_from_checkboxes())
        hotkey_entry.bind("<KeyRelease>", lambda e: _sync_checkboxes_from_str(hotkey_var.get()))

        # Quick 1-Click Arrow Buttons (↑, ↓, ←, →)
        def _set_arrow(direction):
            main_key_var.set(direction)
            _sync_str_from_checkboxes()

        ttk.Button(hk_mod_row, text="↑", width=2, command=lambda: _set_arrow("Up")).pack(side="left", padx=1)
        ttk.Button(hk_mod_row, text="↓", width=2, command=lambda: _set_arrow("Down")).pack(side="left", padx=1)
        ttk.Button(hk_mod_row, text="←", width=2, command=lambda: _set_arrow("Left")).pack(side="left", padx=1)
        ttk.Button(hk_mod_row, text="→", width=2, command=lambda: _set_arrow("Right")).pack(side="left", padx=1)

        # Allow pressing physical arrow keys directly in Key entry
        def _on_entry_arrow(event):
            key_name = event.keysym.lower()
            if key_name in ("up", "down", "left", "right"):
                main_key_var.set(key_name.capitalize())
                _sync_str_from_checkboxes()
                return "break"

        key_ent.bind("<Up>", _on_entry_arrow)
        key_ent.bind("<Down>", _on_entry_arrow)
        key_ent.bind("<Left>", _on_entry_arrow)
        key_ent.bind("<Right>", _on_entry_arrow)

        # Pinch / Zoom Configuration Frame (Visible when Action Type is 'pinch')
        pinch_frame = ttk.LabelFrame(tab1, text="🤏 Two-Finger Pinch / Zoom Setup (Clamp Inwards & Outward Motion)", padding=6)
        pinch_frame.grid(row=3, column=0, columnspan=2, sticky="ew", pady=3)

        # Coordinate Variables for Finger 1 & Finger 2
        init_span = int(getattr(action, "pinch_span", 300) or 300)
        init_f1_x = getattr(action, "pinch_x1", 0)
        init_f1_y = getattr(action, "pinch_y1", 0)
        init_f2_x = getattr(action, "pinch_x2", 0)
        init_f2_y = getattr(action, "pinch_y2", 0)

        # Smart fallback from existing action coordinates if not explicitly set
        if init_f1_x <= 0 and init_f1_y <= 0:
            if getattr(action, "x", 0) > 0 and getattr(action, "drag_to_x", 0) > 0:
                init_f1_x = action.x
                init_f1_y = action.y
                init_f2_x = action.drag_to_x
                init_f2_y = action.drag_to_y
            elif getattr(action, "x", 0) > 0:
                init_f1_x = max(0, action.x - init_span // 2)
                init_f1_y = action.y
                init_f2_x = action.x + init_span // 2
                init_f2_y = action.y

        pinch_x1_var = tk.StringVar(value=str(init_f1_x if init_f1_x > 0 else ""))
        pinch_y1_var = tk.StringVar(value=str(init_f1_y if init_f1_y > 0 else ""))
        pinch_x2_var = tk.StringVar(value=str(init_f2_x if init_f2_x > 0 else ""))
        pinch_y2_var = tk.StringVar(value=str(init_f2_y if init_f2_y > 0 else ""))

        pinch_dir_var = tk.StringVar(value=getattr(action, "pinch_direction", "zoom_out") or "zoom_out")
        pinch_method_var = tk.StringVar(value=getattr(action, "pinch_method", "auto") or "auto")
        pinch_span_var = tk.StringVar(value=str(init_span))
        pinch_duration_var = tk.StringVar(value=str(getattr(action, "pinch_duration", 0.35) or 0.35))

        # Row 1: Two Finger Positions
        pf_row1 = ttk.Frame(pinch_frame)
        pf_row1.pack(fill="x", pady=2)
        ttk.Label(pf_row1, text="Finger 1 (X1, Y1):", font=("Segoe UI", 9, "bold")).pack(side="left")
        f1_x_entry = ttk.Entry(pf_row1, textvariable=pinch_x1_var, width=5)
        f1_x_entry.pack(side="left", padx=2)
        f1_y_entry = ttk.Entry(pf_row1, textvariable=pinch_y1_var, width=5)
        f1_y_entry.pack(side="left", padx=2)

        def pick_f1():
            dlg.grab_release()
            dlg.withdraw()
            def on_pick1(px, py):
                pinch_x1_var.set(str(px))
                pinch_y1_var.set(str(py))
                _sync_span_and_center_from_fingers()
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()
            self.root.after(150, lambda: PositionPicker(self.root, on_pick1))

        ttk.Button(pf_row1, text="📍 Pick F1", command=pick_f1).pack(side="left", padx=(2, 8))

        ttk.Label(pf_row1, text="Finger 2 (X2, Y2):", font=("Segoe UI", 9, "bold")).pack(side="left")
        f2_x_entry = ttk.Entry(pf_row1, textvariable=pinch_x2_var, width=5)
        f2_x_entry.pack(side="left", padx=2)
        f2_y_entry = ttk.Entry(pf_row1, textvariable=pinch_y2_var, width=5)
        f2_y_entry.pack(side="left", padx=2)

        def pick_f2():
            dlg.grab_release()
            dlg.withdraw()
            def on_pick2(px, py):
                pinch_x2_var.set(str(px))
                pinch_y2_var.set(str(py))
                _sync_span_and_center_from_fingers()
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()
            self.root.after(150, lambda: PositionPicker(self.root, on_pick2))

        ttk.Button(pf_row1, text="📍 Pick F2", command=pick_f2).pack(side="left", padx=(2, 6))

        def pick_both_fingers_drag():
            dlg.grab_release()
            dlg.withdraw()
            def on_drag_picked(sx, sy, ex, ey):
                pinch_x1_var.set(str(sx))
                pinch_y1_var.set(str(sy))
                pinch_x2_var.set(str(ex))
                pinch_y2_var.set(str(ey))
                _sync_span_and_center_from_fingers()
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()
            self.root.after(150, lambda: DragPicker(self.root, on_drag_picked))

        ttk.Button(pf_row1, text="📐 Drag Both Fingers", command=pick_both_fingers_drag).pack(side="left", padx=2)

        # Row 2: Sync from Describe Box or BlueStacks Center
        pf_row2 = ttk.Frame(pinch_frame)
        pf_row2.pack(fill="x", pady=2)

        def sync_from_describe_box():
            try:
                bx1 = int(box_x1_var.get() or "0")
                by1 = int(box_y1_var.get() or "0")
                bx2 = int(box_x2_var.get() or "0")
                by2 = int(box_y2_var.get() or "0")
                if bx2 > bx1 and by2 > by1:
                    cy = (by1 + by2) // 2
                    pinch_x1_var.set(str(bx1 + 10))
                    pinch_y1_var.set(str(cy))
                    pinch_x2_var.set(str(bx2 - 10))
                    pinch_y2_var.set(str(cy))
                    _sync_span_and_center_from_fingers()
                else:
                    messagebox.showinfo("Describe Box", "Please set valid Box X1, Y1, X2, Y2 in the Record Info frame first.", parent=dlg)
            except Exception as e:
                messagebox.showerror("Error", f"Could not sync from box: {e}", parent=dlg)

        ttk.Button(pf_row2, text="📦 Use Describe Box / Region", command=sync_from_describe_box).pack(side="left", padx=2)

        def auto_center_bluestacks():
            try:
                from anomaly_detector import get_bluestacks_rect
                rect = get_bluestacks_rect()
                span_val = int(pinch_span_var.get() or "300")
                if rect:
                    cx = rect[0] + rect[2] // 2
                    cy = rect[1] + rect[3] // 2
                else:
                    sw, sh = get_screen_size()
                    cx, cy = sw // 2, sh // 2
                half = span_val // 2
                pinch_x1_var.set(str(cx - half))
                pinch_y1_var.set(str(cy))
                pinch_x2_var.set(str(cx + half))
                pinch_y2_var.set(str(cy))
                x_var.set(str(cx))
                y_var.set(str(cy))
                _update_pinch_info()
            except Exception as e:
                messagebox.showerror("Error", f"Failed to center on BlueStacks: {e}", parent=dlg)

        ttk.Button(pf_row2, text="🖥️ Center on BlueStacks", command=auto_center_bluestacks).pack(side="left", padx=2)

        midpoint_lbl = ttk.Label(pf_row2, text="", font=("Segoe UI", 9, "bold"), foreground="#2980b9")
        midpoint_lbl.pack(side="left", padx=(8, 2))

        # Row 3: Direction selection (Zoom Out / Clamp vs Zoom In / Spread)
        pf_row3 = ttk.Frame(pinch_frame)
        pf_row3.pack(fill="x", pady=2)
        ttk.Label(pf_row3, text="Gesture / Action:", font=("Segoe UI", 9, "bold")).pack(side="left")
        pinch_dir_combo = ttk.Combobox(
            pf_row3, textvariable=pinch_dir_var,
            values=["zoom_out", "zoom_in"],
            state="readonly", width=12
        )
        pinch_dir_combo.pack(side="left", padx=(4, 6))

        def _set_pinch_dir(d_val):
            pinch_dir_var.set(d_val)
            _update_pinch_info()

        ttk.Button(pf_row3, text="🤏 Move Together Inwards (Zoom Out)", command=lambda: _set_pinch_dir("zoom_out")).pack(side="left", padx=2)
        ttk.Button(pf_row3, text="👐 Move Outwards (Zoom In)", command=lambda: _set_pinch_dir("zoom_in")).pack(side="left", padx=2)

        # Row 4: Method selection
        pf_row4 = ttk.Frame(pinch_frame)
        pf_row4.pack(fill="x", pady=2)
        ttk.Label(pf_row4, text="Method:", font=("Segoe UI", 9, "bold")).pack(side="left")
        pinch_method_combo = ttk.Combobox(
            pf_row4, textvariable=pinch_method_var,
            values=["auto", "ctrl_wheel", "bluestacks_keys", "hotkey", "touch"],
            state="readonly", width=16
        )
        pinch_method_combo.pack(side="left", padx=(4, 6))
        ttk.Label(pf_row4, text="💡 auto: BlueStacks Dual-Finger Arrow Zoom + Ctrl-Wheel (NO dragging, 100% reliable zoom)", font=("Segoe UI", 8, "italic"), foreground="#888888").pack(side="left")

        # Row 5: Span & Duration controls
        pf_row5 = ttk.Frame(pinch_frame)
        pf_row5.pack(fill="x", pady=2)
        ttk.Label(pf_row5, text="Span (px):").pack(side="left")
        pinch_span_entry = ttk.Entry(pf_row5, textvariable=pinch_span_var, width=5)
        pinch_span_entry.pack(side="left", padx=(2, 8))

        ttk.Label(pf_row5, text="Stroke Speed (s):").pack(side="left")
        pinch_dur_entry = ttk.Entry(pf_row5, textvariable=pinch_duration_var, width=5)
        pinch_dur_entry.pack(side="left", padx=(2, 8))

        # Row 6: Live Test & Summary Info
        pf_row6 = ttk.Frame(pinch_frame)
        pf_row6.pack(fill="x", pady=(4, 2))

        def test_pinch_live():
            """Physically executes the pinch/zoom motion live on screen right now so the user can verify."""
            try:
                x1 = int(pinch_x1_var.get() or "0")
                y1 = int(pinch_y1_var.get() or "0")
                x2 = int(pinch_x2_var.get() or "0")
                y2 = int(pinch_y2_var.get() or "0")
                f1_pt = (x1, y1) if (x1 > 0 or y1 > 0) else None
                f2_pt = (x2, y2) if (x2 > 0 or y2 > 0) else None
                cx = int(x_var.get() or "0")
                cy = int(y_var.get() or "0")
                d_val = pinch_dir_var.get()
                m_val = pinch_method_var.get()
                span_val = int(pinch_span_var.get() or "300")
                dur_val = float(pinch_duration_var.get() or "0.35")
                reps = max(1, int(repeat_var.get() or "1"))
            except Exception as ex:
                messagebox.showerror("Invalid Input", f"Invalid parameters for pinch gesture:\n{ex}", parent=dlg)
                return

            dlg.grab_release()
            dlg.withdraw()

            def do_live_pinch():
                try:
                    from anomaly_detector import focus_bluestacks_window
                    focus_bluestacks_window()
                except Exception:
                    pass
                time.sleep(0.15)
                from pinch_engine import perform_pinch_zoom
                res = perform_pinch_zoom(
                    direction=d_val,
                    method=m_val,
                    f1=f1_pt,
                    f2=f2_pt,
                    cx=cx if cx > 0 else None,
                    cy=cy if cy > 0 else None,
                    span=span_val,
                    duration_sec=dur_val,
                    repeat=reps
                )
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()
                used_c = res["center"]
                used_f1 = res["f1"]
                used_f2 = res["f2"]
                d_name = "Pinch In / Move Together Inwards (Zoom Out)" if d_val == "zoom_out" else "Pinch Out / Move Outwards (Zoom In)"
                touch_note = "✅ Injected" if res.get("touch_injected") else ("⚠️ Physical digitizer not active in session — used BlueStacks Multi-Touch Keys & Wheel" if not res.get("touch_supported", True) else "No")
                messagebox.showinfo(
                    "Pinch / Zoom Test Completed",
                    f"✅ Successfully executed {d_name}!\n\n"
                    f"• Finger 1: ({used_f1[0]}, {used_f1[1]})\n"
                    f"• Finger 2: ({used_f2[0]}, {used_f2[1]})\n"
                    f"• Midpoint / Center: ({used_c[0]}, {used_c[1]})\n"
                    f"• Span: {res.get('span', span_val)} px\n"
                    f"• Method Used: {m_val.upper()}\n"
                    f"• BlueStacks Dual-Finger Arrow Keys: {'✅ Yes (Down/Up Arrow)' if res.get('arrow_keys_dispatched') else 'No'}\n"
                    f"• Ctrl + Wheel: {'✅ Yes' if res.get('wheel_dispatched') else 'No'}\n"
                    f"• Mouse Dragging: ❌ None (Zero Dragging)\n"
                    f"• Physical Touch API: {touch_note}\n"
                    f"• Repetitions: {reps} time(s)",
                    parent=dlg
                )

            self.root.after(150, do_live_pinch)

        btn_test_pinch = ttk.Button(pf_row6, text="🔍 Test Gesture Live (On Screen)", command=test_pinch_live)
        btn_test_pinch.pack(side="left", padx=(0, 6))

        pinch_info_lbl = ttk.Label(pf_row6, text="", font=("Consolas", 9, "bold"), foreground="#00aa66")
        pinch_info_lbl.pack(side="left")

        def _sync_span_and_center_from_fingers(*_):
            try:
                x1 = int(pinch_x1_var.get() or "0")
                y1 = int(pinch_y1_var.get() or "0")
                x2 = int(pinch_x2_var.get() or "0")
                y2 = int(pinch_y2_var.get() or "0")
                if (x1 > 0 or y1 > 0) and (x2 > 0 or y2 > 0) and (x1 != x2 or y1 != y2):
                    dist = int(round(math.hypot(x2 - x1, y2 - y1)))
                    mid_x = (x1 + x2) // 2
                    mid_y = (y1 + y2) // 2
                    pinch_span_var.set(str(dist))
                    x_var.set(str(mid_x))
                    y_var.set(str(mid_y))
                    midpoint_lbl.config(text=f"Midpoint: ({mid_x}, {mid_y}) | Span: {dist}px")
            except Exception:
                pass
            _update_pinch_info()

        def _update_pinch_info(*_):
            try:
                x1 = int(pinch_x1_var.get() or "0")
                y1 = int(pinch_y1_var.get() or "0")
                x2 = int(pinch_x2_var.get() or "0")
                y2 = int(pinch_y2_var.get() or "0")
                cx = int(x_var.get() or "0")
                cy = int(y_var.get() or "0")
                raw_d = pinch_dir_var.get()
                is_out = "zoom_in" not in raw_d.lower()
                icon = "🤏" if is_out else "👐"
                txt = "Move Together Inwards (Zoom Out)" if is_out else "Move Outwards (Zoom In)"
                arrow = "-> <-" if is_out else "<- ->"
                m_str = pinch_method_var.get() or "auto"
                if x1 > 0 and x2 > 0:
                    pinch_info_lbl.config(
                        text=f"{icon} {txt}: F1({x1},{y1}) {arrow} F2({x2},{y2}) [{m_str}]",
                        foreground="#00aa66"
                    )
                else:
                    c_str = f"({cx}, {cy})" if (cx > 0 and cy > 0) else "BlueStacks Center"
                    pinch_info_lbl.config(
                        text=f"{icon} {txt} @ {c_str} [{m_str}]",
                        foreground="#00aa66"
                    )
            except Exception:
                pinch_info_lbl.config(text="")

        pinch_x1_var.trace_add("write", _sync_span_and_center_from_fingers)
        pinch_y1_var.trace_add("write", _sync_span_and_center_from_fingers)
        pinch_x2_var.trace_add("write", _sync_span_and_center_from_fingers)
        pinch_y2_var.trace_add("write", _sync_span_and_center_from_fingers)
        pinch_dir_var.trace_add("write", _update_pinch_info)
        pinch_method_var.trace_add("write", _update_pinch_info)
        _sync_span_and_center_from_fingers()
        _update_pinch_info()

        # ── Live Screen Gesture / Movement Recorder Frame (Visible when Action Type is 'record') ──
        record_frame = ttk.LabelFrame(tab1, text="🔴 Live Screen Movement & Touch/Click Recorder (Exact Replay)", padding=6)
        record_frame.grid(row=3, column=0, columnspan=2, sticky="ew", pady=3)

        recorded_events_buf = [dict(ev) for ev in (getattr(action, "recorded_events", None) or [])]
        record_speed_var = tk.StringVar(value=str(getattr(action, "record_speed", 1.0) or 1.0))
        record_kbd_var = tk.BooleanVar(value=bool(getattr(action, "record_include_keyboard", True)))
        record_hover_var = tk.BooleanVar(value=bool(getattr(action, "record_include_hover", True)))

        rf_row1 = ttk.Frame(record_frame)
        rf_row1.pack(fill="x", pady=2)

        def _update_record_summary(*_):
            try:
                from gesture_recorder import summarize_recorded_events
                stats = summarize_recorded_events(recorded_events_buf)
                if stats["count"] > 0:
                    spd_txt = record_speed_var.get() or "1.0"
                    record_status_lbl.config(
                        text=f"✅ Recorded: {stats['summary_text']} @ {spd_txt}x speed",
                        foreground="#00aa66"
                    )
                else:
                    record_status_lbl.config(
                        text="⚠️ No movement recorded yet — click 'Start Recording' below!",
                        foreground="#cc6600"
                    )
            except Exception as ex:
                record_status_lbl.config(text=f"Status: {len(recorded_events_buf)} events ({ex})", foreground="#888888")

        def start_live_recording():
            """Minimizes dialog, shows floating Stop HUD, and captures exact live movements/clicks/touches/keys."""
            from gesture_recorder import GestureRecorder, summarize_recorded_events

            pins_were_visible = False
            if hasattr(self, "pin_manager") and self.pin_manager.visible:
                pins_were_visible = True
                self.pin_manager.hide()

            dlg.grab_release()
            dlg.withdraw()

            # Compact always-on-top floating recording indicator at top-center of screen
            hud = tk.Toplevel(self.root)
            hud.overrideredirect(True)
            hud.attributes("-topmost", True)
            hud.configure(bg="#1a0b0b", highlightbackground="#ff3333", highlightthickness=2)

            sw = self.root.winfo_screenwidth()
            hud_w, hud_h = 460, 42
            hud.geometry(f"{hud_w}x{hud_h}+{(sw - hud_w) // 2}+12")

            hud_lbl = tk.Label(
                hud,
                text="🔴 RECORDING... | 0 events | 0.0s | Press ESC or F9 to Stop",
                bg="#1a0b0b", fg="#ff6666", font=("Segoe UI", 9, "bold"), padx=10
            )
            hud_lbl.pack(side="left", fill="y")

            recorder_holder = {"rec": None, "finished": False}

            def get_hud_rect():
                try:
                    if hud.winfo_exists():
                        hx = hud.winfo_rootx()
                        hy = hud.winfo_rooty()
                        hw = hud.winfo_width()
                        hh = hud.winfo_height()
                        return (hx - 4, hy - 4, hx + hw + 4, hy + hh + 4)
                except Exception:
                    pass
                return None

            def finish_on_ui(cleaned_events):
                if recorder_holder["finished"]:
                    return
                recorder_holder["finished"] = True
                try:
                    if hud.winfo_exists():
                        hud.destroy()
                except Exception:
                    pass
                if pins_were_visible:
                    try:
                        self.pin_manager.show()
                    except Exception:
                        pass

                recorded_events_buf.clear()
                recorded_events_buf.extend(cleaned_events)

                # Update anchor X, Y from first recorded mouse/touch event
                stats = summarize_recorded_events(recorded_events_buf)
                fx, fy = stats.get("first_pos", (0, 0))
                if fx > 0 or fy > 0:
                    x_var.set(str(fx))
                    y_var.set(str(fy))

                _update_record_summary()
                try:
                    dlg.deiconify()
                    dlg.grab_set()
                    dlg.focus_force()
                except Exception:
                    pass

            def on_stop_from_thread(cleaned_events):
                self.root.after(0, lambda: finish_on_ui(cleaned_events))

            def on_stop_btn_click():
                rec = recorder_holder.get("rec")
                if rec:
                    rec.stop()

            stop_btn = tk.Button(
                hud, text="⏹ Stop", command=on_stop_btn_click,
                bg="#cc2222", fg="white", font=("Segoe UI", 9, "bold"),
                relief="flat", padx=10, cursor="hand2"
            )
            stop_btn.pack(side="right", padx=6, pady=5)

            rec = GestureRecorder(
                record_keyboard=record_kbd_var.get(),
                record_hover_moves=record_hover_var.get(),
                ignore_rect_fn=get_hud_rect,
                on_stop_fn=on_stop_from_thread
            )
            recorder_holder["rec"] = rec

            def begin_capture():
                if not rec.start():
                    finish_on_ui([])
                    messagebox.showerror("Recording Error", "Could not start Windows input hook.", parent=dlg)
                    return

                def tick_hud():
                    if recorder_holder["finished"] or not rec.is_recording:
                        return
                    try:
                        if hud.winfo_exists():
                            hud_lbl.config(
                                text=f"🔴 RECORDING... | {rec.event_count} events | {rec.elapsed:.1f}s | ESC/F9 to Stop"
                            )
                            hud.after(100, tick_hud)
                    except Exception:
                        pass

                hud.after(100, tick_hud)

            # Brief 180ms pause so the dialog hides completely before recording begins
            self.root.after(180, begin_capture)

        def test_replay_live():
            """Replays the recorded gesture live on screen right now so the user can verify it."""
            if not recorded_events_buf:
                messagebox.showinfo("No Recording", "Please click '🔴 Start Recording' first to capture a movement.", parent=dlg)
                return
            try:
                spd_val = max(0.1, float(record_speed_var.get() or "1.0"))
                reps = max(1, int(repeat_var.get() or "1"))
            except Exception as ex:
                messagebox.showerror("Invalid Input", f"Invalid playback speed or repeat:\n{ex}", parent=dlg)
                return

            dlg.grab_release()
            dlg.withdraw()

            def do_live_replay():
                from gesture_recorder import replay_recorded_events
                time.sleep(0.2)
                res = replay_recorded_events(
                    events=recorded_events_buf,
                    speed=spd_val,
                    repeat=reps,
                    logger_fn=self._log
                )
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()
                messagebox.showinfo(
                    "Recorded Replay Completed",
                    f"✅ Replayed {res.get('events_replayed', 0)} events!\n\n"
                    f"• Speed: {spd_val:g}x\n"
                    f"• Repeats Completed: {res.get('repeats_completed', 0)} / {reps}",
                    parent=dlg
                )

            self.root.after(150, do_live_replay)

        def clear_recording():
            recorded_events_buf.clear()
            _update_record_summary()

        btn_start_rec = tk.Button(
            rf_row1, text="🔴 Start Recording (ESC / F9 to Stop)",
            command=start_live_recording,
            bg="#d93025", fg="white", font=("Segoe UI", 9, "bold"),
            padx=10, pady=2, cursor="hand2"
        )
        btn_start_rec.pack(side="left", padx=(0, 6))

        ttk.Button(rf_row1, text="▶️ Replay Test (Live Screen)", command=test_replay_live).pack(side="left", padx=2)
        ttk.Button(rf_row1, text="🗑️ Clear", command=clear_recording).pack(side="left", padx=2)

        rf_row2 = ttk.Frame(record_frame)
        rf_row2.pack(fill="x", pady=2)
        ttk.Label(rf_row2, text="Playback Speed:", font=("Segoe UI", 9, "bold")).pack(side="left")
        rec_speed_combo = ttk.Combobox(
            rf_row2, textvariable=record_speed_var,
            values=["0.5", "0.75", "1.0", "1.25", "1.5", "2.0", "3.0"],
            width=6
        )
        rec_speed_combo.pack(side="left", padx=(4, 10))
        ttk.Checkbutton(rf_row2, text="⌨️ Record Keys", variable=record_kbd_var).pack(side="left", padx=(0, 8))
        ttk.Checkbutton(rf_row2, text="🖱️ Record Full Hover Path", variable=record_hover_var).pack(side="left")

        rf_row3 = ttk.Frame(record_frame)
        rf_row3.pack(fill="x", pady=(3, 1))
        record_status_lbl = ttk.Label(rf_row3, text="", font=("Consolas", 9, "bold"))
        record_status_lbl.pack(side="left")

        rf_row4 = ttk.Frame(record_frame)
        rf_row4.pack(fill="x", pady=(1, 0))
        ttk.Label(
            rf_row4,
            text="💡 Captures exact screen movements, clicks, drags, touch swipes, scrolls & keys — replays identically when this step runs.",
            font=("Segoe UI", 8, "italic"), foreground="#888888"
        ).pack(side="left")

        record_speed_var.trace_add("write", _update_record_summary)
        _update_record_summary()

        # Record Info & Specific Building Setup (Visible when Action Type is 'record_info', 'builder_status', or 'upgrade a specific building')
        box_frame = ttk.LabelFrame(tab1, text="📦 Record Info Screen Box Setup", padding=6)
        box_frame.grid(row=3, column=0, columnspan=2, sticky="ew", pady=3)

        # Target Building Row (for 'upgrade a specific building')
        bf_target_frame = ttk.Frame(box_frame)
        bf_target_frame.pack(fill="x", pady=(2, 4))
        ttk.Label(bf_target_frame, text="Target Building:", font=("Segoe UI", 9, "bold")).pack(side="left")
        target_building_var = tk.StringVar(value=getattr(action, "target_building", ""))
        target_b_entry = ttk.Entry(bf_target_frame, textvariable=target_building_var, width=22)
        target_b_entry.pack(side="left", padx=3)

        ttk.Label(bf_target_frame, text="Scanned:").pack(side="left", padx=(4, 2))

        def _get_scanned_card_options():
            opts = []
            try:
                scanned_p = os.path.join("logs", "recorded_info.json")
                if os.path.exists(scanned_p):
                    with open(scanned_p, "r", encoding="utf-8") as f:
                        s_data = json.load(f)
                    for sc in s_data.get("cards", []):
                        sn = sc.get("name", "Unknown")
                        ss = f" ({sc.get('subtitle')})" if sc.get("subtitle") else ""
                        scost = f"{sc.get('cost', 0):,} {sc.get('resource', '')}".strip() if sc.get("cost") else "N/A"
                        st = f" [{sc.get('time')}]" if sc.get("time") else ""
                        item_str = f"{sn}{ss} — {scost}{st}".strip()
                        if item_str not in opts:
                            opts.append(item_str)
            except Exception:
                pass
            return opts

        scanned_options = _get_scanned_card_options()
        scanned_cards_combo = ttk.Combobox(
            bf_target_frame,
            values=scanned_options,
            state="readonly" if scanned_options else "normal",
            width=24
        )
        if scanned_options:
            scanned_cards_combo.set(scanned_options[0])
        scanned_cards_combo.pack(side="left", padx=2)

        def _on_scanned_card_selected(event=None):
            val = scanned_cards_combo.get()
            if val:
                target_building_var.set(val)

        scanned_cards_combo.bind("<<ComboboxSelected>>", _on_scanned_card_selected)

        def _refresh_scanned_cards():
            new_opts = _get_scanned_card_options()
            scanned_cards_combo["values"] = new_opts
            if new_opts:
                scanned_cards_combo.config(state="readonly")
                if not target_building_var.get():
                    target_building_var.set(new_opts[0])
            else:
                messagebox.showinfo("No Scanned Info", "No recent scan data found in logs/recorded_info.json.\nRun record_info first to scan cards.", parent=dlg)

        ttk.Button(bf_target_frame, text="🔄", width=3, command=_refresh_scanned_cards).pack(side="left", padx=2)

        # Setting / Describe Box Setup Row (for 'setting' action)
        bf_setting_frame = ttk.Frame(box_frame)

        # Row A: Target text/query with quick presets
        bf_s_row1 = ttk.Frame(bf_setting_frame)
        bf_s_row1.pack(fill="x", pady=2)
        ttk.Label(bf_s_row1, text="Target Text / Selector:", font=("Segoe UI", 9, "bold")).pack(side="left")
        setting_query_var = tk.StringVar(value=getattr(action, "setting_query", "720P | Smart Ratio | 5s") or "720P | Smart Ratio | 5s")
        setting_q_entry = ttk.Entry(bf_s_row1, textvariable=setting_query_var, width=24)
        setting_q_entry.pack(side="left", padx=(4, 6))

        def _set_sq(val):
            setting_query_var.set(val)

        ttk.Button(bf_s_row1, text="720P", width=4, command=lambda: _set_sq("720P")).pack(side="left", padx=1)
        ttk.Button(bf_s_row1, text="Ratio", width=5, command=lambda: _set_sq("Smart Ratio")).pack(side="left", padx=1)
        ttk.Button(bf_s_row1, text="5s", width=3, command=lambda: _set_sq("5s")).pack(side="left", padx=1)
        ttk.Button(bf_s_row1, text="Pill", width=4, command=lambda: _set_sq("720P | Smart Ratio | 5s")).pack(side="left", padx=1)
        ttk.Button(bf_s_row1, text="🎚️ Icon", width=6, command=lambda: _set_sq("setting")).pack(side="left", padx=1)

        # Row B: Strategy & Click Target
        bf_s_row2 = ttk.Frame(bf_setting_frame)
        bf_s_row2.pack(fill="x", pady=2)
        ttk.Label(bf_s_row2, text="Strategy:").pack(side="left")
        setting_strategy_var = tk.StringVar(value=getattr(action, "setting_strategy", "auto") or "auto")
        setting_strat_combo = ttk.Combobox(
            bf_s_row2, textvariable=setting_strategy_var,
            values=["auto", "ocr", "template", "dom"],
            state="readonly", width=9
        )
        setting_strat_combo.pack(side="left", padx=(2, 8))

        ttk.Label(bf_s_row2, text="Click Point:").pack(side="left")
        setting_click_target_var = tk.StringVar(value=getattr(action, "setting_click_target", "center") or "center")
        setting_ct_combo = ttk.Combobox(
            bf_s_row2, textvariable=setting_click_target_var,
            values=["center", "icon", "right", "left"],
            state="readonly", width=8
        )
        setting_ct_combo.pack(side="left", padx=2)

        bf_row1 = ttk.Frame(box_frame)
        bf_row1.pack(fill="x", pady=2)
        ttk.Label(bf_row1, text="Top-Left (X1, Y1):", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Label(bf_row1, text=" X1:").pack(side="left")
        box_x1_var = tk.StringVar(value=str(getattr(action, "box_x1", action.x if action.click_type in ("record_info", "collect_info", "scan_info") else 0)))
        ttk.Entry(bf_row1, textvariable=box_x1_var, width=5).pack(side="left", padx=2)
        ttk.Label(bf_row1, text=" Y1:").pack(side="left")
        box_y1_var = tk.StringVar(value=str(getattr(action, "box_y1", action.y if action.click_type in ("record_info", "collect_info", "scan_info") else 0)))
        ttk.Entry(bf_row1, textvariable=box_y1_var, width=5).pack(side="left", padx=2)

        ttk.Label(bf_row1, text="  Bottom-Right (X2, Y2):", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Label(bf_row1, text=" X2:").pack(side="left")
        box_x2_var = tk.StringVar(value=str(getattr(action, "box_x2", getattr(action, "drag_to_x", 0))))
        ttk.Entry(bf_row1, textvariable=box_x2_var, width=5).pack(side="left", padx=2)
        ttk.Label(bf_row1, text=" Y2:").pack(side="left")
        box_y2_var = tk.StringVar(value=str(getattr(action, "box_y2", getattr(action, "drag_to_y", 0))))
        ttk.Entry(bf_row1, textvariable=box_y2_var, width=5).pack(side="left", padx=2)

        def pick_box_region():
            dlg.grab_release()
            dlg.withdraw()

            def on_pick_box(x1, y1, x2, y2):
                box_x1_var.set(str(x1))
                box_y1_var.set(str(y1))
                box_x2_var.set(str(x2))
                box_y2_var.set(str(y2))
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()
                _update_box_info()

            self.root.after(200, lambda: BoxPicker(self.root, on_pick_box))

        def test_record_box_live():
            """Executes live card/info scan on the specified box right now and shows results."""
            try:
                x1 = int(box_x1_var.get() or "0")
                y1 = int(box_y1_var.get() or "0")
                x2 = int(box_x2_var.get() or "0")
                y2 = int(box_y2_var.get() or "0")
                max_s = int(box_scrolls_var.get() or "40")
                box = (x1, y1, x2, y2) if (x2 > x1 and y2 > y1) else None
            except Exception as e:
                messagebox.showerror("Invalid Coordinates", f"Coordinates must be valid integers:\n{e}", parent=dlg)
                return

            try:
                v_choice = village_mode_var.get()
                v_param = None if v_choice in ("auto", "", "none") else v_choice
                cards = self.record_info(box=box, max_scrolls=min(5, max_s), village=v_param)
                if cards:
                    lines = [f"✅ Successfully found {len(cards)} card(s):"]
                    for idx, c in enumerate(cards):
                        c_name = c.get("name", "Unknown")
                        c_sub = f" ({c.get('subtitle')})" if c.get("subtitle") else ""
                        c_cost = f"{c.get('cost', 0):,} {c.get('resource', '')}".strip() if c.get("cost") else "N/A"
                        c_time = f"[{c.get('time', '')}]" if c.get("time") else ""
                        lines.append(f"• Card #{idx+1}: {c_name}{c_sub} | Cost: {c_cost} | Time: {c_time}")
                    msg = "\n".join(lines)
                    messagebox.showinfo("Record Info Live Test", msg, parent=dlg)
                else:
                    messagebox.showwarning(
                        "Record Info Live Test",
                        "⚠️ No cards or info could be extracted from this screen region.\n"
                        "Make sure the building dialog or card list is currently open on screen.",
                        parent=dlg
                    )
            except Exception as ex:
                messagebox.showerror("Scan Error", f"Failed to scan screen box:\n{ex}", parent=dlg)

        def test_builder_status_live():
            """Executes live active builder status scan on the specified box right now and shows results."""
            try:
                x1 = int(box_x1_var.get() or "0")
                y1 = int(box_y1_var.get() or "0")
                x2 = int(box_x2_var.get() or "0")
                y2 = int(box_y2_var.get() or "0")
                box = (x1, y1, x2, y2) if (x2 > x1 and y2 > y1) else None
            except Exception as e:
                messagebox.showerror("Invalid Coordinates", f"Coordinates must be valid integers:\n{e}", parent=dlg)
                return

            try:
                v_choice = village_mode_var.get()
                v_param = None if v_choice in ("auto", "", "none") else v_choice
                rows = self.get_builder_status(box=box, village=v_param)
                if rows:
                    lines = [f"✅ Successfully found {len(rows)} active builder(s):"]
                    for idx, u in enumerate(rows):
                        b_name = u.get("building", "Unknown")
                        b_time = u.get("time_remaining", "N/A")
                        app_str = " [Apprentice Active]" if u.get("has_apprentice") else ""
                        lines.append(f"• Builder #{idx+1}: {b_name}{app_str} | Remaining: {b_time}")
                    msg = "\n".join(lines)
                    messagebox.showinfo("Builder Status Live Test", msg, parent=dlg)
                else:
                    messagebox.showwarning(
                        "Builder Status Live Test",
                        "⚠️ No active builders detected in this screen region.\n"
                        "Make sure the ongoing upgrades dialog/banner is currently open on screen.",
                        parent=dlg
                    )
            except Exception as ex:
                messagebox.showerror("Scan Error", f"Failed to scan builder status:\n{ex}", parent=dlg)

        def test_upgrade_specific_live():
            """Tests locating the target building in the Builder Menu or screen box right now."""
            tb = target_building_var.get().strip()
            if not tb:
                messagebox.showwarning("Target Building Missing", "Please enter or select a target building name first.", parent=dlg)
                return
            try:
                x1 = int(box_x1_var.get() or "0")
                y1 = int(box_y1_var.get() or "0")
                x2 = int(box_x2_var.get() or "0")
                y2 = int(box_y2_var.get() or "0")
                box = (x1, y1, x2, y2) if (x2 > x1 and y2 > y1) else None
                max_s = int(box_scrolls_var.get() or "40")
                v_choice = village_mode_var.get()
                v_param = None if v_choice in ("auto", "", "none") else v_choice
            except Exception as e:
                messagebox.showerror("Invalid Input", f"Invalid input parameters:\n{e}", parent=dlg)
                return

            try:
                from builder_vision import BuilderVisionScanner
                scanner = BuilderVisionScanner(logger=self._log)
                found = scanner.scroll_to_building_card(tb, box=box, max_scrolls=min(5, max_s), village=v_param)
                if found:
                    c = found["card"]
                    cx, cy = found["click_x"], found["click_y"]
                    cost_fmt = f"{c.get('cost', 0):,} {c.get('resource', '')}".strip() if c.get("cost") else "N/A"
                    messagebox.showinfo(
                        "Target Building Found!",
                        f"✅ Found Building Card on Screen!\n\n"
                        f"• Building: {c.get('name')}\n"
                        f"• Status: {c.get('subtitle', 'Available')}\n"
                        f"• Cost: {cost_fmt}\n"
                        f"• Time: {c.get('time', 'N/A')}\n"
                        f"• Click Position: ({cx}, {cy})\n\n"
                        f"This card will be selected and upgraded during sequence execution.",
                        parent=dlg
                    )
                else:
                    messagebox.showwarning(
                        "Building Not Found",
                        f"⚠️ Building '{tb}' was not found in the current menu or box.\n"
                        f"Make sure the Builder Menu or upgrade list is open on screen.",
                        parent=dlg
                    )
            except Exception as ex:
                messagebox.showerror("Search Error", f"Failed to search for target building:\n{ex}", parent=dlg)

        def test_read_code_live():
            """Captures the screen box, extracts the numerical code, copies to clipboard, and shows result."""
            try:
                x1 = int(box_x1_var.get() or "0")
                y1 = int(box_y1_var.get() or "0")
                x2 = int(box_x2_var.get() or "0")
                y2 = int(box_y2_var.get() or "0")
                if x2 <= x1 or y2 <= y1:
                    messagebox.showwarning(
                        "Box Unset",
                        "Please select or enter a valid screen box (X1, Y1, X2, Y2) where the code appears.",
                        parent=dlg
                    )
                    return
                box = (x1, y1, x2, y2)
            except Exception as e:
                messagebox.showerror("Invalid Coordinates", f"Coordinates must be valid integers:\n{e}", parent=dlg)
                return

            try:
                from code_reader import read_code_from_box
                res = read_code_from_box(box)
                if res.get("success"):
                    code = res.get("code")
                    raw = res.get("raw_text")
                    messagebox.showinfo(
                        "Code Extracted & Copied",
                        f"✅ Numerical Code Extracted:\n\n    {code}\n\n"
                        f"📋 Copied directly to Windows Clipboard!\n\n"
                        f"Raw Box Text:\n\"{raw}\"",
                        parent=dlg
                    )
                else:
                    raw = res.get("raw_text", "")
                    err = res.get("error", "Unknown error")
                    messagebox.showwarning(
                        "Code Not Found",
                        f"⚠️ {err}\n\nRaw Text Detected in Box:\n\"{raw}\"\n\n"
                        f"Make sure the box covers the message containing 'code:xxxxxx' or digits.",
                        parent=dlg
                    )
            except Exception as ex:
                messagebox.showerror("OCR Error", f"Failed to read code from screen box:\n{ex}", parent=dlg)

        def test_setting_box_live():
            """Locates the described setting box/pill/element on the live screen and shows detection result & coordinates."""
            sq = setting_query_var.get().strip()
            if not sq:
                messagebox.showwarning("Target Query Missing", "Please enter target text, selector, or template name (e.g. '720P', 'Smart Ratio', '5s', 'setting').", parent=dlg)
                return
            try:
                x1 = int(box_x1_var.get() or "0")
                y1 = int(box_y1_var.get() or "0")
                x2 = int(box_x2_var.get() or "0")
                y2 = int(box_y2_var.get() or "0")
                box = (x1, y1, x2, y2) if (x2 > x1 and y2 > y1) else None
                strategy = setting_strategy_var.get() or "auto"
                click_target = setting_click_target_var.get() or "center"
            except Exception as e:
                messagebox.showerror("Invalid Input", f"Invalid input parameters:\n{e}", parent=dlg)
                return

            try:
                from setting_finder import find_and_locate_setting_box
                res = find_and_locate_setting_box(sq, search_box=box, strategy=strategy, click_target=click_target)
                if res.get("found"):
                    bx = res.get("box", (0, 0, 0, 0))
                    cx = res.get("click_x", 0)
                    cy = res.get("click_y", 0)
                    strat_used = res.get("strategy_used", strategy)
                    conf = res.get("confidence", 1.0)
                    text_det = res.get("text_detected", "")
                    messagebox.showinfo(
                        "Setting Box Located!",
                        f"✅ Found Described Box on Screen!\n\n"
                        f"• Target Query: {sq}\n"
                        f"• Method Used: {strat_used.upper()}\n"
                        f"• Confidence: {conf:.2f}\n"
                        f"• Box Bounds: ({bx[0]}, {bx[1]}) ➔ ({bx[2]}, {bx[3]}) [{bx[2]-bx[0]}×{bx[3]-bx[1]} px]\n"
                        f"• Target Click: ({cx}, {cy}) [{click_target}]\n"
                        + (f"• Detected Text: {text_det}\n" if text_det else "") +
                        f"\nThis box will be clicked accurately during sequence execution.",
                        parent=dlg
                    )
                else:
                    err = res.get("error", "Element not detected")
                    messagebox.showwarning(
                        "Setting Box Not Found",
                        f"⚠️ Described box '{sq}' was not found on screen.\n\n"
                        f"Reason: {err}\n"
                        f"• Tried Strategy: {strategy}\n"
                        f"• Search Box: {box if box else 'Full Screen'}\n\n"
                        f"Tips:\n"
                        f"- Make sure the browser/app window containing the element is visible on screen.\n"
                        f"- Try strategy 'auto', 'ocr', 'template', or 'dom'.\n"
                        f"- If using template, ensure 'templates/setting_icon.png' exists.",
                        parent=dlg
                    )
            except Exception as ex:
                messagebox.showerror("Search Error", f"Failed to locate setting box:\n{ex}", parent=dlg)

        def dispatch_box_live_test():
            act = type_var.get()
            if act in ("setting", "setting_action", "settings"):
                test_setting_box_live()
            elif act in ("read_code", "copy_code", "read_and_copy_code"):
                test_read_code_live()
            elif act in ("builder_status", "read_builder_status", "scan_builder_status"):
                test_builder_status_live()
            elif act in ("upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building"):
                test_upgrade_specific_live()
            else:
                test_record_box_live()

        bf_row2 = ttk.Frame(box_frame)
        bf_row2.pack(fill="x", pady=(4, 2))
        ttk.Button(bf_row2, text="📦 Select Box on Screen", command=pick_box_region).pack(side="left", padx=(0, 6))
        btn_test_box_action = ttk.Button(bf_row2, text="🔍 Test Read Box (Live Screen)", command=dispatch_box_live_test)
        btn_test_box_action.pack(side="left", padx=4)

        lbl_scrolls_title = ttk.Label(bf_row2, text="Max Scrolls:")
        lbl_scrolls_title.pack(side="left", padx=(8, 2))
        box_scrolls_var = tk.StringVar(value=str(getattr(action, "max_scrolls", getattr(action, "repeat", 40)) or 40))
        box_scrolls_entry = ttk.Entry(bf_row2, textvariable=box_scrolls_var, width=4)
        box_scrolls_entry.pack(side="left", padx=2)

        ttk.Label(bf_row2, text="Village:").pack(side="left", padx=(8, 2))
        village_mode_var = tk.StringVar(value=getattr(action, "village_mode", "auto"))
        village_mode_combo = ttk.Combobox(
            bf_row2, textvariable=village_mode_var,
            values=["auto", "home", "builder", "common"],
            state="readonly", width=8
        )
        village_mode_combo.pack(side="left", padx=2)

        bf_row3 = ttk.Frame(box_frame)
        bf_row3.pack(fill="x", pady=(3, 2))
        box_info_lbl = ttk.Label(bf_row3, text="", font=("Consolas", 9, "bold"), foreground="#00aa66")
        box_info_lbl.pack(side="left")

        def _update_box_info(*_):
            try:
                x1 = int(box_x1_var.get() or "0")
                y1 = int(box_y1_var.get() or "0")
                x2 = int(box_x2_var.get() or "0")
                y2 = int(box_y2_var.get() or "0")
                act = type_var.get()
                is_b_stat = act in ("builder_status", "read_builder_status", "scan_builder_status")
                is_upg_spec = act in ("upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building")
                is_code = act in ("read_code", "copy_code", "read_and_copy_code")
                is_setting = act in ("setting", "setting_action", "settings")
                if x2 > x1 and y2 > y1:
                    bw = x2 - x1
                    bh = y2 - y1
                    box_info_lbl.config(
                        text=f"📦 Box Size: {bw} × {bh} px | ({x1}, {y1}) ➔ ({x2}, {y2})",
                        foreground="#00aa66"
                    )
                else:
                    if is_setting:
                        box_info_lbl.config(
                            text="💡 Search Area unset (0,0,0,0) — will search full screen / active browser window",
                            foreground="#7b1fa2"
                        )
                    elif is_code:
                        box_info_lbl.config(
                            text="💡 Select screen box over message (e.g. 'code:123456') to extract numerical digits",
                            foreground="#1976d2"
                        )
                    elif is_b_stat:
                        box_info_lbl.config(
                            text="💡 Box unset (0,0,0,0) — will automatically open top Builder Banner to scan builders",
                            foreground="#888888"
                        )
                    elif is_upg_spec:
                        tb = target_building_var.get() or "Building"
                        box_info_lbl.config(
                            text=f"💡 Box unset (0,0,0,0) — will search & select '{tb}' in Builder Suggestions Menu",
                            foreground="#0088cc"
                        )
                    else:
                        box_info_lbl.config(
                            text="💡 Box unset (0,0,0,0) — will automatically target full Builder Suggestions Menu",
                            foreground="#888888"
                        )
            except Exception:
                box_info_lbl.config(text="")

        box_x1_var.trace_add("write", _update_box_info)
        box_y1_var.trace_add("write", _update_box_info)
        box_x2_var.trace_add("write", _update_box_info)
        box_y2_var.trace_add("write", _update_box_info)
        target_building_var.trace_add("write", _update_box_info)
        _update_box_info()

        def _update_drag_state():
            act = type_var.get()
            if act == "drag":
                drag_frame.grid()
                hotkey_input_frame.grid_remove()
                pinch_frame.grid_remove()
                record_frame.grid_remove()
                box_frame.grid_remove()
            elif act == "hotkey":
                drag_frame.grid_remove()
                hotkey_input_frame.grid()
                pinch_frame.grid_remove()
                record_frame.grid_remove()
                box_frame.grid_remove()
            elif act in ("pinch", "zoom", "two_finger_pinch", "clamp", "climp", "pinch_zoom"):
                drag_frame.grid_remove()
                hotkey_input_frame.grid_remove()
                record_frame.grid_remove()
                box_frame.grid_remove()
                pinch_frame.grid()
            elif act in ("record", "record_gesture", "replay_record", "macro_record"):
                drag_frame.grid_remove()
                hotkey_input_frame.grid_remove()
                pinch_frame.grid_remove()
                box_frame.grid_remove()
                record_frame.grid()
                _update_record_summary()
            elif act in ("record_info", "collect_info", "scan_info", "builder_status", "read_builder_status", "scan_builder_status", "upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building", "read_code", "copy_code", "read_and_copy_code", "setting", "setting_action", "settings"):
                drag_frame.grid_remove()
                hotkey_input_frame.grid_remove()
                pinch_frame.grid_remove()
                record_frame.grid_remove()
                box_frame.grid()
                if act in ("setting", "setting_action", "settings"):
                    box_frame.config(text="⚙️ Setting / Describe Box Setup (Find & Click Element)")
                    bf_target_frame.pack_forget()
                    bf_setting_frame.pack(fill="x", pady=(2, 4), before=bf_row1)
                    btn_test_box_action.config(text="🔍 Test Find & Click (Live Screen)")
                    lbl_scrolls_title.pack_forget()
                    box_scrolls_entry.pack_forget()
                elif act in ("read_code", "copy_code", "read_and_copy_code"):
                    box_frame.config(text="🔢 Read & Copy Code (Clipboard) Screen Box Setup")
                    bf_target_frame.pack_forget()
                    bf_setting_frame.pack_forget()
                    btn_test_box_action.config(text="🔍 Test Read & Copy Code (Live Screen)")
                    lbl_scrolls_title.pack_forget()
                    box_scrolls_entry.pack_forget()
                elif act in ("builder_status", "read_builder_status", "scan_builder_status"):
                    box_frame.config(text="📦 Builder Status Screen Box Setup")
                    bf_target_frame.pack_forget()
                    bf_setting_frame.pack_forget()
                    btn_test_box_action.config(text="🔍 Test Read Builder Status (Live Screen)")
                    lbl_scrolls_title.pack_forget()
                    box_scrolls_entry.pack_forget()
                elif act in ("upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building"):
                    box_frame.config(text="🏗️ Upgrade Specific Building Setup")
                    bf_setting_frame.pack_forget()
                    bf_target_frame.pack(fill="x", pady=(2, 4), before=bf_row1)
                    btn_test_box_action.config(text="🔍 Test Find Building (Live Screen)")
                    lbl_scrolls_title.pack(side="left", padx=(10, 2))
                    box_scrolls_entry.pack(side="left", padx=2)
                else:
                    box_frame.config(text="📦 Record Info Screen Box Setup")
                    bf_target_frame.pack_forget()
                    bf_setting_frame.pack_forget()
                    btn_test_box_action.config(text="🔍 Test Read Box (Live Screen)")
                    lbl_scrolls_title.pack(side="left", padx=(10, 2))
                    box_scrolls_entry.pack(side="left", padx=2)
                _update_box_info()
            else:
                drag_frame.grid_remove()
                hotkey_input_frame.grid_remove()
                pinch_frame.grid_remove()
                record_frame.grid_remove()
                box_frame.grid_remove()

        _update_drag_state()

        # Delay to next op
        ttk.Label(tab1, text="Delay to Next Op:").grid(row=4, column=0, sticky="w", pady=4)
        del_frame = ttk.Frame(tab1)
        del_frame.grid(row=4, column=1, sticky="w", pady=4)
        delay_var = tk.StringVar(value=str(action.delay_to_next))
        ttk.Entry(del_frame, textvariable=delay_var, width=6).pack(side="left", padx=(0, 4))
        ttk.Label(del_frame, text="seconds").pack(side="left")

        # Anti-Detection Randomization
        ttk.Separator(tab1, orient="horizontal").grid(row=5, column=0, columnspan=2, sticky="ew", pady=(10, 6))
        ttk.Label(
            tab1, text="── Anti-Detection Randomization ──", font=("Arial", 9, "bold"), foreground="#333"
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(0, 4))

        ttk.Label(tab1, text="Position Jitter:").grid(row=7, column=0, sticky="w", pady=3)
        pos_j_frame = ttk.Frame(tab1)
        pos_j_frame.grid(row=7, column=1, sticky="w", pady=3)
        rnd_pos_var = tk.StringVar(value=str(action.randomize_pos))
        ttk.Entry(pos_j_frame, textvariable=rnd_pos_var, width=5).pack(side="left", padx=(0, 4))
        ttk.Label(pos_j_frame, text="± px (Gaussian distribution)").pack(side="left")

        ttk.Label(tab1, text="Timing Jitter:").grid(row=8, column=0, sticky="w", pady=3)
        time_j_frame = ttk.Frame(tab1)
        time_j_frame.grid(row=8, column=1, sticky="w", pady=3)
        rnd_time_var = tk.StringVar(value=str(action.randomize_time))
        ttk.Entry(time_j_frame, textvariable=rnd_time_var, width=5).pack(side="left", padx=(0, 4))
        ttk.Label(time_j_frame, text="± sec (Log-normal distribution)").pack(side="left")

        # Basic Safety Checks
        ttk.Separator(tab1, orient="horizontal").grid(row=9, column=0, columnspan=2, sticky="ew", pady=(10, 6))
        ttk.Label(
            tab1, text="── Window & Safety Checks ──", font=("Arial", 9, "bold"), foreground="#333"
        ).grid(row=10, column=0, columnspan=2, sticky="w", pady=(0, 4))

        focus_var = tk.BooleanVar(value=action.check_focus)
        ttk.Checkbutton(tab1, text="Check BlueStacks focus before click", variable=focus_var).grid(
            row=11, column=0, columnspan=2, sticky="w", pady=2)

        bounds_var = tk.BooleanVar(value=action.check_bounds)
        ttk.Checkbutton(tab1, text="Check screen boundaries before click", variable=bounds_var).grid(
            row=12, column=0, columnspan=2, sticky="w", pady=2)

        verify_var = tk.BooleanVar(value=action.verify_click)
        ttk.Checkbutton(tab1, text="Verify click landed (detect pixel change after click)", variable=verify_var).grid(
            row=13, column=0, columnspan=2, sticky="w", pady=2)

        # ═══════════════════════════════════════════════════════════════════
        #  TAB 2: IF / ELIF / ELSE LOGIC & MULTI-PIXEL
        # ═══════════════════════════════════════════════════════════════════
        pixel_var = tk.BooleanVar(value=action.check_pixel)
        pixel_cb = ttk.Checkbutton(
            tab2, text="☑ Enable Conditional Logic (Check pixel condition before executing)",
            variable=pixel_var
        )
        pixel_cb.pack(anchor="w", pady=(0, 6))

        # ── Group 1: Pixel #1 (Primary Target) ──
        lf1 = ttk.LabelFrame(tab2, text="🎯 Pixel Condition #1 (Primary Target)", padding=6)
        lf1.pack(fill="x", expand=False, pady=(0, 6))

        ref1_frame = ttk.Frame(lf1)
        ref1_frame.pack(fill="x", pady=1)

        swatch1 = tk.Label(
            ref1_frame, width=3, height=1, bg=rgb_to_hex(action.reference_color),
            relief="groove", bd=2
        )
        swatch1.pack(side="left", padx=(0, 6))

        ref1_hint_str = f" {color_name_hint(*action.reference_color)}" if action.reference_color else ""
        ref1_label_text = f"Ref: {action.reference_color}{ref1_hint_str}" if action.reference_color else "No reference captured"
        ref1_label = ttk.Label(ref1_frame, text=ref1_label_text)
        ref1_label.pack(side="left", padx=(0, 10))

        def _apply_picked_color1(color):
            self._ref_color = color
            swatch1.config(bg=rgb_to_hex(color))
            hint = color_name_hint(*color)
            ref1_label.config(text=f"Ref: {color} {hint}")
            pixel_var.set(True)

        def capture_ref1():
            try:
                cx, cy = int(x_var.get()), int(y_var.get())
                dlg.grab_release()
                dlg.withdraw()
                pins_were_visible = False
                if hasattr(self, "pin_manager") and self.pin_manager.visible:
                    pins_were_visible = True
                    self.pin_manager.hide()

                def do_sample():
                    try:
                        color = sample_patch_dominant_color(cx, cy, radius=2)
                        _apply_picked_color1(color)
                    finally:
                        if pins_were_visible:
                            self.pin_manager.show()
                        dlg.deiconify()
                        dlg.grab_set()
                        dlg.focus_force()

                self.root.after(120, do_sample)
            except Exception as e:
                dlg.deiconify()
                dlg.grab_set()
                messagebox.showerror("Error", f"Could not capture color: {e}", parent=dlg)

        def pick_color1():
            dlg.grab_release()
            dlg.withdraw()
            pins_were_visible = False
            if hasattr(self, "pin_manager") and self.pin_manager.visible:
                pins_were_visible = True
                self.pin_manager.hide()

            def on_picked(px, py, color):
                if pins_were_visible:
                    self.pin_manager.show()
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()
                if color is not None:
                    _apply_picked_color1(color)
                    if px is not None and py is not None:
                        cx, cy = int(x_var.get()), int(y_var.get())
                        if abs(px - cx) > 5 or abs(py - cy) > 5:
                            if messagebox.askyesno(
                                "Update Position?",
                                f"Color picked at ({px}, {py}).\nCurrently click position is ({cx}, {cy}).\n\n"
                                f"Would you also like to update the click position to ({px}, {py})?",
                                parent=dlg
                            ):
                                x_var.set(str(px))
                                y_var.set(str(py))

            self.root.after(120, lambda: ColorEyeDropper(self.root, on_picked))

        def test_match1():
            try:
                cx, cy = int(x_var.get()), int(y_var.get())
                if self._ref_color is None:
                    messagebox.showinfo("Test", "No reference color captured for Pixel 1 yet.", parent=dlg)
                    return
                tol = int(tol1_var.get())
                rad = int(rad1_var.get())
                mode_choice = mode1_var.get()
                mode_code = "rgb_hue" if "Adaptive" in mode_choice else ("rgb" if "Exact" in mode_choice else "hue")

                dlg.grab_release()
                dlg.withdraw()
                pins_were_visible = False
                if hasattr(self, "pin_manager") and self.pin_manager.visible:
                    pins_were_visible = True
                    self.pin_manager.hide()

                def do_test():
                    try:
                        matched, best_diff, best_coord, match_info = check_pixel_in_radius(
                            cx, cy, self._ref_color, tolerance=tol, radius=rad, mode=mode_code
                        )
                        curr = get_pixel_color(cx, cy)
                        curr_hint = color_name_hint(*curr)
                        ref_hint = color_name_hint(*self._ref_color)
                    finally:
                        if pins_were_visible:
                            self.pin_manager.show()
                        dlg.deiconify()
                        dlg.grab_set()
                        dlg.focus_force()

                    if matched:
                        dx = best_coord[0] - cx
                        dy = best_coord[1] - cy
                        loc_str = "Exact center pixel" if (dx == 0 and dy == 0) else f"Found at offset ({dx:+d}, {dy:+d}) px"
                        messagebox.showinfo(
                            "✅ Match (Pixel 1)",
                            f"Pixel 1 Result: MATCHED ✅\n\n"
                            f"Location: {loc_str}\n"
                            f"Target pixel: {curr} {curr_hint}\n"
                            f"Reference:    {self._ref_color} {ref_hint}\n"
                            f"Best diff:    {best_diff} (tolerance: {tol})\n"
                            f"Match method: {match_info}",
                            parent=dlg
                        )
                    else:
                        messagebox.showwarning(
                            "❌ Mismatch (Pixel 1)",
                            f"Pixel 1 Result: MISMATCH ❌\n\n"
                            f"Center pixel: {curr} {curr_hint}\n"
                            f"Expected ref: {self._ref_color} {ref_hint}\n"
                            f"Best diff in +/-{rad}px: {best_diff} (tolerance: {tol})",
                            parent=dlg
                        )

                self.root.after(120, do_test)
            except Exception as e:
                dlg.deiconify()
                messagebox.showerror("Error", f"Could not test pixel 1: {e}", parent=dlg)

        # Tools & Settings for Pixel 1 in compact inline rows
        tools1_frame = ttk.Frame(lf1)
        tools1_frame.pack(fill="x", pady=2)
        ttk.Button(tools1_frame, text="📸 Capture At (X,Y)", command=capture_ref1).pack(side="left", padx=(0, 4))
        ttk.Button(tools1_frame, text="🎯 Pick Color", command=pick_color1).pack(side="left", padx=4)
        ttk.Button(tools1_frame, text="🔍 Test Match", command=test_match1).pack(side="left", padx=4)

        set1_frame = ttk.Frame(lf1)
        set1_frame.pack(fill="x", pady=2)
        ttk.Label(set1_frame, text="Tol ±:").pack(side="left")
        tol1_var = tk.StringVar(value=str(getattr(action, "pixel_tolerance", 30)))
        ttk.Entry(set1_frame, textvariable=tol1_var, width=4).pack(side="left", padx=(2, 6))

        ttk.Label(set1_frame, text="Radius ±px:").pack(side="left")
        rad1_var = tk.StringVar(value=str(getattr(action, "pixel_radius", 5)))
        ttk.Entry(set1_frame, textvariable=rad1_var, width=4).pack(side="left", padx=(2, 6))

        ttk.Label(set1_frame, text="Mode:").pack(side="left")
        cur_m1 = getattr(action, "pixel_mode", "rgb_hue")
        m1_label = "Adaptive (RGB + Hue)" if cur_m1 == "rgb_hue" else ("Exact RGB Only" if cur_m1 == "rgb" else "Hue Only")
        mode1_var = tk.StringVar(value=m1_label)
        ttk.Combobox(
            set1_frame, textvariable=mode1_var,
            values=["Adaptive (RGB + Hue)", "Exact RGB Only", "Hue Only"],
            state="readonly", width=19
        ).pack(side="left", padx=(2, 0))

        # ── Group 2: Pixel #2 (Secondary - Compound AND / OR) ──
        lf2 = ttk.LabelFrame(tab2, text="🎯 Pixel Condition #2 (Secondary - Compound Rule)", padding=6)
        lf2.pack(fill="x", expand=False, pady=(0, 6))

        p2_top = ttk.Frame(lf2)
        p2_top.pack(fill="x", pady=1)

        p2_enable_var = tk.BooleanVar(value=getattr(action, "check_pixel2", False))
        ttk.Checkbutton(p2_top, text="Check 2nd Pixel", variable=p2_enable_var).pack(side="left")

        ttk.Label(p2_top, text="   Rule:").pack(side="left")
        cur_logic = getattr(action, "pixel_logic", "AND").upper()
        if "WATCH" in cur_logic:
            logic_label = "WATCH (P1 FastFwd | P2 ReturnHome)"
        elif cur_logic == "OR":
            logic_label = "OR (Either matches)"
        else:
            logic_label = "AND (Both must match)"
        logic_var = tk.StringVar(value=logic_label)
        logic_combo = ttk.Combobox(
            p2_top, textvariable=logic_var,
            values=["AND (Both must match)", "OR (Either matches)", "WATCH (P1 FastFwd | P2 ReturnHome)"],
            state="readonly", width=25
        )
        logic_combo.pack(side="left", padx=(4, 0))

        # Position 2 & Swatch
        pos2_frame = ttk.Frame(lf2)
        pos2_frame.pack(fill="x", pady=2)
        ttk.Label(pos2_frame, text="Pos 2: X:").pack(side="left")
        x2_var = tk.StringVar(value=str(getattr(action, "pixel2_x", action.x)))
        ttk.Entry(pos2_frame, textvariable=x2_var, width=5).pack(side="left", padx=2)
        ttk.Label(pos2_frame, text="Y:").pack(side="left")
        y2_var = tk.StringVar(value=str(getattr(action, "pixel2_y", action.y)))
        ttk.Entry(pos2_frame, textvariable=y2_var, width=5).pack(side="left", padx=2)

        def pick_position2():
            dlg.grab_release()
            dlg.withdraw()

            def on_pick2(px, py):
                x2_var.set(str(px))
                y2_var.set(str(py))
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()

            self.root.after(200, lambda: PositionPicker(self.root, on_pick2))

        ttk.Button(pos2_frame, text="🎯 Pick Pos", command=pick_position2).pack(side="left", padx=(4, 8))

        swatch2 = tk.Label(
            pos2_frame, width=3, height=1, bg=rgb_to_hex(self._ref_color2),
            relief="groove", bd=2
        )
        swatch2.pack(side="left", padx=(0, 4))

        ref2_hint_str = f" {color_name_hint(*self._ref_color2)}" if self._ref_color2 else ""
        ref2_label_text = f"Ref: {self._ref_color2}{ref2_hint_str}" if self._ref_color2 else "No reference"
        ref2_label = ttk.Label(pos2_frame, text=ref2_label_text)
        ref2_label.pack(side="left", padx=2)

        def _apply_picked_color2(color):
            self._ref_color2 = color
            swatch2.config(bg=rgb_to_hex(color))
            hint = color_name_hint(*color)
            ref2_label.config(text=f"Ref: {color} {hint}")
            p2_enable_var.set(True)
            pixel_var.set(True)

        def capture_ref2():
            try:
                cx2, cy2 = int(x2_var.get()), int(y2_var.get())
                dlg.grab_release()
                dlg.withdraw()
                pins_were_visible = False
                if hasattr(self, "pin_manager") and self.pin_manager.visible:
                    pins_were_visible = True
                    self.pin_manager.hide()

                def do_sample2():
                    try:
                        color = sample_patch_dominant_color(cx2, cy2, radius=2)
                        _apply_picked_color2(color)
                    finally:
                        if pins_were_visible:
                            self.pin_manager.show()
                        dlg.deiconify()
                        dlg.grab_set()
                        dlg.focus_force()

                self.root.after(120, do_sample2)
            except Exception as e:
                dlg.deiconify()
                dlg.grab_set()
                messagebox.showerror("Error", f"Could not capture color 2: {e}", parent=dlg)

        def pick_color2():
            dlg.grab_release()
            dlg.withdraw()
            pins_were_visible = False
            if hasattr(self, "pin_manager") and self.pin_manager.visible:
                pins_were_visible = True
                self.pin_manager.hide()

            def on_picked2(px, py, color):
                if pins_were_visible:
                    self.pin_manager.show()
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()
                if color is not None:
                    _apply_picked_color2(color)
                    if px is not None and py is not None:
                        cx2, cy2 = int(x2_var.get()), int(y2_var.get())
                        if abs(px - cx2) > 5 or abs(py - cy2) > 5:
                            if messagebox.askyesno(
                                "Update Position 2?",
                                f"Color picked at ({px}, {py}).\nCurrently Pixel 2 position is ({cx2}, {cy2}).\n\n"
                                f"Would you also like to update Pixel 2 position to ({px}, {py})?",
                                parent=dlg
                            ):
                                x2_var.set(str(px))
                                y2_var.set(str(py))

            self.root.after(120, lambda: ColorEyeDropper(self.root, on_picked2))

        def test_match2():
            try:
                cx2, cy2 = int(x2_var.get()), int(y2_var.get())
                if self._ref_color2 is None:
                    messagebox.showinfo("Test", "No reference color captured for Pixel 2 yet.", parent=dlg)
                    return
                tol = int(tol2_var.get())
                rad = int(rad2_var.get())
                mode_choice = mode2_var.get()
                mode_code = "rgb_hue" if "Adaptive" in mode_choice else ("rgb" if "Exact" in mode_choice else "hue")

                dlg.grab_release()
                dlg.withdraw()
                pins_were_visible = False
                if hasattr(self, "pin_manager") and self.pin_manager.visible:
                    pins_were_visible = True
                    self.pin_manager.hide()

                def do_test2():
                    try:
                        matched, best_diff, best_coord, match_info = check_pixel_in_radius(
                            cx2, cy2, self._ref_color2, tolerance=tol, radius=rad, mode=mode_code
                        )
                        curr = get_pixel_color(cx2, cy2)
                        curr_hint = color_name_hint(*curr)
                        ref_hint = color_name_hint(*self._ref_color2)
                    finally:
                        if pins_were_visible:
                            self.pin_manager.show()
                        dlg.deiconify()
                        dlg.grab_set()
                        dlg.focus_force()

                    if matched:
                        dx = best_coord[0] - cx2
                        dy = best_coord[1] - cy2
                        loc_str = "Exact center pixel" if (dx == 0 and dy == 0) else f"Found at offset ({dx:+d}, {dy:+d}) px"
                        messagebox.showinfo(
                            "✅ Match (Pixel 2)",
                            f"Pixel 2 Result: MATCHED ✅\n\n"
                            f"Location: {loc_str}\n"
                            f"Target pixel: {curr} {curr_hint}\n"
                            f"Reference:    {self._ref_color2} {ref_hint}\n"
                            f"Best diff:    {best_diff} (tolerance: {tol})\n"
                            f"Match method: {match_info}",
                            parent=dlg
                        )
                    else:
                        messagebox.showwarning(
                            "❌ Mismatch (Pixel 2)",
                            f"Pixel 2 Result: MISMATCH ❌\n\n"
                            f"Center pixel: {curr} {curr_hint}\n"
                            f"Expected ref: {self._ref_color2} {ref_hint}\n"
                            f"Best diff in +/-{rad}px: {best_diff} (tolerance: {tol})",
                            parent=dlg
                        )

                self.root.after(120, do_test2)
            except Exception as e:
                dlg.deiconify()
                messagebox.showerror("Error", f"Could not test pixel 2: {e}", parent=dlg)

        # Tools & Settings for Pixel 2
        tools2_frame = ttk.Frame(lf2)
        tools2_frame.pack(fill="x", pady=2)
        ttk.Button(tools2_frame, text="📸 Capture P2", command=capture_ref2).pack(side="left", padx=(0, 4))
        ttk.Button(tools2_frame, text="🎯 Pick Color P2", command=pick_color2).pack(side="left", padx=4)
        ttk.Button(tools2_frame, text="🔍 Test Match P2", command=test_match2).pack(side="left", padx=4)

        set2_frame = ttk.Frame(lf2)
        set2_frame.pack(fill="x", pady=2)
        ttk.Label(set2_frame, text="Tol ±:").pack(side="left")
        tol2_var = tk.StringVar(value=str(getattr(action, "pixel2_tolerance", 30)))
        ttk.Entry(set2_frame, textvariable=tol2_var, width=4).pack(side="left", padx=(2, 6))

        ttk.Label(set2_frame, text="Radius ±px:").pack(side="left")
        rad2_var = tk.StringVar(value=str(getattr(action, "pixel2_radius", 5)))
        ttk.Entry(set2_frame, textvariable=rad2_var, width=4).pack(side="left", padx=(2, 6))

        ttk.Label(set2_frame, text="Mode:").pack(side="left")
        cur_m2 = getattr(action, "pixel2_mode", "rgb_hue")
        m2_label = "Adaptive (RGB + Hue)" if cur_m2 == "rgb_hue" else ("Exact RGB Only" if cur_m2 == "rgb" else "Hue Only")
        mode2_var = tk.StringVar(value=m2_label)
        ttk.Combobox(
            set2_frame, textvariable=mode2_var,
            values=["Adaptive (RGB + Hue)", "Exact RGB Only", "Hue Only"],
            state="readonly", width=19
        ).pack(side="left", padx=(2, 0))

        # ── Group: Dedicated Capacity Trigger Dashboard ──
        capacity_frame = ttk.LabelFrame(tab2, text="🧱 Capacity Trigger Dashboard (Loot Watch)", padding=8)

        cap_row1 = ttk.Frame(capacity_frame)
        cap_row1.pack(fill="x", pady=(0, 6))
        ttk.Label(cap_row1, text="Trigger Condition:", font=("Segoe UI", 9, "bold")).pack(side="left")
        cap_combo = ttk.Combobox(
            cap_row1, textvariable=cap_res_var,
            values=[v for _, v in cap_options],
            state="readonly", width=42
        )
        cap_combo.pack(side="left", padx=(8, 0))

        cap_row2 = ttk.Frame(capacity_frame)
        cap_row2.pack(fill="x", pady=4)
        ttk.Label(cap_row2, text="🪙 Gold Limit:", font=("Segoe UI", 9, "bold"), foreground="#b58900").pack(side="left")
        cap_gold_entry = ttk.Entry(cap_row2, textvariable=cap_gold_var, width=10)
        cap_gold_entry.pack(side="left", padx=(3, 8))

        ttk.Label(cap_row2, text="🧪 Elixir Limit:", font=("Segoe UI", 9, "bold"), foreground="#d33682").pack(side="left")
        cap_elixir_entry = ttk.Entry(cap_row2, textvariable=cap_elixir_var, width=10)
        cap_elixir_entry.pack(side="left", padx=(3, 8))

        if getattr(self, "village_mode", "home") == "home":
            ttk.Label(cap_row2, text="💧 Dark Limit:", font=("Segoe UI", 9, "bold"), foreground="#00bcd4").pack(side="left")
            cap_dark_entry = ttk.Entry(cap_row2, textvariable=cap_dark_var, width=9)
            cap_dark_entry.pack(side="left", padx=(3, 8))

        def _sync_global_limits():
            try:
                g = self.wall_dump_gold_var.get()
                e = self.wall_dump_elixir_var.get()
                cap_gold_var.set(str(g))
                cap_elixir_var.set(str(e))
                if getattr(self, "village_mode", "home") == "home":
                    cap_dark_var.set("50000")
                _update_live_loot_label()
            except Exception:
                pass

        ttk.Button(cap_row2, text="🔄 Global Limits", command=_sync_global_limits).pack(side="left")

        live_loot_box = tk.Frame(capacity_frame, bg="#1a1c23", bd=1, relief="solid", padx=8, pady=6)
        live_loot_box.pack(fill="x", pady=(6, 2))

        live_loot_lbl = tk.Label(
            live_loot_box, text="Scanning live loot...",
            font=("Consolas", 9, "bold"), bg="#1a1c23", fg="#00ff88",
            justify="left", anchor="w"
        )
        live_loot_lbl.pack(side="left", fill="x", expand=True)

        def _update_live_loot_label():
            try:
                res = self._read_resources_safe()
                if isinstance(res, dict) and res.get("success"):
                    cg = res.get("gold", 0) or 0
                    ce = res.get("elixir", 0) or 0
                    cd = res.get("dark_elixir", 0) or 0
                else:
                    cg = getattr(self.loot_tracker, "current_gold", 0) or 0
                    ce = getattr(self.loot_tracker, "current_elixir", 0) or 0
                    cd = getattr(self.loot_tracker, "current_dark", 0) or 0
                cg = cg or 0
                ce = ce or 0
                cd = cd or 0
                try: gl = int(str(cap_gold_var.get()).replace(",", "").strip())
                except: gl = 6000000
                try: el = int(str(cap_elixir_var.get()).replace(",", "").strip())
                except: el = 5000000
                try: dl = int(str(cap_dark_var.get()).replace(",", "").strip())
                except: dl = 50000

                mode = cap_res_var.get()
                if "Any" in mode or "any_three" in mode:
                    hit = (cg >= gl) or (ce >= el) or (cd >= dl)
                elif "All" in mode or "all_three" in mode:
                    hit = (cg >= gl) and (ce >= el) and (cd >= dl)
                elif "Dark" in mode:
                    hit = cd >= dl
                elif "Gold Only" in mode:
                    hit = cg >= gl
                elif "Elixir Only" in mode:
                    hit = ce >= el
                elif "AND" in mode:
                    hit = (cg >= gl) and (ce >= el)
                else:
                    hit = (cg >= gl) or (ce >= el)

                g_diff = gl - cg
                e_diff = el - ce
                d_diff = dl - cd
                g_txt = f"{cg:,} / {gl:,}" + (f" (Need +{g_diff:,})" if g_diff > 0 else " [READY]")
                e_txt = f"{ce:,} / {el:,}" + (f" (Need +{e_diff:,})" if e_diff > 0 else " [READY]")
                d_txt = f"{cd:,} / {dl:,}" + (f" (Need +{d_diff:,})" if d_diff > 0 else " [READY]")

                status_txt = "✅ TRIGGER READY (Limit Met)" if hit else "⏳ BELOW LIMIT (Low Loot)"
                status_color = "#00ff88" if hit else "#ffb86c"

                if getattr(self, "village_mode", "home") == "home":
                    live_loot_lbl.config(
                        text=f"Live Loot: 🪙 {g_txt}\n           🧪 {e_txt}\n           💧 {d_txt}\nStatus: {status_txt}",
                        fg=status_color
                    )
                else:
                    live_loot_lbl.config(
                        text=f"Live Loot: 🪙 {g_txt}\n           🧪 {e_txt}\nStatus: {status_txt}",
                        fg=status_color
                    )
            except Exception as ex:
                live_loot_lbl.config(text=f"Live Loot: (Unable to read screen: {ex})", fg="#ff5555")

        ttk.Button(live_loot_box, text="🔄 Read Screen", command=_update_live_loot_label).pack(side="right")

        # ── Group: Dedicated Wall Finder Info Frame ──
        wall_finder_frame = ttk.LabelFrame(tab2, text="🧱 Builder Menu Wall Finder Settings", padding=8)
        wall_info_lbl = ttk.Label(
            wall_finder_frame,
            text="",
            font=("Segoe UI", 9),
            justify="left",
            wraplength=520
        )
        wall_info_lbl.pack(fill="x", pady=4)

        # ── Group: Dedicated Upgrade Priority Target Frame ──
        priority_action_frame = ttk.LabelFrame(tab2, text="🎯 Upgrade Priority Target Settings", padding=8)
        priority_info_lbl = ttk.Label(
            priority_action_frame,
            text="",
            font=("Segoe UI", 9),
            justify="left",
            wraplength=520
        )
        priority_info_lbl.pack(fill="x", pady=4)

        pri_row1 = ttk.Frame(priority_action_frame)
        pri_row1.pack(fill="x", pady=2)
        ttk.Label(pri_row1, text="Account Slot:", width=18).pack(side="left")

        pri_slot_opts = ["Auto (Active Account)"]
        for s in (1, 2, 3, 4, 5):
            pri_slot_opts.append(f"Slot {s}")

        raw_act_slot = getattr(action, "account_slot", "auto")
        init_slot_str = "Auto (Active Account)"
        if str(raw_act_slot).strip().isdigit() and 1 <= int(raw_act_slot) <= 5:
            init_slot_str = f"Slot {int(raw_act_slot)}"

        priority_slot_var = tk.StringVar(value=init_slot_str)
        priority_slot_cb = ttk.Combobox(
            pri_row1,
            textvariable=priority_slot_var,
            values=pri_slot_opts,
            state="readonly",
            width=22
        )
        priority_slot_cb.pack(side="left", padx=4)

        pri_row2 = ttk.Frame(priority_action_frame)
        pri_row2.pack(fill="x", pady=2)
        priority_auto_open_var = tk.BooleanVar(value=getattr(action, "auto_open", True))
        ttk.Checkbutton(
            pri_row2,
            text="Automatically open Overview / Builder Menu if closed",
            variable=priority_auto_open_var
        ).pack(side="left")

        # ── Group: Dedicated Hotkey Condition & Verification Frame ──
        hotkey_condition_frame = ttk.LabelFrame(tab2, text="⌨️ Hotkey Verification & Window Safety Tools", padding=8)

        # Row 1: Focus check & manual focus button
        hk_cond_row1 = ttk.Frame(hotkey_condition_frame)
        hk_cond_row1.pack(fill="x", pady=2)

        ttk.Checkbutton(
            hk_cond_row1, text="Require BlueStacks Window Focus",
            variable=focus_var
        ).pack(side="left")

        hk_focus_status_lbl = tk.Label(
            hk_cond_row1, text="Checking...",
            font=("Segoe UI", 9, "bold"), fg="#888888"
        )
        hk_focus_status_lbl.pack(side="left", padx=8)

        def _update_hk_focus_status():
            try:
                is_foc = check_bluestacks_focus()
                if is_foc:
                    hk_focus_status_lbl.config(text="🟢 BlueStacks Focused", fg="#2ea043")
                else:
                    hk_focus_status_lbl.config(text="🟠 Not Focused", fg="#d29922")
            except Exception:
                hk_focus_status_lbl.config(text="⚪ Unknown", fg="#888888")

        def _manual_focus_bluestacks():
            ok = focus_bluestacks_window()
            time.sleep(0.05)
            _update_hk_focus_status()
            if ok:
                if getattr(self, "beep_enabled", True):
                    beep_async(beep_info)
            else:
                messagebox.showwarning("Window Focus", "Could not locate BlueStacks window to focus.", parent=dlg)

        ttk.Button(hk_cond_row1, text="🪟 Focus BlueStacks Now", command=_manual_focus_bluestacks).pack(side="right")
        _update_hk_focus_status()

        # Row 2: Verification Rule selection
        hk_cond_row2 = ttk.Frame(hotkey_condition_frame)
        hk_cond_row2.pack(fill="x", pady=(6, 2))
        ttk.Label(hk_cond_row2, text="Verification Rule:", font=("Segoe UI", 9, "bold")).pack(side="left")

        hk_verify_map = {val: lbl for val, lbl in HOTKEY_VERIFY_OPTIONS}
        hk_verify_rev_map = {lbl: val for val, lbl in HOTKEY_VERIFY_OPTIONS}
        cur_hk_ver = getattr(action, "hotkey_verification", HOTKEY_VERIFY_NONE)
        hk_verify_var = tk.StringVar(value=hk_verify_map.get(cur_hk_ver, HOTKEY_VERIFY_OPTIONS[0][1]))

        hk_verify_combo = ttk.Combobox(
            hk_cond_row2, textvariable=hk_verify_var,
            values=[lbl for _, lbl in HOTKEY_VERIFY_OPTIONS],
            state="readonly", width=38
        )
        hk_verify_combo.pack(side="left", padx=(6, 0))

        # Dynamic instruction badge for selected verification rule
        hk_verify_desc_lbl = ttk.Label(
            hotkey_condition_frame,
            text="", font=("Segoe UI", 8, "italic"), foreground="#555555",
            justify="left", wraplength=520
        )
        hk_verify_desc_lbl.pack(fill="x", pady=(2, 4))

        # Row 3: Target Pixel subframe (visible when Pixel Match or Pixel Disappears chosen)
        hk_pixel_frame = ttk.LabelFrame(hotkey_condition_frame, text="🎯 Target Pixel for Hotkey Verification", padding=6)

        hk_p_sub1 = ttk.Frame(hk_pixel_frame)
        hk_p_sub1.pack(fill="x", pady=2)
        ttk.Label(hk_p_sub1, text="Target X:").pack(side="left")
        ttk.Entry(hk_p_sub1, textvariable=x_var, width=5).pack(side="left", padx=2)
        ttk.Label(hk_p_sub1, text="Y:").pack(side="left")
        ttk.Entry(hk_p_sub1, textvariable=y_var, width=5).pack(side="left", padx=2)
        ttk.Button(hk_p_sub1, text="🎯 Pick Color", command=pick_color1).pack(side="left", padx=4)
        ttk.Button(hk_p_sub1, text="📸 Capture Color", command=capture_ref1).pack(side="left", padx=2)

        hk_p_sub2 = ttk.Frame(hk_pixel_frame)
        hk_p_sub2.pack(fill="x", pady=2)
        ttk.Label(hk_p_sub2, text="Tolerance ±:").pack(side="left")
        ttk.Entry(hk_p_sub2, textvariable=tol1_var, width=4).pack(side="left", padx=2)
        ttk.Label(hk_p_sub2, text="Radius ±px:").pack(side="left")
        ttk.Entry(hk_p_sub2, textvariable=rad1_var, width=4).pack(side="left", padx=2)

        def _on_hk_verify_change(*_):
            choice = hk_verify_var.get()
            v_code = hk_verify_rev_map.get(choice, HOTKEY_VERIFY_NONE)
            if v_code == HOTKEY_VERIFY_NONE:
                hk_verify_desc_lbl.config(
                    text="⚡ No verification — Keystroke will be dispatched and sequence will immediately proceed to Next Op."
                )
                hk_pixel_frame.pack_forget()
            elif v_code == HOTKEY_VERIFY_FOCUS:
                hk_verify_desc_lbl.config(
                    text="🪟 Evaluates True if BlueStacks is in foreground when hotkey is pressed. If background/unfocused, triggers Else/Failure."
                )
                hk_pixel_frame.pack_forget()
            elif v_code == HOTKEY_VERIFY_SCREEN_CHANGE:
                hk_verify_desc_lbl.config(
                    text="🔄 Evaluates True if screen motion or visual UI change is detected after keypress. If screen remains static, triggers Else/Failure."
                )
                hk_pixel_frame.pack_forget()
            elif v_code == HOTKEY_VERIFY_PIXEL_MATCH:
                hk_verify_desc_lbl.config(
                    text="🎯 Evaluates True if target pixel matches expected color after keypress (e.g., verifying a menu, tab, or window opened)."
                )
                hk_pixel_frame.pack(fill="x", pady=4)
            elif v_code == HOTKEY_VERIFY_PIXEL_DISAPPEAR:
                hk_verify_desc_lbl.config(
                    text="🚫 Evaluates True if target pixel disappears/changes after keypress (e.g., confirming a modal, dialog, or banner closed)."
                )
                hk_pixel_frame.pack(fill="x", pady=4)

        hk_verify_combo.bind("<<ComboboxSelected>>", _on_hk_verify_change)
        _on_hk_verify_change()

        # ── Group: Dedicated Home Village Raid Decision & Base Scanner Frame ──
        raid_frame = ttk.LabelFrame(tab2, text="🎯 Home Village Raid & Base Scanner", padding=8)

        raid_info_lbl = ttk.Label(
            raid_frame, text="", font=("Segoe UI", 8, "italic"),
            foreground="#444444", wraplength=480, justify="left"
        )
        raid_info_lbl.pack(fill="x", pady=(0, 4))

        raid_row1 = ttk.Frame(raid_frame)
        raid_row1.pack(fill="x", pady=2)
        ttk.Label(raid_row1, text="🪙 Min Gold:", font=("Segoe UI", 9, "bold"), foreground="#b58900").pack(side="left")
        raid_min_gold_var = tk.StringVar(value=f"{getattr(action, 'raid_min_gold', 350000):,}")
        ttk.Entry(raid_row1, textvariable=raid_min_gold_var, width=10).pack(side="left", padx=(4, 12))

        ttk.Label(raid_row1, text="🧪 Min Elixir:", font=("Segoe UI", 9, "bold"), foreground="#d33682").pack(side="left")
        raid_min_elixir_var = tk.StringVar(value=f"{getattr(action, 'raid_min_elixir', 350000):,}")
        ttk.Entry(raid_row1, textvariable=raid_min_elixir_var, width=10).pack(side="left", padx=(4, 12))

        ttk.Label(raid_row1, text="💧 Min Dark Elixir:", font=("Segoe UI", 9, "bold"), foreground="#268bd2").pack(side="left")
        raid_min_de_var = tk.StringVar(value=f"{getattr(action, 'raid_min_dark_elixir', 3500):,}")
        ttk.Entry(raid_row1, textvariable=raid_min_de_var, width=8).pack(side="left", padx=(4, 6))

        raid_row2 = ttk.Frame(raid_frame)
        raid_row2.pack(fill="x", pady=(6, 2))
        raid_score_title_lbl = ttk.Label(raid_row2, text="⚖️ Min Pass Score (0-100):", font=("Segoe UI", 9, "bold"))
        raid_score_title_lbl.pack(side="left")
        raid_min_score_var = tk.StringVar(value=str(getattr(action, "raid_min_score", 60.0)))
        ttk.Entry(raid_row2, textvariable=raid_min_score_var, width=6).pack(side="left", padx=(4, 12))

        raid_score_desc_lbl = ttk.Label(raid_row2, text="(50% Loot + 25% Outer Collectors + 25% Edrag Clustering)", font=("Segoe UI", 8, "italic"), foreground="#666666")
        raid_score_desc_lbl.pack(side="left")

        # Raid test result box
        raid_result_box = tk.Frame(raid_frame, bg="#1a1c23", bd=1, relief="solid", padx=8, pady=6)
        raid_result_box.pack(fill="x", pady=(6, 2))
        raid_result_lbl = tk.Label(
            raid_result_box, text="Click 'Test Base & Loot' to evaluate current BlueStacks screen...",
            font=("Consolas", 8, "bold"), bg="#1a1c23", fg="#00ff88", justify="left", anchor="w"
        )
        raid_result_lbl.pack(side="left", fill="x", expand=True)

        def test_raid_condition():
            try:
                cur_act = type_var.get()
                g_str = raid_min_gold_var.get().replace(",", "").strip()
                e_str = raid_min_elixir_var.get().replace(",", "").strip()
                de_str = raid_min_de_var.get().replace(",", "").strip()
                score_str = raid_min_score_var.get().strip()

                tg = int(g_str) if g_str else 350000
                te = int(e_str) if e_str else 350000
                tde = int(de_str) if de_str else 3500
                ms = float(score_str) if score_str else 60.0

                w_rect = get_bluestacks_rect()
                if not w_rect:
                    messagebox.showwarning("Window Not Found", "Could not locate BlueStacks window.", parent=dlg)
                    return

                # Withdraw dialog so it does not occlude the BlueStacks window during screenshot
                dlg.grab_release()
                dlg.withdraw()

                def do_raid_test():
                    try:
                        from resource_tracker import capture_screen_rect
                        full_img = capture_screen_rect(w_rect[0], w_rect[1], w_rect[2], w_rect[3])
                        if full_img is None:
                            raid_result_lbl.config(text="❌ Failed to capture BlueStacks window.", fg="#ff6666")
                            return

                        if cur_act == "raid_loot_read":
                            scanner = RaidLootScanner()
                            res = scanner.scan_image(full_img)
                            if not res.get("success"):
                                raid_result_lbl.config(text=f"❌ Raid Loot Scan Failed: {res.get('error', 'Unknown')}", fg="#ff6666")
                                return
                            g = res.get("gold") or 0
                            e = res.get("elixir") or 0
                            de = res.get("dark_elixir") or 0
                            passed = (g >= tg) and (e >= te) and (de >= tde if tde > 0 else True)
                            pass_str = "PASS -> TARGET MET" if passed else "FAIL -> BELOW TARGET"
                            msg = (
                                f"💰 Available Raid Loot [{pass_str}]:\n"
                                f"• 🪙 Gold: {g:,} (Target: {tg:,})\n"
                                f"• 🧪 Elixir: {e:,} (Target: {te:,})\n"
                                f"• 💧 Dark Elixir: {de:,} (Target: {tde:,})"
                            )
                            raid_result_lbl.config(text=msg, fg="#00ff88" if passed else "#ff6666")

                        elif cur_act == "base_scan":
                            b_scanner = BaseLayoutScanner()
                            res = b_scanner.scan_base(full_img)
                            if not res.get("success"):
                                raid_result_lbl.config(text=f"❌ Base Layout Scan Failed: {res.get('error', 'Unknown')}", fg="#ff6666")
                                return
                            layout_score = res.get("layout_score", 0.0)
                            passed = layout_score >= ms
                            pass_str = "PASS -> ACCEPTED" if passed else "FAIL -> REJECTED"
                            msg = (
                                f"🏰 Base Layout Analysis [{pass_str}] (Score: {layout_score:.1f}/100, Target >= {ms:.0f}):\n"
                                f"• Outer Collectors: {res.get('outer_collector_count', 0)}/{res.get('total_collector_count', 0)} ({res.get('outer_ratio', 0)*100:.0f}% outside)\n"
                                f"• Border Loot Density: {res.get('border_density', 0)}% (Dual 75/25 System)\n"
                                f"• Edrag Chain Clustering: {res.get('chain_value', 0)*100:.0f}% density"
                            )
                            raid_result_lbl.config(text=msg, fg="#00ff88" if passed else "#ff6666")

                        else:
                            engine = BaseDecisionEngine(target_gold=tg, target_elixir=te, target_dark_elixir=tde, min_pass_score=ms)
                            res = engine.evaluate_screenshot(full_img, fast_fail=False)

                            pass_str = "PASS -> ATTACK" if res["passed"] else "FAIL -> NEXT"
                            msg = (
                                f"Score: {res['total_score']:.1f}/100 [{pass_str}] (Target >= {ms:.0f})\n"
                                f"• Loot: {res['score_loot']:.1f}/50 (🪙 {res['gold']:,}, 🧪 {res['elixir']:,}, 💧 {res['dark_elixir']:,})\n"
                                f"• Outer: {res['score_outer']:.1f}/25 ({res['outer_count']}/{res['total_collectors']} outside, {res['outer_ratio']*100:.0f}%)\n"
                                f"• Edrag: {res['score_edrag']:.1f}/25 (Chain {res['chain_value']*100:.0f}%)"
                            )
                            raid_result_lbl.config(
                                text=msg,
                                fg="#00ff88" if res["passed"] else "#ff6666"
                            )
                    finally:
                        dlg.deiconify()
                        dlg.grab_set()
                        dlg.focus_force()

                self.root.after(140, do_raid_test)
            except Exception as ex:
                dlg.deiconify()
                dlg.grab_set()
                raid_result_lbl.config(text=f"Error testing base: {ex}", fg="#ff6666")

        # ── Group: Home Village Own Storage Reader Frame (Top-Right HUD) ──
        home_storage_frame = ttk.LabelFrame(tab2, text="📦 Home Village Own Storage Reader (Top-Right HUD)", padding=8)

        hs_row1 = ttk.Frame(home_storage_frame)
        hs_row1.pack(fill="x", pady=2)
        ttk.Label(hs_row1, text="🪙 Limit Gold:", font=("Segoe UI", 9, "bold"), foreground="#b58900").pack(side="left")
        hs_max_gold_var = tk.StringVar(value=f"{getattr(action, 'storage_limit_gold', 0):,}")
        ttk.Entry(hs_row1, textvariable=hs_max_gold_var, width=10).pack(side="left", padx=(4, 12))

        ttk.Label(hs_row1, text="🧪 Limit Elixir:", font=("Segoe UI", 9, "bold"), foreground="#d33682").pack(side="left")
        hs_max_elixir_var = tk.StringVar(value=f"{getattr(action, 'storage_limit_elixir', 0):,}")
        ttk.Entry(hs_row1, textvariable=hs_max_elixir_var, width=10).pack(side="left", padx=(4, 12))

        ttk.Label(hs_row1, text="💧 Limit DE:", font=("Segoe UI", 9, "bold"), foreground="#268bd2").pack(side="left")
        hs_max_de_var = tk.StringVar(value=f"{getattr(action, 'storage_limit_dark_elixir', 0):,}")
        ttk.Entry(hs_row1, textvariable=hs_max_de_var, width=8).pack(side="left", padx=(4, 6))

        hs_row2 = ttk.Frame(home_storage_frame)
        hs_row2.pack(fill="x", pady=(4, 2))
        ttk.Label(hs_row2, text="Trigger Rule:", font=("Segoe UI", 9, "bold")).pack(side="left")
        hs_rule_var = tk.StringVar(value=getattr(action, "storage_rule", "Read Only (Pass if detected)"))
        hs_rule_combo = ttk.Combobox(
            hs_row2, textvariable=hs_rule_var,
            values=[
                "Read Only (Pass if detected)",
                "Trigger IF Any Storage >= Limit",
                "Trigger IF Gold >= Limit",
                "Trigger IF Elixir >= Limit",
                "Trigger IF All >= Limit"
            ],
            state="readonly", width=35
        )
        hs_rule_combo.pack(side="left", padx=(4, 8))

        # Storage test result box
        hs_result_box = tk.Frame(home_storage_frame, bg="#1a1c23", bd=1, relief="solid", padx=8, pady=6)
        hs_result_box.pack(fill="x", pady=(6, 2))
        hs_result_lbl = tk.Label(
            hs_result_box, text="Click 'Test Storage OCR' to scan top-right storage HUD from BlueStacks...",
            font=("Consolas", 8, "bold"), bg="#1a1c23", fg="#00ff88", justify="left", anchor="w"
        )
        hs_result_lbl.pack(side="left", fill="x", expand=True)

        def test_storage_condition():
            try:
                w_rect = get_bluestacks_rect()
                if not w_rect:
                    messagebox.showwarning("Window Not Found", "Could not locate BlueStacks window.", parent=dlg)
                    return

                # Withdraw dialog so it does not occlude BlueStacks
                dlg.grab_release()
                dlg.withdraw()

                def do_storage_test():
                    try:
                        from resource_tracker import capture_screen_rect
                        full_img = capture_screen_rect(w_rect[0], w_rect[1], w_rect[2], w_rect[3])
                        if full_img is None:
                            hs_result_lbl.config(text="❌ Failed to capture BlueStacks window.", fg="#ff6666")
                            return

                        reader = HomeVillageStorageReader()
                        res = reader.scan_image(full_img)
                        if not res.get("success"):
                            hs_result_lbl.config(text=f"❌ Storage Scan Failed: {res.get('error', 'Unknown')}", fg="#ff6666")
                            return

                        g = res.get("gold")
                        e = res.get("elixir")
                        de = res.get("dark_elixir")
                        g_str = f"{g:,}" if g is not None else "N/A"
                        e_str = f"{e:,}" if e is not None else "N/A"
                        de_str = f"{de:,}" if de is not None else "N/A"

                        msg = f"📊 Top-Right HUD Storage Detected:\n• 🪙 Gold: {g_str}\n• 🧪 Elixir: {e_str}\n• 💧 Dark Elixir: {de_str}"
                        hs_result_lbl.config(text=msg, fg="#00ff88")
                    finally:
                        dlg.deiconify()
                        dlg.grab_set()
                        dlg.focus_force()

                self.root.after(140, do_storage_test)
            except Exception as ex:
                dlg.deiconify()
                dlg.grab_set()
                hs_result_lbl.config(text=f"Error reading storage: {ex}", fg="#ff6666")

        # ── Group 3: Workflow Routing (IF / ELIF / ELSE) ──
        lf3 = ttk.LabelFrame(tab2, text="⚡ Workflow Routing (IF / ELIF / ELSE)", padding=6)
        lf3.pack(fill="x", expand=False, pady=(0, 4))

        # On Match (TRUE)
        row_true = ttk.Frame(lf3)
        row_true.pack(fill="x", pady=2)
        lbl_true = ttk.Label(row_true, text="IF Matched (TRUE):", width=22)
        lbl_true.pack(side="left")

        succ_map = {val: lbl for val, lbl in SUCCESS_OPTIONS}
        succ_rev_map = {lbl: val for val, lbl in SUCCESS_OPTIONS}
        cur_succ_label = succ_map.get(getattr(action, "on_success", SUCCESS_NEXT), "Continue to Next Op")
        succ_var = tk.StringVar(value=cur_succ_label)
        succ_combo = ttk.Combobox(
            row_true, textvariable=succ_var,
            values=[lbl for _, lbl in SUCCESS_OPTIONS],
            state="readonly", width=22
        )
        succ_combo.pack(side="left", padx=(0, 6))

        cur_jt = getattr(action, "jump_target", 1)
        jt_is_broken = (cur_jt is None or cur_jt <= 0)
        jump_lbl = ttk.Label(row_true, text="➔ Step #:")
        jump_lbl.pack(side="left")
        jump_var = tk.StringVar(value="1" if jt_is_broken else str(cur_jt))
        jump_entry = ttk.Entry(row_true, textvariable=jump_var, width=4)
        jump_entry.pack(side="left", padx=(2, 0))
        if jt_is_broken and getattr(action, "on_success", "") == "jump":
            ttk.Label(row_true, text="⚠️ Target Deleted (Select Step)", font=("Segoe UI", 8, "bold"), foreground="#c62828").pack(side="left", padx=(4, 0))

        # On Mismatch (FALSE)
        row_false = ttk.Frame(lf3)
        row_false.pack(fill="x", pady=2)
        lbl_false = ttk.Label(row_false, text="IF Mismatch (FALSE):", width=22)
        lbl_false.pack(side="left")

        fail_map = {val: lbl for val, lbl in FAIL_OPTIONS}
        fail_rev_map = {lbl: val for val, lbl in FAIL_OPTIONS}
        cur_fail_label = fail_map.get(getattr(action, "on_failure", FAIL_WAIT_RETRY), "Wait & Retry")
        fail_var = tk.StringVar(value=cur_fail_label)
        fail_combo = ttk.Combobox(
            row_false, textvariable=fail_var,
            values=[lbl for _, lbl in FAIL_OPTIONS],
            state="readonly", width=22
        )
        fail_combo.pack(side="left", padx=(0, 6))

        cur_fjt = getattr(action, "fail_jump_target", 1)
        fjt_is_broken = (cur_fjt is None or cur_fjt <= 0)
        fail_jump_lbl = ttk.Label(row_false, text="➔ Step #:")
        fail_jump_lbl.pack(side="left")
        fail_jump_var = tk.StringVar(value="1" if fjt_is_broken else str(cur_fjt))
        fail_jump_entry = ttk.Entry(row_false, textvariable=fail_jump_var, width=4)
        fail_jump_entry.pack(side="left", padx=(2, 6))
        if fjt_is_broken and getattr(action, "on_failure", "") == "jump":
            ttk.Label(row_false, text="⚠️ Target Deleted (Select Step)", font=("Segoe UI", 8, "bold"), foreground="#c62828").pack(side="left", padx=(2, 4))

        timeout_lbl = ttk.Label(row_false, text="Max Wait:")
        timeout_lbl.pack(side="left")
        cur_wt = getattr(action, "wait_timeout", 0.0)
        timeout_var = tk.StringVar(value=str(int(cur_wt)) if cur_wt > 0 else "0")
        timeout_entry = ttk.Entry(row_false, textvariable=timeout_var, width=4)
        timeout_entry.pack(side="left", padx=2)
        timeout_sec_lbl = ttk.Label(row_false, text="s")
        timeout_sec_lbl.pack(side="left")

        # ↳ If Timeout (Time Over): row directly beneath
        row_timeout = ttk.Frame(lf3)
        row_timeout.pack(fill="x", pady=2)
        lbl_timeout = ttk.Label(row_timeout, text="↳ If Timeout (Time Over):", width=22)
        lbl_timeout.pack(side="left")

        timeout_map = {val: lbl for val, lbl in TIMEOUT_OPTIONS}
        timeout_rev_map = {lbl: val for val, lbl in TIMEOUT_OPTIONS}
        cur_to_label = timeout_map.get(getattr(action, "timeout_action", TIMEOUT_JUMP), "Jump to Step # (ELSE)")
        timeout_act_var = tk.StringVar(value=cur_to_label)
        timeout_act_combo = ttk.Combobox(
            row_timeout, textvariable=timeout_act_var,
            values=[lbl for _, lbl in TIMEOUT_OPTIONS],
            state="readonly", width=22
        )
        timeout_act_combo.pack(side="left", padx=(0, 6))

        to_jump_lbl = ttk.Label(row_timeout, text="➔ Step #:")
        to_jump_lbl.pack(side="left")
        to_jump_var = tk.StringVar(value="1" if fjt_is_broken else str(cur_fjt))
        to_jump_entry = ttk.Entry(row_timeout, textvariable=to_jump_var, width=4)
        to_jump_entry.pack(side="left", padx=(2, 0))
        if fjt_is_broken and getattr(action, "timeout_action", "") == "jump":
            ttk.Label(row_timeout, text="⚠️ Target Deleted (Select Step)", font=("Segoe UI", 8, "bold"), foreground="#c62828").pack(side="left", padx=(4, 0))

        def _update_succ_state(*_):
            if "Jump" in succ_var.get():
                jump_entry.config(state="normal")
                jump_lbl.config(foreground="black")
            else:
                jump_entry.config(state="disabled")
                jump_lbl.config(foreground="#999999")

        def _update_fail_state(*_):
            fail_choice = fail_var.get()
            is_jump = "Jump" in fail_choice
            is_wait = "Wait" in fail_choice
            is_watch = "WATCH" in logic_var.get()

            # Row FALSE: Jump step (when IF Mismatch is Jump directly)
            if is_jump:
                fail_jump_entry.config(state="normal")
                fail_jump_lbl.config(foreground="black")
            else:
                fail_jump_entry.config(state="disabled")
                fail_jump_lbl.config(foreground="#999999")

            # Row FALSE: Max wait timeout
            if is_wait or is_watch:
                timeout_entry.config(state="normal")
                timeout_lbl.config(foreground="black")
                timeout_sec_lbl.config(foreground="black")
                if is_watch and (not timeout_var.get() or timeout_var.get() == "0"):
                    timeout_var.set("55")
            else:
                timeout_entry.config(state="disabled")
                timeout_lbl.config(foreground="#999999")
                timeout_sec_lbl.config(foreground="#999999")

            # Row TIMEOUT: active when is_wait is True
            if is_wait:
                lbl_timeout.config(foreground="black")
                timeout_act_combo.config(state="readonly")
                to_act_choice = timeout_act_var.get()
                if "Jump" in to_act_choice:
                    to_jump_entry.config(state="normal")
                    to_jump_lbl.config(foreground="black")
                else:
                    to_jump_entry.config(state="disabled")
                    to_jump_lbl.config(foreground="#999999")
            else:
                lbl_timeout.config(foreground="#999999")
                timeout_act_combo.config(state="disabled")
                to_jump_entry.config(state="disabled")
                to_jump_lbl.config(foreground="#999999")

        succ_combo.bind("<<ComboboxSelected>>", _update_succ_state)
        fail_combo.bind("<<ComboboxSelected>>", _update_fail_state)
        logic_combo.bind("<<ComboboxSelected>>", _update_fail_state)
        timeout_act_combo.bind("<<ComboboxSelected>>", _update_fail_state)
        _update_succ_state()
        _update_fail_state()

        # Capacity Trigger Condition Test
        def test_capacity_condition():
            try:
                cg = getattr(self.loot_tracker, "current_gold", None)
                ce = getattr(self.loot_tracker, "current_elixir", None)
                cd = getattr(self.loot_tracker, "current_dark", None)
                if cg is None or ce is None or (getattr(self, "village_mode", "home") == "home" and cd is None):
                    res = self._read_resources_safe()
                    if res.get("success"):
                        if cg is None: cg = res.get("gold", 0)
                        if ce is None: ce = res.get("elixir", 0)
                        if cd is None: cd = res.get("dark_elixir", 0)
                cg = cg or 0
                ce = ce or 0
                cd = cd or 0

                try: gl = int(str(cap_gold_var.get()).replace(",", "").strip())
                except: gl = 6000000
                try: el = int(str(cap_elixir_var.get()).replace(",", "").strip())
                except: el = 5000000
                try: dl = int(str(cap_dark_var.get()).replace(",", "").strip())
                except: dl = 50000

                mode = cap_res_var.get()
                if "Any" in mode or "any_three" in mode:
                    hit = (cg >= gl) or (ce >= el) or (cd >= dl)
                    rule_str = f"🪙 Gold >= {gl:,} OR 🧪 Elixir >= {el:,} OR 💧 Dark >= {dl:,}"
                elif "All" in mode or "all_three" in mode:
                    hit = (cg >= gl) and (ce >= el) and (cd >= dl)
                    rule_str = f"🪙 Gold >= {gl:,} AND 🧪 Elixir >= {el:,} AND 💧 Dark >= {dl:,}"
                elif "Dark" in mode:
                    hit = cd >= dl
                    rule_str = f"💧 Dark Elixir >= {dl:,}"
                elif "Gold Only" in mode:
                    hit = cg >= gl
                    rule_str = f"🪙 Gold >= {gl:,}"
                elif "Elixir Only" in mode:
                    hit = ce >= el
                    rule_str = f"🧪 Elixir >= {el:,}"
                elif "AND" in mode:
                    hit = (cg >= gl) and (ce >= el)
                    rule_str = f"🪙 Gold >= {gl:,} AND 🧪 Elixir >= {el:,}"
                else:
                    hit = (cg >= gl) or (ce >= el)
                    rule_str = f"🪙 Gold >= {gl:,} OR 🧪 Elixir >= {el:,}"

                g_diff = gl - cg
                e_diff = el - ce
                d_diff = dl - cd
                g_str = f"{cg:,} / {gl:,}" + (f" (Need +{g_diff:,} more)" if g_diff > 0 else " [✅ LIMIT REACHED]")
                e_str = f"{ce:,} / {el:,}" + (f" (Need +{e_diff:,} more)" if e_diff > 0 else " [✅ LIMIT REACHED]")
                d_str = f"{cd:,} / {dl:,}" + (f" (Need +{d_diff:,} more)" if d_diff > 0 else " [✅ LIMIT REACHED]")

                report = [
                    "📊 Live Resource Status:",
                    f"  • 🪙 Gold:   {g_str}",
                    f"  • 🧪 Elixir: {e_str}",
                ]
                if getattr(self, "village_mode", "home") == "home":
                    report.append(f"  • 💧 Dark:   {d_str}")
                report.extend([
                    "",
                    f"🎯 Trigger Rule: {rule_str}",
                    f"⚡ Condition Evaluation: {'✅ TRIGGERED (Limit Met)' if hit else '❌ NOT TRIGGERED (Below Limit)'}",
                    "─" * 42,
                ])

                if hit:
                    succ_choice = succ_var.get()
                    if "Jump" in succ_choice:
                        act_str = f"Jump ➔ Step #{jump_var.get()}"
                    elif "Restart" in succ_choice:
                        act_str = "Restart loop from Step 1"
                    elif "Stop" in succ_choice:
                        act_str = "Stop sequence"
                    else:
                        act_str = "Continue to Next Op"
                    report.append(f"Routing Action: {act_str}")
                    messagebox.showinfo("✅ Capacity Trigger: LIMIT MET", "\n".join(report), parent=dlg)
                else:
                    fail_choice = fail_var.get()
                    if "Skip" in fail_choice:
                        act_str = "Skip to Next Op (ELIF)"
                    elif "Jump" in fail_choice:
                        act_str = f"Jump ➔ Step #{fail_jump_var.get()} (ELSE branch)"
                    elif "Pause + Beep" in fail_choice:
                        act_str = "🔔 Play Warning Beep & ⏸ Auto-Pause sequence"
                        if getattr(self, "beep_enabled", True):
                            beep_async(beep_warning)
                    elif "Beep Only" in fail_choice:
                        act_str = "🔔 Play Warning Beep & Continue to Next Op"
                        if getattr(self, "beep_enabled", True):
                            beep_async(beep_warning, count=1, freq=800, duration_ms=300)
                    elif "Wait" in fail_choice:
                        act_str = f"Hold & Wait up to {timeout_var.get()}s for loot to increase"
                    else:
                        act_str = fail_choice
                    report.append(f"Routing Action: {act_str}")
                    messagebox.showwarning("ℹ️ Capacity Trigger: BELOW LIMIT", "\n".join(report), parent=dlg)

            except Exception as ex:
                messagebox.showerror("Test Error", f"Failed to test capacity condition: {ex}", parent=dlg)

        # Wall Finder Condition Test
        def test_wall_condition():
            try:
                dlg.grab_release()
                dlg.withdraw()
                is_elixir = "elixir" in type_var.get().lower()
                is_home = (getattr(self, "village_mode", "home") == "home")
                target_name = f"Elixir Wall ({'Home Lvl 5+ / ≥ 20k' if is_home else 'Builder Base Lvl 7+ / ≥ 400k'})" if is_elixir else "Gold Wall"
                try:
                    if hasattr(self, "wall_dumper"):
                        self.wall_dumper.village_mode = getattr(self, "village_mode", "home")
                        if is_elixir:
                            min_c = 20000 if is_home else 400000
                            res = self.wall_dumper.find_cheapest_wall_elixir(min_cost=min_c, select=False, auto_open=False, scroll=False)
                        else:
                            res = self.wall_dumper.find_cheapest_wall_gold(select=False, auto_open=False, scroll=False)
                    else:
                        res = None
                finally:
                    dlg.deiconify()
                    dlg.grab_set()
                    dlg.focus_force()

                if res:
                    lvl_info = f"Level {res.get('detected_level')}" if res.get('detected_level') else f"Rank #{res.get('rank')}"
                    messagebox.showinfo(
                        f"✅ {target_name} Detected",
                        f"Successfully detected {target_name} in Builder Menu!\n\n"
                        f"• Wall: {lvl_info}\n"
                        f"• Price: {res.get('price', 0):,} (Resource: {res.get('resource', 'Unknown')})\n"
                        f"• Click Position: ({res.get('click_x')}, {res.get('click_y')})\n\n"
                        f"Routing: Wall Found ➔ Execute Success Action",
                        parent=dlg
                    )
                else:
                    fail_choice = fail_var.get()
                    if "Pause + Beep" in fail_choice:
                        if getattr(self, "beep_enabled", True):
                            beep_async(beep_warning)
                    elif "Beep Only" in fail_choice:
                        if getattr(self, "beep_enabled", True):
                            beep_async(beep_warning, count=1, freq=800, duration_ms=300)

                    messagebox.showwarning(
                        f"ℹ️ {target_name} Not Detected",
                        f"Could not detect a valid {target_name} on screen.\n\n"
                        f"Tips:\n"
                        f"1. Make sure BlueStacks is visible and the Builder Menu is open.\n"
                        f"2. During automated runs, the finder will scroll down to the bottom hard-stop automatically.\n\n"
                        f"Routing: Wall Not Found ➔ {fail_choice}",
                        parent=dlg
                    )
            except Exception as ex:
                messagebox.showerror("Test Error", f"Failed to test wall finder: {ex}", parent=dlg)

        # Hotkey Condition & Keystroke Test
        def test_hotkey_condition():
            try:
                raw_k = hotkey_var.get().strip() or "ctrl+shift+5"
                fmt_k = format_hotkey_string(raw_k)
                v_code = hk_verify_rev_map.get(hk_verify_var.get(), HOTKEY_VERIFY_NONE)

                # Focus BlueStacks if required
                if focus_var.get():
                    focus_bluestacks_window()
                    time.sleep(0.08)

                is_focused = check_bluestacks_focus()
                _update_hk_focus_status()

                pre_col = None
                if v_code in (HOTKEY_VERIFY_SCREEN_CHANGE, HOTKEY_VERIFY_PIXEL_DISAPPEAR):
                    try:
                        px, py = int(x_var.get()), int(y_var.get())
                    except Exception:
                        px, py = 500, 400
                    pre_col = get_pixel_color(px, py)

                rep = 1
                try:
                    rep = int(repeat_var.get() or "1")
                except Exception:
                    rep = 1

                dispatched = send_custom_hotkey(raw_k, repeat=rep, delay_between=0.08)
                time.sleep(0.18)

                report = [
                    f"⌨️ Hotkey Command Test: '{fmt_k}' (x{rep})",
                    f"• Dispatch Result: {'✅ Dispatched' if dispatched else '❌ Failed to parse key string'}",
                    f"• Window Focus: {'🟢 BlueStacks Active' if is_focused else '🟠 Background / Not Focused'}",
                ]

                pass_rule = True
                rule_detail = ""

                if not dispatched:
                    pass_rule = False
                    rule_detail = f"Could not parse key tokens in '{raw_k}'"
                elif v_code == HOTKEY_VERIFY_NONE:
                    pass_rule = True
                    rule_detail = "None (Keystroke dispatched directly)"
                elif v_code == HOTKEY_VERIFY_FOCUS:
                    pass_rule = is_focused
                    rule_detail = "Window active verification"
                elif v_code == HOTKEY_VERIFY_SCREEN_CHANGE:
                    try:
                        px, py = int(x_var.get()), int(y_var.get())
                    except Exception:
                        px, py = 500, 400
                    post_col = get_pixel_color(px, py)
                    diff = sum(abs(a - b) for a, b in zip(pre_col, post_col)) if pre_col else 0
                    pass_rule = diff >= 15
                    rule_detail = f"Pixel change at ({px},{py}): diff={diff} (threshold: 15)"
                elif v_code == HOTKEY_VERIFY_PIXEL_MATCH:
                    if self._ref_color is None:
                        pass_rule = False
                        rule_detail = "No reference color captured for target pixel!"
                    else:
                        try:
                            px, py = int(x_var.get()), int(y_var.get())
                            tol = int(tol1_var.get())
                            rad = int(rad1_var.get())
                        except Exception:
                            px, py, tol, rad = 0, 0, 30, 5
                        m_ok, b_diff, _, _ = check_pixel_in_radius(px, py, self._ref_color, tol, rad)
                        pass_rule = m_ok
                        rule_detail = f"Target pixel ({px},{py}): {'✅ Matched' if m_ok else '❌ Mismatch'} (diff {b_diff}, tol {tol})"
                elif v_code == HOTKEY_VERIFY_PIXEL_DISAPPEAR:
                    if self._ref_color is None:
                        pass_rule = True
                        rule_detail = "No reference color to compare, passing by default"
                    else:
                        try:
                            px, py = int(x_var.get()), int(y_var.get())
                            tol = int(tol1_var.get())
                            rad = int(rad1_var.get())
                        except Exception:
                            px, py, tol, rad = 0, 0, 30, 5
                        m_ok, b_diff, _, _ = check_pixel_in_radius(px, py, self._ref_color, tol, rad)
                        pass_rule = not m_ok
                        rule_detail = f"Target pixel ({px},{py}): {'✅ Disappeared' if not m_ok else '❌ Still Present'} (diff {b_diff})"

                report.append(f"• Verification [{hk_verify_var.get()}]: {'✅ PASS' if pass_rule else '❌ FAIL'}")
                report.append(f"  {rule_detail}")
                report.append("─" * 42)

                if pass_rule:
                    succ_choice = succ_var.get()
                    report.append(f"⚡ Flow Action (TRUE): {succ_choice}")
                    if getattr(self, "beep_enabled", True):
                        beep_async(beep_success)
                    messagebox.showinfo("✅ Hotkey Command Test: PASS", "\n".join(report), parent=dlg)
                else:
                    fail_choice = fail_var.get()
                    report.append(f"⚡ Flow Action (ELSE): {fail_choice}")
                    if getattr(self, "beep_enabled", True):
                        beep_async(beep_warning)
                    messagebox.showwarning("❌ Hotkey Command Test: FAIL", "\n".join(report), parent=dlg)

            except Exception as ex:
                messagebox.showerror("Test Error", f"Failed to test hotkey command: {ex}", parent=dlg)

        # Comprehensive Pixel Condition Test
        def test_full_condition():
            try:
                dlg.grab_release()
                dlg.withdraw()
                pins_were_visible = False
                if hasattr(self, "pin_manager") and self.pin_manager.visible:
                    pins_were_visible = True
                    self.pin_manager.hide()

                def do_full_test():
                    report_lines = []
                    p1_pass = False
                    overall = False
                    try:
                        cx = int(x_var.get())
                        cy = int(y_var.get())
                        tol1 = int(tol1_var.get())
                        rad1 = int(rad1_var.get())
                        m1 = "rgb_hue" if "Adaptive" in mode1_var.get() else ("rgb" if "Exact" in mode1_var.get() else "hue")

                        if self._ref_color is None:
                            report_lines.append("Pixel 1: ❌ No reference color captured!")
                        else:
                            m1_ok, b_diff1, b_c1, info1 = check_pixel_in_radius(cx, cy, self._ref_color, tol1, rad1, m1)
                            curr1 = get_pixel_color(cx, cy)
                            p1_pass = m1_ok
                            st1 = "✅ MATCH" if m1_ok else "❌ MISMATCH"
                            report_lines.append(f"Pixel 1 at ({cx},{cy}): {st1} (diff {b_diff1}, tol {tol1})")
                            report_lines.append(f"   Screen: {curr1} | Target: {self._ref_color}")

                        check_p2 = p2_enable_var.get()
                        p2_pass = False
                        if "WATCH" in logic_var.get():
                            logic_str = "WATCH"
                        elif "OR" in logic_var.get():
                            logic_str = "OR"
                        else:
                            logic_str = "AND"

                        if check_p2:
                            cx2 = int(x2_var.get())
                            cy2 = int(y2_var.get())
                            tol2 = int(tol2_var.get())
                            rad2 = int(rad2_var.get())
                            m2 = "rgb_hue" if "Adaptive" in mode2_var.get() else ("rgb" if "Exact" in mode2_var.get() else "hue")

                            if self._ref_color2 is None:
                                report_lines.append("Pixel 2: ❌ No reference color captured!")
                            else:
                                m2_ok, b_diff2, b_c2, info2 = check_pixel_in_radius(cx2, cy2, self._ref_color2, tol2, rad2, m2)
                                curr2 = get_pixel_color(cx2, cy2)
                                p2_pass = m2_ok
                                st2 = "✅ MATCH" if m2_ok else "❌ MISMATCH"
                                report_lines.append(f"Pixel 2 at ({cx2},{cy2}): {st2} (diff {b_diff2}, tol {tol2})")
                                report_lines.append(f"   Screen: {curr2} | Target: {self._ref_color2}")

                            if logic_str == "AND":
                                overall = p1_pass and p2_pass
                            else:
                                overall = p1_pass or p2_pass
                        else:
                            overall = p1_pass

                        report_lines.append("─" * 40)
                        if logic_str == "WATCH":
                            report_lines.append(f"Rule [WATCH Mode]: {'✅ ACTIVE (Signal Found)' if overall else '⏳ WAITING'}")
                            if p2_pass:
                                report_lines.append("Action: P2 (Return Home) detected ➔ Click Return Home & restart loop")
                            elif p1_pass:
                                report_lines.append("Action: P1 (Fast-Forward) detected ➔ Click Fast-Forward & wait delay")
                            else:
                                report_lines.append(f"Action: Neither currently visible ➔ Dynamic polling active up to {timeout_var.get()}s")
                        elif check_p2:
                            report_lines.append(f"Rule [{logic_str}]: {'✅ PASS' if overall else '❌ FAIL'}")
                        else:
                            report_lines.append(f"Condition: {'✅ PASS' if overall else '❌ FAIL'}")

                        if logic_str != "WATCH":
                            is_drag_op = (type_var.get() == "drag")
                            act_verb = "Execute drag" if is_drag_op else "Execute click"
                            fail_verb = "Skip drag" if is_drag_op else "Skip click"
                            hold_verb = "Hold drag" if is_drag_op else "Hold click"
                            if overall:
                                succ_choice = succ_var.get()
                                if "Jump" in succ_choice:
                                    route = f"{act_verb} ➔ Jump to Step #{jump_var.get()}"
                                elif "Restart" in succ_choice:
                                    route = f"{act_verb} ➔ Restart loop from Step 1"
                                elif "Stop" in succ_choice:
                                    route = f"{act_verb} ➔ Stop sequence"
                                else:
                                    route = f"{act_verb} ➔ Continue to Next Op"
                                report_lines.append(f"Action: {route}")
                                if is_drag_op:
                                    try:
                                        x1, y1 = int(x_var.get()), int(y_var.get())
                                        x2, y2 = int(drag_x_var.get()), int(drag_y_var.get())
                                        dist = int(round(math.hypot(x2 - x1, y2 - y1)))
                                        report_lines.append(f"↔ Drag Target: ({x1},{y1}) ➔ ({x2},{y2}) [dist: {dist}px]")
                                        report_lines.append("💡 Click '🚀 Test Drag Motion Live on Screen' to test the physical drag on BlueStacks.")
                                    except Exception:
                                        pass
                            else:
                                fail_choice = fail_var.get()
                                if "Skip" in fail_choice:
                                    route = f"{fail_verb} ➔ Go to next step (ELIF)"
                                elif "Jump" in fail_choice:
                                    route = f"{fail_verb} ➔ Jump to Step #{fail_jump_var.get()} (ELSE branch)"
                                elif "Wait" in fail_choice:
                                    to_choice = timeout_act_var.get()
                                    if "Jump" in to_choice:
                                        route = f"{hold_verb} ➔ Wait up to {timeout_var.get()}s, then Timeout ➔ Jump to Step #{to_jump_var.get()}"
                                    else:
                                        route = f"{hold_verb} ➔ Wait up to {timeout_var.get()}s, then Timeout ➔ {to_choice}"
                                else:
                                    route = fail_choice
                                report_lines.append(f"Action: {route}")
                    finally:
                        if pins_were_visible:
                            self.pin_manager.show()
                        dlg.deiconify()
                        dlg.grab_set()
                        dlg.focus_force()

                    msg_title = "✅ Condition Test: PASS" if overall else "❌ Condition Test: FAIL"
                    if overall:
                        messagebox.showinfo(msg_title, "\n".join(report_lines), parent=dlg)
                    else:
                        messagebox.showwarning(msg_title, "\n".join(report_lines), parent=dlg)

                self.root.after(120, do_full_test)
            except Exception as ex:
                dlg.deiconify()
                dlg.grab_set()
                messagebox.showerror("Error", f"Could not test condition: {ex}", parent=dlg)

        btn_test_condition = ttk.Button(
            lf3, text="🔍 Test Entire Condition (Pixel 1 + Pixel 2 Rule)",
            command=test_full_condition
        )
        btn_test_condition.pack(fill="x", pady=(4, 2))

        btn_test_drag_motion = ttk.Button(
            lf3, text="🚀 Test Drag Motion Live on Screen",
            command=test_drag_live
        )

        drag_tab2_status_lbl = ttk.Label(
            lf3, text="", font=("Segoe UI", 9, "bold"), foreground="#00aa66"
        )

        # Dynamic Operation Type View Switcher
        def _on_type_change(*_):
            act_type = type_var.get()
            _update_drag_state()

            # Tab 1: Position controls
            if act_type == "drag":
                pos_title_lbl.config(text="Drag Start (From):")
                pos_hint_lbl.config(text="")
                btn_pick_pos.config(state="normal", text="🎯 Pick Start Only")
                x_entry.config(state="normal")
                y_entry.config(state="normal")
            elif act_type in ("capacity_trigger", "read_home_storage"):
                pos_title_lbl.config(text="Click Position:")
                pos_hint_lbl.config(text="(Storage/Capacity check only — no click position needed)")
                btn_pick_pos.config(state="disabled", text="🎯 Pick from Screen")
                x_entry.config(state="disabled")
                y_entry.config(state="disabled")
            elif act_type in ("record_info", "collect_info", "scan_info"):
                pos_title_lbl.config(text="Scan Region:")
                pos_hint_lbl.config(text="(Configured in Screen Box Setup below — up to 40 small steady scrolls)")
                btn_pick_pos.config(state="disabled", text="🎯 Pick from Screen")
                x_entry.config(state="disabled")
                y_entry.config(state="disabled")
            elif act_type in ("builder_status", "read_builder_status", "scan_builder_status"):
                pos_title_lbl.config(text="Scan Region:")
                pos_hint_lbl.config(text="(Configured in Screen Box Setup below — user-drawn box)")
                btn_pick_pos.config(state="disabled", text="🎯 Pick from Screen")
                x_entry.config(state="disabled")
                y_entry.config(state="disabled")
            elif act_type in ("read_code", "copy_code", "read_and_copy_code"):
                pos_title_lbl.config(text="Scan Region:")
                pos_hint_lbl.config(text="(Configured in Screen Box Setup below — box over message)")
                btn_pick_pos.config(state="disabled", text="🎯 Pick from Screen")
                x_entry.config(state="disabled")
                y_entry.config(state="disabled")
            elif act_type in ("setting", "setting_action", "settings"):
                pos_title_lbl.config(text="Target Element:")
                pos_hint_lbl.config(text="(Configured in Screen Box Setup below — 0,0,0,0 searches full screen)")
                btn_pick_pos.config(state="disabled", text="🎯 Pick from Screen")
                x_entry.config(state="disabled")
                y_entry.config(state="disabled")
            elif act_type in ("pinch", "zoom", "two_finger_pinch", "clamp", "climp", "pinch_zoom"):
                pos_title_lbl.config(text="Pinch Center:")
                pos_hint_lbl.config(text="(Center of pinch gesture — (0,0) auto-centers on BlueStacks)")
                btn_pick_pos.config(state="normal", text="🎯 Pick Center on Screen")
                x_entry.config(state="normal")
                y_entry.config(state="normal")
            elif act_type in ("record", "record_gesture", "replay_record", "macro_record"):
                pos_title_lbl.config(text="Start Anchor:")
                pos_hint_lbl.config(text="(Auto-filled from first recorded touch/click position — click 'Start Recording' below)")
                btn_pick_pos.config(state="disabled", text="🎯 Pick from Screen")
                x_entry.config(state="disabled")
                y_entry.config(state="disabled")
            elif act_type in ("find_wall_gold", "find_wall_elixir", "wall_upgrade", "upgrade_priority_building", "upgrade_priority_troop", "upgrade_priority_pet"):
                pos_title_lbl.config(text="Click Position:")
                pos_hint_lbl.config(text="(Auto-scanned dynamically from Overview Menu — no click position needed)")
                btn_pick_pos.config(state="disabled", text="🎯 Pick from Screen")
                x_entry.config(state="disabled")
                y_entry.config(state="disabled")
            elif act_type == "hotkey":
                pos_title_lbl.config(text="Click Position:")
                pos_hint_lbl.config(text="(Keyboard shortcut — no click position needed)")
                btn_pick_pos.config(state="disabled", text="🎯 Pick from Screen")
                x_entry.config(state="disabled")
                y_entry.config(state="disabled")
            elif act_type in ("raid_decision", "raid_loot_read", "base_scan"):
                pos_title_lbl.config(text="Click Position:")
                pos_hint_lbl.config(text="(Screen Vision AI — no click position needed)")
                btn_pick_pos.config(state="disabled", text="🎯 Pick from Screen")
                x_entry.config(state="disabled")
                y_entry.config(state="disabled")
            else:
                pos_title_lbl.config(text="Click Position:")
                pos_hint_lbl.config(text="")
                btn_pick_pos.config(state="normal", text="🎯 Pick from Screen")
                x_entry.config(state="normal")
                y_entry.config(state="normal")

            # Tab 2: Switch views
            for w in (pixel_cb, lf1, lf2, capacity_frame, wall_finder_frame, priority_action_frame, hotkey_condition_frame, raid_frame, home_storage_frame):
                w.pack_forget()
            btn_test_drag_motion.pack_forget()
            drag_tab2_status_lbl.pack_forget()

            if act_type in ("upgrade_priority_building", "priority_building", "upgrade_priority_troop", "priority_troop", "upgrade_priority_pet", "priority_pet"):
                priority_action_frame.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                cat_title = "Hero Pets" if "pet" in act_type else ("Army & Laboratory Research" if "troop" in act_type else "Buildings & Heroes")
                priority_info_lbl.config(
                    text=f"🎯 {cat_title} Overview Menu Scanner:\n"
                         f"• Dynamic Vision Scanner targeting your priority upgrades.\n"
                         f"• Gated by Account Town Hall constraints (e.g. Pet House skipped if TH < 14).\n"
                         f"• Selects the target card on the village base without confirming the upgrade.\n"
                         f"• IF Target Found & Selected ➔ Follows Success Action below.\n"
                         f"• IF Target Not Found / Maxed / Unavailable ➔ Follows Failure Action below."
                )
                lbl_true.config(text="IF Priority Target Found & Selected:")
                lbl_false.config(text="IF Target Not Found / Maxed (Else):")
            elif act_type == "capacity_trigger":
                capacity_frame.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                lbl_true.config(text="IF Triggered (Limit Hit):")
                lbl_false.config(text="IF Below Limit (Else):")
                btn_test_condition.config(
                    text="🔍 Test Capacity Trigger (Live Loot vs Limits)",
                    command=test_capacity_condition
                )
                _update_live_loot_label()
            elif act_type in ("find_wall_gold", "find_wall_elixir", "record_info", "builder_status", "wall_upgrade", "read_code", "copy_code", "read_and_copy_code"):
                wall_finder_frame.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                if act_type in ("read_code", "copy_code", "read_and_copy_code"):
                    wall_info_lbl.config(
                        text="🔢 Read & Copy Numerical Code (Clipboard Extractor):\n"
                             "• Reads the message in the selected screen box (e.g. 'code: 123456', 'OTP: 839201').\n"
                             "• Extracts ONLY the numerical digits from the text.\n"
                             "• Copies the code directly to the Windows clipboard for instant pasting.\n"
                             "• IF numerical code extracted ➔ Follows Success Action.\n"
                             "• IF no code found (Else) ➔ Follows Failure Action (or wait_retry if timeout > 0)."
                    )
                    lbl_true.config(text="IF Numerical Code Extracted & Copied:")
                    lbl_false.config(text="IF No Code Found (Else):")
                    btn_test_condition.config(
                        text="🔍 Test Read & Copy Code (Live Screen)",
                        command=test_read_code_live
                    )
                elif act_type in ("builder_status", "read_builder_status", "scan_builder_status"):
                    wall_info_lbl.config(
                        text="🔨 Active Builder Status Reader:\n"
                             "• Reads all ongoing upgrades in the user-selected box (or builder banner popup).\n"
                             "• Extracts Building Name, Time Remaining, and Apprentice Builder active status.\n"
                             "• Read-Only: Collects information only without modifying anything.\n"
                             "• Saves collected info to logs/builder_status.json and memory.\n"
                             "• IF builders active ➔ Follows Success Action.\n"
                             "• IF no builders active / empty (Else) ➔ Follows Failure Action."
                    )
                    lbl_true.config(text="IF Builder Rows Detected:")
                    lbl_false.config(text="IF No Active Builders (Else):")
                    btn_test_condition.config(
                        text="🔍 Test Read Builder Status (Live Screen)",
                        command=test_builder_status_live
                    )
                elif act_type in ("record_info", "collect_info", "scan_info"):
                    wall_info_lbl.config(
                        text="📋 Record Info Cards (Box Scanning):\n"
                             "• Reads and records all written building info inside your selected box (or Builder Menu).\n"
                             "• Uses small, slow, steady scrolls up to 40 times to analyze cards one by one.\n"
                             "• Records Building Name, Subtitle/Level, Cost, Resource Type, and Upgrade Time.\n"
                             "• Read-Only: Collects info only without clicking upgrade or modifying anything.\n"
                             "• Saves collected info to memory and logs/recorded_info.json.\n"
                             "• IF cards recorded ➔ Follows Success Action.\n"
                             "• IF no cards detected (Else) ➔ Follows Failure Action."
                    )
                    lbl_true.config(text="IF Cards Recorded:")
                    lbl_false.config(text="IF No Cards Detected (Else):")
                    btn_test_condition.config(
                        text="🔍 Test Record Info (Scan Box)",
                        command=test_record_box_live
                    )
                elif act_type in ("find_wall_gold", "wall_upgrade"):
                    wall_info_lbl.config(
                        text="🪙 Gold Wall Finder:\n"
                             "• Automatically scrolls the Builder Menu down to the bottom hard-stop to reveal all wall tiers.\n"
                             "• Identifies the lowest-cost Gold wall tier and selects it on the village base.\n"
                             "• If no Gold wall can be found, executes the Failure/Else action below."
                    )
                    lbl_true.config(text="IF Wall Selected:")
                    lbl_false.config(text="IF Wall Not Found (Else):")
                    btn_test_condition.config(
                        text="🔍 Test Gold Wall Detection",
                        command=test_wall_condition
                    )
                else:
                    is_h = (getattr(self, "village_mode", "home") == "home")
                    sub_txt = "Home Village Lvl 5+ (≥ 20k) up to TH18 Lvl 19" if is_h else "Builder Base Lvl 7+ (≥ 400k)"
                    wall_info_lbl.config(
                        text=f"🧪 Elixir Wall Finder ({sub_txt}):\n"
                             "• Automatically scrolls the Builder Menu down to reveal all wall tiers.\n"
                             f"• Filters strictly for walls supporting Elixir upgrades ({sub_txt}).\n"
                             "• Identifies the lowest-cost valid Elixir wall tier and selects it on the village base.\n"
                             "• If no valid Elixir wall is available, executes the Failure/Else action below."
                    )
                    lbl_true.config(text="IF Wall Selected:")
                    lbl_false.config(text="IF Wall Not Found (Else):")
                    btn_test_condition.config(
                        text="🔍 Test Elixir Wall Detection",
                        command=test_wall_condition
                    )
            elif act_type in ("setting", "setting_action", "settings"):
                wall_finder_frame.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                wall_info_lbl.config(
                    text="⚙️ Setting / Describe Box Locator & Clicker:\n"
                         "• Locates the described element/box on the screen or in browser DOM.\n"
                         "• Matches text (e.g. '720P', 'Smart Ratio', '5s'), templates (sliders icon), or DOM elements.\n"
                         "• Target Click Point: center, icon (sliders setting icon on right), right, or left.\n"
                         "• IF element found & clicked ➔ Follows Success Action.\n"
                         "• IF element not found (Else) ➔ Follows Failure Action (or wait_retry if timeout > 0)."
                )
                lbl_true.config(text="IF Element Found & Clicked:")
                lbl_false.config(text="IF Element Not Found (Else):")
                btn_test_condition.config(
                    text="🔍 Test Find & Click (Live Screen)",
                    command=test_setting_box_live
                )
            elif act_type in ("pinch", "zoom", "two_finger_pinch", "clamp", "climp", "pinch_zoom"):
                wall_finder_frame.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                wall_info_lbl.config(
                    text="🤏 Two-Finger Pinch / Zoom Gesture:\n"
                         "• Zoom Out: Two-finger pinch / clamp inward towards center.\n"
                         "• Zoom In: Two-finger outward motion / spread away from center.\n"
                         "• Supports Multi-Touch Touch Injection, Ctrl + Mouse Wheel, and Hotkeys.\n"
                         "• IF gesture completes ➔ Follows Success Action below.\n"
                         "• IF gesture fails / window not focused (Else) ➔ Follows Failure Action."
                )
                lbl_true.config(text="IF Gesture Completed:")
                lbl_false.config(text="IF Gesture Failed (Else):")
                btn_test_condition.config(
                    text="🔍 Test Pinch / Zoom (Live Screen)",
                    command=test_pinch_live
                )
            elif act_type in ("record", "record_gesture", "replay_record", "macro_record"):
                wall_finder_frame.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                wall_info_lbl.config(
                    text="🔴 Recorded Screen Movement & Touch/Click Replay:\n"
                         "• Replays your exact recorded clicks, drags, swipes, scrolls, and keystrokes.\n"
                         "• Preserves exact screen coordinates and timing (scalable via Playback Speed).\n"
                         "• IF replay completes ➔ Follows Success Action below.\n"
                         "• IF no recording saved / failed (Else) ➔ Follows Failure Action."
                )
                lbl_true.config(text="IF Replay Completed:")
                lbl_false.config(text="IF Empty / Failed (Else):")
                btn_test_condition.config(
                    text="▶️ Replay Recorded Gesture (Live Screen)",
                    command=test_replay_live
                )
            elif act_type == "hotkey":
                hotkey_condition_frame.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                lbl_true.config(text="IF Hotkey Sent / Verified:")
                lbl_false.config(text="IF Failed / Not Focused (Else):")
                btn_test_condition.config(
                    text="⌨️ Test Send Hotkey Now & Verify",
                    command=test_hotkey_condition
                )
                _update_hk_focus_status()
            elif act_type == "raid_loot_read":
                raid_frame.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                raid_frame.config(text="💰 Enemy Available Loot Scanner (Top-Left HUD)")
                raid_info_lbl.config(
                    text="• Scans top-left available raid loot (🪙 Gold, 🧪 Elixir, 💧 Dark Elixir).\n"
                         "• Pure loot threshold check — NO base layout analysis or Edrag scoring."
                )
                raid_row1.pack(fill="x", pady=2, before=raid_result_box)
                raid_row2.pack_forget()
                raid_result_lbl.config(text="Click 'Test Enemy Raid Loot' to scan available loot...", fg="#00ff88")
                lbl_true.config(text="IF Loot Target Met (🪙/🧪/💧 >= Min):")
                lbl_false.config(text="IF Below Target (Skip/Next):")
                btn_test_condition.config(
                    text="💰 Test Enemy Raid Loot OCR on Screen",
                    command=test_raid_condition
                )
            elif act_type == "base_scan":
                raid_frame.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                raid_frame.config(text="🏰 Enemy Base Layout Scanner (Outer Collectors & Edrag Chain)")
                raid_info_lbl.config(
                    text="• Scans battlefield layout only:\n"
                         "  - 50% Outer Collector access (free loot outside walls)\n"
                         "  - 50% Building clustering for Electro Dragon lightning chains\n"
                         "• Pure layout score (0-100) — NO loot reading performed."
                )
                raid_row1.pack_forget()
                raid_row2.pack(fill="x", pady=(4, 2), before=raid_result_box)
                raid_score_title_lbl.config(text="⚖️ Min Layout Score (0-100):")
                raid_score_desc_lbl.config(text="(50% Outer Collectors + 50% Edrag Clustering)")
                raid_result_lbl.config(text="Click 'Test Base Layout' to evaluate collector placement & clustering...", fg="#00ff88")
                lbl_true.config(text="IF Layout Accepted (Score >= Min):")
                lbl_false.config(text="IF Layout Rejected (Skip/Next):")
                btn_test_condition.config(
                    text="🏰 Test Base Layout AI on Screen",
                    command=test_raid_condition
                )
            elif act_type == "raid_decision":
                raid_frame.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                raid_frame.config(text="🎯 Home Village Full Attack Decision Engine (50/25/25 Unified Rule)")
                raid_info_lbl.config(
                    text="• Bundled all-in-one attack decision engine:\n"
                         "  - 50% Available Loot (Gold, Elixir, Dark Elixir)\n"
                         "  - 25% Outer Collector accessibility\n"
                         "  - 25% Edrag lightning chain clustering density\n"
                         "• Evaluates Total Score (0-100) to decide whether to Attack or Skip/Next."
                )
                raid_row1.pack(fill="x", pady=2, before=raid_result_box)
                raid_row2.pack(fill="x", pady=(4, 2), before=raid_result_box)
                raid_score_title_lbl.config(text="⚖️ Min Pass Score (0-100):")
                raid_score_desc_lbl.config(text="(50% Loot + 25% Outer Collectors + 25% Edrag Clustering)")
                raid_result_lbl.config(text="Click 'Test Full Raid Decision' to evaluate current BlueStacks screen...", fg="#00ff88")
                lbl_true.config(text="IF Pass (Score >= Min -> Attack):")
                lbl_false.config(text="IF Fail (Score < Min -> Skip/Next):")
                btn_test_condition.config(
                    text="🎯 Test Full Raid Decision (50/25/25) on Screen",
                    command=test_raid_condition
                )
            elif act_type in ("read_home_storage", "read_my_loot", "home_storage_read"):
                home_storage_frame.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                lbl_true.config(text="IF Pass / Triggered:")
                lbl_false.config(text="IF Below / Failed (Else):")
                btn_test_condition.config(
                    text="📦 Test Home Storage OCR on Current Screen",
                    command=test_storage_condition
                )
            elif act_type == "drag":
                pixel_cb.pack(before=lf3, anchor="w", pady=(0, 6))
                lf1.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                lf2.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                lbl_true.config(text="IF Matched ➔ Drag Motion:")
                lbl_false.config(text="IF Mismatch ➔ Skip/Else:")
                btn_test_condition.config(
                    text="🔍 Test Pixel Condition Before Drag",
                    command=test_full_condition
                )
                btn_test_condition.pack(fill="x", pady=(4, 2))
                btn_test_drag_motion.pack(fill="x", pady=(2, 2))
                drag_tab2_status_lbl.pack(fill="x", pady=(2, 2))
                _update_drag_info()
            else:
                pixel_cb.pack(before=lf3, anchor="w", pady=(0, 6))
                lf1.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                lf2.pack(before=lf3, fill="x", expand=False, pady=(0, 6))
                lbl_true.config(text="IF Matched (TRUE):")
                lbl_false.config(text="IF Mismatch (FALSE):")
                btn_test_condition.config(
                    text="🔍 Test Entire Condition (Pixel 1 + Pixel 2 Rule)",
                    command=test_full_condition
                )
                btn_test_condition.pack(fill="x", pady=(4, 2))

        type_combo.bind("<<ComboboxSelected>>", _on_type_change)
        _on_type_change()

        # ── Bottom Bar Buttons & Save Handler ──
        ttk.Label(
            bottom_bar, text="💡 Tip: Tab 1 = Click & Timing | Tab 2 = IF/ELIF/ELSE & Logic",
            font=("Arial", 8), foreground="#555555"
        ).pack(side="left")

        def save():
            try:
                mode1_choice = mode1_var.get()
                m1_code = "rgb_hue" if "Adaptive" in mode1_choice else ("rgb" if "Exact" in mode1_choice else "hue")

                mode2_choice = mode2_var.get()
                m2_code = "rgb_hue" if "Adaptive" in mode2_choice else ("rgb" if "Exact" in mode2_choice else "hue")

                succ_choice = succ_var.get()
                on_succ_val = succ_rev_map.get(succ_choice, SUCCESS_NEXT)

                fail_choice = fail_var.get()
                on_fail_val = fail_rev_map.get(fail_choice, FAIL_WAIT_RETRY)

                log_choice = logic_var.get()
                if "WATCH" in log_choice:
                    logic_code = "WATCH"
                elif "OR" in log_choice:
                    logic_code = "OR"
                else:
                    logic_code = "AND"

                t_val = float(timeout_var.get() or "0.0")
                saved_timeout = t_val if ("Wait" in fail_choice or logic_code == "WATCH" or t_val > 0) else 0.0

                cap_res_val = cap_rev_map.get(cap_res_var.get(), CAP_RES_BOTH)
                try:
                    cap_g_val = int(str(cap_gold_var.get()).replace(",", "").strip())
                except Exception:
                    cap_g_val = 0
                try:
                    cap_e_val = int(str(cap_elixir_var.get()).replace(",", "").strip())
                except Exception:
                    cap_e_val = 0
                try:
                    cap_de_val = int(str(cap_dark_var.get()).replace(",", "").strip())
                except Exception:
                    cap_de_val = 0

                hk_v_val = hk_verify_rev_map.get(hk_verify_var.get(), HOTKEY_VERIFY_NONE)
                saved_hk_keys = hotkey_var.get().strip() or "ctrl+shift+5"

                # Home Village Raid Settings extraction
                try:
                    raid_g_val = int(str(raid_min_gold_var.get()).replace(",", "").strip())
                except Exception:
                    raid_g_val = 350000
                try:
                    raid_e_val = int(str(raid_min_elixir_var.get()).replace(",", "").strip())
                except Exception:
                    raid_e_val = 350000
                try:
                    raid_de_val = int(str(raid_min_de_var.get()).replace(",", "").strip())
                except Exception:
                    raid_de_val = 3500
                try:
                    raid_score_val = float(str(raid_min_score_var.get()).strip())
                except Exception:
                    raid_score_val = 60.0

                # Home Village Own Storage Settings extraction
                try:
                    hs_g_val = int(str(hs_max_gold_var.get()).replace(",", "").strip())
                except Exception:
                    hs_g_val = 0
                try:
                    hs_e_val = int(str(hs_max_elixir_var.get()).replace(",", "").strip())
                except Exception:
                    hs_e_val = 0
                try:
                    hs_de_val = int(str(hs_max_de_var.get()).replace(",", "").strip())
                except Exception:
                    hs_de_val = 0
                hs_rule_val = hs_rule_var.get()

                to_act_choice = timeout_act_var.get()
                on_timeout_val = timeout_rev_map.get(to_act_choice, TIMEOUT_JUMP)

                # If in Wait & Retry mode and timeout action is Jump, use the timeout jump target
                if "Wait" in fail_choice:
                    saved_fail_jump = int(to_jump_var.get() or "1")
                else:
                    saved_fail_jump = int(fail_jump_var.get() or "1")

                is_hotkey_pix = (type_var.get() == "hotkey" and hk_v_val in (HOTKEY_VERIFY_PIXEL_MATCH, HOTKEY_VERIFY_PIXEL_DISAPPEAR))
                save_check_pix = pixel_var.get() or is_hotkey_pix
                save_ref_color = self._ref_color if save_check_pix else None

                new_action = ClickAction(
                    x=int(x_var.get()),
                    y=int(y_var.get()),
                    delay_to_next=float(delay_var.get()),
                    click_type=type_var.get(),
                    randomize_pos=int(rnd_pos_var.get()),
                    randomize_time=float(rnd_time_var.get()),
                    repeat=int(repeat_var.get()),
                    description=desc_var.get(),
                    drag_to_x=int(drag_x_var.get() or "0") if type_var.get() == "drag" else 0,
                    drag_to_y=int(drag_y_var.get() or "0") if type_var.get() == "drag" else 0,
                    # Window & Safety
                    check_focus=focus_var.get(),
                    check_bounds=bounds_var.get(),
                    verify_click=verify_var.get(),
                    # Pixel 1
                    check_pixel=save_check_pix,
                    reference_color=save_ref_color,
                    pixel_tolerance=int(tol1_var.get()),
                    pixel_radius=int(rad1_var.get()),
                    pixel_mode=m1_code,
                    # Pixel 2
                    check_pixel2=p2_enable_var.get() if pixel_var.get() else False,
                    pixel2_x=int(x2_var.get()) if x2_var.get() else int(x_var.get()),
                    pixel2_y=int(y2_var.get()) if y2_var.get() else int(y_var.get()),
                    pixel2_color=self._ref_color2 if (pixel_var.get() and p2_enable_var.get()) else None,
                    pixel2_tolerance=int(tol2_var.get()),
                    pixel2_radius=int(rad2_var.get()),
                    pixel2_mode=m2_code,
                    pixel_logic=logic_code,
                    # Dynamic Wait Timeout
                    wait_timeout=saved_timeout,
                    timeout_action=on_timeout_val,
                    # Workflow Routing
                    on_success=on_succ_val,
                    jump_target=int(jump_var.get() or "1"),
                    on_failure=on_fail_val,
                    fail_jump_target=saved_fail_jump,
                    # Capacity Trigger
                    capacity_resource=cap_res_val,
                    capacity_gold_limit=cap_g_val,
                    capacity_elixir_limit=cap_e_val,
                    capacity_dark_elixir_limit=cap_de_val,
                    # Hotkey Settings
                    hotkey_keys=saved_hk_keys,
                    hotkey_verification=hk_v_val,
                    # Home Village Raid Settings
                    raid_min_gold=raid_g_val,
                    raid_min_elixir=raid_e_val,
                    raid_min_dark_elixir=raid_de_val,
                    raid_min_score=raid_score_val,
                    raid_action_mode="50_25_25",
                    # Home Village Own Storage Settings
                    storage_limit_gold=hs_g_val,
                    storage_limit_elixir=hs_e_val,
                    storage_limit_dark_elixir=hs_de_val,
                    storage_rule=hs_rule_val,
                    # Screen Box Settings (record_info, builder_status, read_code, upgrade a specific building & setting)
                    box_x1=int(box_x1_var.get() or "0") if type_var.get() in ("record_info", "collect_info", "scan_info", "builder_status", "read_builder_status", "scan_builder_status", "upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building", "read_code", "copy_code", "read_and_copy_code", "setting", "setting_action", "settings") else 0,
                    box_y1=int(box_y1_var.get() or "0") if type_var.get() in ("record_info", "collect_info", "scan_info", "builder_status", "read_builder_status", "scan_builder_status", "upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building", "read_code", "copy_code", "read_and_copy_code", "setting", "setting_action", "settings") else 0,
                    box_x2=int(box_x2_var.get() or "0") if type_var.get() in ("record_info", "collect_info", "scan_info", "builder_status", "read_builder_status", "scan_builder_status", "upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building", "read_code", "copy_code", "read_and_copy_code", "setting", "setting_action", "settings") else 0,
                    box_y2=int(box_y2_var.get() or "0") if type_var.get() in ("record_info", "collect_info", "scan_info", "builder_status", "read_builder_status", "scan_builder_status", "upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building", "read_code", "copy_code", "read_and_copy_code", "setting", "setting_action", "settings") else 0,
                    max_scrolls=int(box_scrolls_var.get() or "40") if type_var.get() in ("record_info", "collect_info", "scan_info", "upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building") else 40,
                    village_mode=village_mode_var.get() if type_var.get() in ("record_info", "collect_info", "scan_info", "builder_status", "read_builder_status", "scan_builder_status", "upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building", "read_code", "copy_code", "read_and_copy_code", "setting", "setting_action", "settings") else "auto",
                    target_building=target_building_var.get() if type_var.get() in ("upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building") else "",
                    # Priority Upgrade Settings
                    account_slot=priority_slot_var.get().replace("Slot ", "").strip() if "Slot " in priority_slot_var.get() else "auto",
                    auto_open=priority_auto_open_var.get(),
                    # Setting / Describe Box Settings
                    setting_query=setting_query_var.get() if type_var.get() in ("setting", "setting_action", "settings") else "720P | Smart Ratio | 5s",
                    setting_strategy=setting_strategy_var.get() if type_var.get() in ("setting", "setting_action", "settings") else "auto",
                    setting_click_target=setting_click_target_var.get() if type_var.get() in ("setting", "setting_action", "settings") else "center",
                    # Two-Finger Pinch / Zoom Settings
                    pinch_direction="zoom_in" if "zoom_in" in pinch_dir_var.get().lower() else "zoom_out",
                    pinch_method=pinch_method_var.get().strip().lower() or "auto",
                    pinch_span=int(pinch_span_var.get() or "300") if type_var.get() in ("pinch", "zoom", "two_finger_pinch", "clamp", "climp", "pinch_zoom") else 300,
                    pinch_duration=float(pinch_duration_var.get() or "0.35") if type_var.get() in ("pinch", "zoom", "two_finger_pinch", "clamp", "climp", "pinch_zoom") else 0.35,
                    pinch_x1=int(pinch_x1_var.get() or "0") if type_var.get() in ("pinch", "zoom", "two_finger_pinch", "clamp", "climp", "pinch_zoom") else 0,
                    pinch_y1=int(pinch_y1_var.get() or "0") if type_var.get() in ("pinch", "zoom", "two_finger_pinch", "clamp", "climp", "pinch_zoom") else 0,
                    pinch_x2=int(pinch_x2_var.get() or "0") if type_var.get() in ("pinch", "zoom", "two_finger_pinch", "clamp", "climp", "pinch_zoom") else 0,
                    pinch_y2=int(pinch_y2_var.get() or "0") if type_var.get() in ("pinch", "zoom", "two_finger_pinch", "clamp", "climp", "pinch_zoom") else 0,
                    # Recorded Gesture / Macro Replay Settings
                    recorded_events=[dict(ev) for ev in recorded_events_buf] if type_var.get() in ("record", "record_gesture", "replay_record", "macro_record") else [],
                    record_speed=max(0.1, float(record_speed_var.get() or "1.0")) if type_var.get() in ("record", "record_gesture", "replay_record", "macro_record") else 1.0,
                    record_include_keyboard=record_kbd_var.get() if type_var.get() in ("record", "record_gesture", "replay_record", "macro_record") else True,
                    record_include_hover=record_hover_var.get() if type_var.get() in ("record", "record_gesture", "replay_record", "macro_record") else True,
                )
                if save_callback:
                    save_callback(new_action)
                self._refresh_tree()
                dlg.destroy()
            except ValueError as e:
                messagebox.showerror("Invalid Input", str(e), parent=dlg)

        tk.Button(
            bottom_bar, text="💾 Save Operation", command=save,
            bg="#28a745", fg="white", font=("Arial", 10, "bold"),
            padx=16, pady=3, relief="raised", cursor="hand2"
        ).pack(side="right", padx=(6, 0))

        ttk.Button(bottom_bar, text="Cancel", command=dlg.destroy).pack(side="right")

    # ── Sequence Management ────────────────────────────────────────────

    def _adjust_jumps_on_insert(self, insert_idx: int, count: int = 1):
        """
        Automatically increments jump targets (>= pos) across existing actions
        when new step(s) are inserted at insert_idx (0-based).
        Must be called BEFORE inserting into self.click_actions.
        """
        pos = insert_idx + 1  # 1-based inserted position
        adjusted_count = 0
        for act in self.click_actions:
            # Adjust jump_target (only when action uses jump on success)
            if getattr(act, "on_success", "") == "jump":
                jt = getattr(act, "jump_target", 0)
                if jt and jt >= pos:
                    act.jump_target = jt + count
                    adjusted_count += 1

            # Adjust fail_jump_target (only when action uses jump on failure or timeout jump)
            uses_fail_jump = (getattr(act, "on_failure", "") == "jump" or (
                getattr(act, "on_failure", "") == "wait_retry" and
                getattr(act, "wait_timeout", 0) > 0 and
                getattr(act, "timeout_action", "") == "jump"
            ))
            if uses_fail_jump:
                fjt = getattr(act, "fail_jump_target", 0)
                if fjt and fjt >= pos:
                    act.fail_jump_target = fjt + count
                    adjusted_count += 1

        if adjusted_count > 0:
            self._log(f"🔄 Smart Jump: Auto-adjusted {adjusted_count} jump pointer(s) due to insertion at #{pos}.")

    def _adjust_jumps_on_delete(self, deleted_indices: list):
        """
        Adjusts jump targets when one or more steps are deleted.
        - If a jump target points directly to a deleted step, it flags it as broken (0)
          and records a Safety Alert warning message.
        - If a jump target points to a step after deleted steps, it shifts it down.
        Must be called BEFORE deleting from self.click_actions.
        Returns: (broken_alerts, adjusted_count)
        """
        del_set_1based = set(idx + 1 for idx in deleted_indices)
        broken_alerts = []
        adjusted_count = 0

        # Map deleted 1-based index to its description
        deleted_desc = {}
        for idx in deleted_indices:
            if 0 <= idx < len(self.click_actions):
                desc = self.click_actions[idx].description or f"Step #{idx + 1}"
                deleted_desc[idx + 1] = desc

        for idx, act in enumerate(self.click_actions):
            if idx in deleted_indices:
                continue

            step_desc = act.description or f"Step #{idx + 1}"

            # Check jump_target (only when action uses jump on success)
            if getattr(act, "on_success", "") == "jump":
                jt = getattr(act, "jump_target", 0)
                if jt and jt > 0:
                    if jt in del_set_1based:
                        act.jump_target = 0  # Marked broken
                        target_name = deleted_desc.get(jt, f"Step #{jt}")
                        broken_alerts.append(f"Step #{idx + 1} ({step_desc}): Success Jump was pointing to deleted Step #{jt} ({target_name})")
                    else:
                        shift = sum(1 for d in del_set_1based if d < jt)
                        if shift > 0:
                            act.jump_target = jt - shift
                            adjusted_count += 1

            # Check fail_jump_target (only when action uses jump on failure or timeout jump)
            uses_fail_jump = (getattr(act, "on_failure", "") == "jump" or (
                getattr(act, "on_failure", "") == "wait_retry" and
                getattr(act, "wait_timeout", 0) > 0 and
                getattr(act, "timeout_action", "") == "jump"
            ))
            if uses_fail_jump:
                fjt = getattr(act, "fail_jump_target", 0)
                if fjt and fjt > 0:
                    if fjt in del_set_1based:
                        act.fail_jump_target = 0  # Marked broken
                        target_name = deleted_desc.get(fjt, f"Step #{fjt}")
                        broken_alerts.append(f"Step #{idx + 1} ({step_desc}): Failure/Timeout Jump was pointing to deleted Step #{fjt} ({target_name})")
                    else:
                        shift = sum(1 for d in del_set_1based if d < fjt)
                        if shift > 0:
                            act.fail_jump_target = fjt - shift
                            adjusted_count += 1

        return broken_alerts, adjusted_count

    def _adjust_jumps_on_reorder(self, perm_map: dict):
        """
        Updates jump targets according to a 1-based permutation mapping {old_pos: new_pos}.
        """
        adjusted_count = 0
        for act in self.click_actions:
            if getattr(act, "on_success", "") == "jump":
                jt = getattr(act, "jump_target", 0)
                if jt and jt in perm_map and perm_map[jt] != jt:
                    act.jump_target = perm_map[jt]
                    adjusted_count += 1

            uses_fail_jump = (getattr(act, "on_failure", "") == "jump" or (
                getattr(act, "on_failure", "") == "wait_retry" and
                getattr(act, "wait_timeout", 0) > 0 and
                getattr(act, "timeout_action", "") == "jump"
            ))
            if uses_fail_jump:
                fjt = getattr(act, "fail_jump_target", 0)
                if fjt and fjt in perm_map and perm_map[fjt] != fjt:
                    act.fail_jump_target = perm_map[fjt]
                    adjusted_count += 1

        if adjusted_count > 0:
            self._log(f"🔄 Smart Jump: Auto-adjusted {adjusted_count} jump pointer(s) following step reorder.")

    def _validate_sequence_jumps(self) -> bool:
        """Validates that all jump targets in the sequence point to existing valid steps."""
        total = len(self.click_actions)
        broken = []
        for i, a in enumerate(self.click_actions):
            desc = a.description or f"Step #{i+1}"
            if getattr(a, "on_success", "") == "jump":
                jt = getattr(a, "jump_target", None)
                if jt is None or jt <= 0 or jt > total:
                    broken.append(f"Step #{i+1} ({desc}): Success Jump target #{jt} is invalid (Target was deleted or out of range 1..{total})")
            if getattr(a, "on_failure", "") == "jump":
                fjt = getattr(a, "fail_jump_target", None)
                if fjt is None or fjt <= 0 or fjt > total:
                    broken.append(f"Step #{i+1} ({desc}): Failure Jump target #{fjt} is invalid (Target was deleted or out of range 1..{total})")
            if getattr(a, "timeout_action", "") == "jump" and getattr(a, "wait_timeout", 0) > 0 and getattr(a, "on_failure", "") == "wait_retry":
                to_tgt = getattr(a, "fail_jump_target", None)
                if to_tgt is None or to_tgt <= 0 or to_tgt > total:
                    broken.append(f"Step #{i+1} ({desc}): Timeout Jump target #{to_tgt} is invalid (Target was deleted or out of range 1..{total})")

        if broken:
            err_msg = (
                "❌ Cannot Start Sequence: Broken Jump Target(s) Detected!\n\n"
                + "\n".join(f"• {b}" for b in broken[:6])
            )
            if len(broken) > 6:
                err_msg += f"\n...and {len(broken) - 6} more."
            err_msg += "\n\nPlease edit the flagged step(s) to assign valid jump targets before running."
            messagebox.showerror("Broken Jump Targets", err_msg)
            self._log("❌ Run cancelled: Sequence contains broken jump target(s).")
            return False
        return True

    def _resolve_jump_target(self, target: int, action_index: int, branch_name: str = "Success") -> tuple:
        """
        Safely resolves a 1-based jump target.
        Returns ("jump", target - 1) if valid, or ("next", action_index + 1) with a warning log if invalid.
        """
        raw_actions = getattr(self, "click_actions", None)
        total = 0
        if raw_actions is not None and hasattr(raw_actions, "__len__"):
            try:
                total = len(raw_actions)
            except Exception:
                total = 0
        if not target or target <= 0 or (total > 0 and target > total):
            self._log(f"⚠️ [Step #{action_index + 1}] {branch_name} Jump target #{target} is invalid or was deleted! Continuing to next operation.")
            return ("next", action_index + 1)
        return ("jump", target - 1)

    def _add_click(self):
        def on_save(action):
            self.click_actions.append(action)
            self._refresh_tree(selected_indices=[len(self.click_actions) - 1])
        self._open_action_dialog(save_callback=on_save)

    def _insert_at_position(self):
        """Insert a new operation at a specific position number."""
        dlg = tk.Toplevel(self.root)
        dlg.title("Insert at Position")
        dlg.geometry("280x120")
        dlg.resizable(False, False)
        dlg.grab_set()

        frame = ttk.Frame(dlg, padding=15)
        frame.pack(fill="both", expand=True)

        ttk.Label(
            frame, text="Insert new operation at position #:",
            font=("Arial", 10)
        ).pack(pady=(0, 8))

        pos_var = tk.StringVar(value=str(len(self.click_actions) + 1))
        pos_entry = ttk.Entry(frame, textvariable=pos_var, width=6, justify="center",
                              font=("Arial", 12))
        pos_entry.pack()
        pos_entry.select_range(0, "end")
        pos_entry.focus()

        def on_confirm(event=None):
            try:
                pos = int(pos_var.get())
            except ValueError:
                messagebox.showerror("Error", "Enter a valid number.", parent=dlg)
                return
            # Clamp to valid range
            pos = max(1, min(pos, len(self.click_actions) + 1))
            insert_idx = pos - 1
            dlg.destroy()

            def on_save(action):
                self._adjust_jumps_on_insert(insert_idx, count=1)
                self.click_actions.insert(insert_idx, action)
                self._refresh_tree(selected_indices=[insert_idx])

            self._open_action_dialog(save_callback=on_save)

        pos_entry.bind("<Return>", on_confirm)
        ttk.Button(frame, text="Next →", command=on_confirm).pack(pady=8)

    def _copy_selected(self, event=None):
        """Copy all selected operations to internal clipboard."""
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select", "Select one or more operations to copy.")
            return "break"
        selected_indices = sorted([self.tree.index(item) for item in sel])
        self.clipboard_actions = [copy.deepcopy(self.click_actions[i]) for i in selected_indices]
        self._log(f"📋 Copied {len(self.clipboard_actions)} operation(s) to clipboard")
        return "break"

    def _paste_actions(self, event=None):
        """Paste clipboard operations below the lowest selected row or at end."""
        if not self.clipboard_actions:
            messagebox.showinfo("Empty Clipboard", "Clipboard is empty. Select operation(s) and click 'Copy' first.")
            return "break"

        sel = self.tree.selection()
        if sel:
            selected_indices = sorted([self.tree.index(item) for item in sel])
            insert_at = selected_indices[-1] + 1
        else:
            insert_at = len(self.click_actions)

        count = len(self.clipboard_actions)
        self._adjust_jumps_on_insert(insert_at, count=count)

        new_indices = []
        for i, action in enumerate(self.clipboard_actions):
            clone = copy.deepcopy(action)
            pos = insert_at + i
            self.click_actions.insert(pos, clone)
            new_indices.append(pos)

        self._refresh_tree(selected_indices=new_indices)
        self._log(f"📥 Pasted {len(new_indices)} operation(s) starting at #{insert_at + 1}")
        return "break"

    def _edit_selected(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select", "Select a row to edit.")
            return
        idx = self.tree.index(sel[0])
        action = self.click_actions[idx]

        def on_save(new_action):
            self.click_actions[idx] = new_action
            self._refresh_tree(selected_indices=[idx])

        self._open_action_dialog(action=action, save_callback=on_save)

    def _duplicate_selected(self, event=None):
        """Duplicate all selected operations as a block below the current selection."""
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select", "Select one or more operations to duplicate.")
            return "break"
        selected_indices = sorted([self.tree.index(item) for item in sel])
        insert_at = selected_indices[-1] + 1
        count = len(selected_indices)
        self._adjust_jumps_on_insert(insert_at, count=count)

        new_indices = []
        for i, idx in enumerate(selected_indices):
            clone = copy.deepcopy(self.click_actions[idx])
            clone.description = f"{clone.description} (copy)" if clone.description else "(copy)"
            pos = insert_at + i
            self.click_actions.insert(pos, clone)
            new_indices.append(pos)
        self._refresh_tree(selected_indices=new_indices)
        self._log(f"📋 Duplicated {len(new_indices)} operation(s)")
        return "break"

    def _remove_selected(self, event=None):
        """Remove all selected operations (with confirmation if multiple)."""
        sel = self.tree.selection()
        if not sel:
            return "break"
        selected_indices = sorted([self.tree.index(item) for item in sel], reverse=True)
        count = len(selected_indices)
        if count > 1:
            if not messagebox.askyesno("Confirm Delete", f"Delete {count} selected operations?"):
                return "break"

        # Check and adjust jump targets before deleting
        broken_alerts, adjusted_count = self._adjust_jumps_on_delete(selected_indices)

        for idx in selected_indices:
            del self.click_actions[idx]

        if self.click_actions:
            next_idx = min(selected_indices)
            if next_idx >= len(self.click_actions):
                next_idx = len(self.click_actions) - 1
            self._refresh_tree(selected_indices=[next_idx])
        else:
            self._refresh_tree(selected_indices=[])

        self._log(f"🗑️ Removed {count} operation(s)")
        if adjusted_count > 0:
            self._log(f"🔄 Smart Jump: Auto-adjusted {adjusted_count} jump target(s) after deletion.")

        # Safety Alert if any jump target was broken by the deletion
        if broken_alerts:
            msg = (
                f"⚠️ Safety Alert: {len(broken_alerts)} jump target(s) were deleted!\n\n"
                + "\n".join(f"• {item}" for item in broken_alerts[:8])
            )
            if len(broken_alerts) > 8:
                msg += f"\n...and {len(broken_alerts) - 8} more."
            msg += "\n\nThese jump targets have been marked as ⚠️ [BROKEN]. Please edit these steps to set valid jump targets."
            messagebox.showwarning("⚠️ Jump Target Broken", msg)
            self._log(f"⚠️ Safety Alert: {len(broken_alerts)} jump target(s) marked broken.")

        return "break"

    def _move_up(self, event=None):
        """Move all selected operations up by 1 position as a group."""
        sel = self.tree.selection()
        if not sel:
            return "break"
        selected_indices = sorted([self.tree.index(item) for item in sel])
        if selected_indices[0] == 0:
            return "break"

        # Record pre-move positions
        old_positions = {id(act): i + 1 for i, act in enumerate(self.click_actions)}

        for idx in selected_indices:
            self.click_actions[idx], self.click_actions[idx - 1] = \
                self.click_actions[idx - 1], self.click_actions[idx]

        # Record post-move positions and build permutation map
        perm_map = {old_positions[id(act)]: i + 1 for i, act in enumerate(self.click_actions)}
        self._adjust_jumps_on_reorder(perm_map)

        new_indices = [idx - 1 for idx in selected_indices]
        self._refresh_tree(selected_indices=new_indices)
        return "break"

    def _move_down(self, event=None):
        """Move all selected operations down by 1 position as a group."""
        sel = self.tree.selection()
        if not sel:
            return "break"
        selected_indices = sorted([self.tree.index(item) for item in sel])
        if selected_indices[-1] >= len(self.click_actions) - 1:
            return "break"

        # Record pre-move positions
        old_positions = {id(act): i + 1 for i, act in enumerate(self.click_actions)}

        for idx in reversed(selected_indices):
            self.click_actions[idx], self.click_actions[idx + 1] = \
                self.click_actions[idx + 1], self.click_actions[idx]

        # Record post-move positions and build permutation map
        perm_map = {old_positions[id(act)]: i + 1 for i, act in enumerate(self.click_actions)}
        self._adjust_jumps_on_reorder(perm_map)

        new_indices = [idx + 1 for idx in selected_indices]
        self._refresh_tree(selected_indices=new_indices)
        return "break"

    def _clear_all(self):
        if self.click_actions:
            if messagebox.askyesno("Confirm", "Clear all operations?"):
                self.click_actions.clear()
                self._refresh_tree()

    def _batch_set_column(self):
        """Batch update a specific column across all or selected operations."""
        if not self.click_actions:
            messagebox.showinfo("Empty", "Add some operations first.")
            return

        dlg = tk.Toplevel(self.root)
        dlg.title("⚡ Set Column All")
        dlg.geometry("420x360")
        dlg.resizable(False, False)
        dlg.grab_set()

        frame = ttk.Frame(dlg, padding=15)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Select Column or Action to Change:", font=("Arial", 10, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 6)
        )

        col_options = [
            ("Safety: Remove ALL Checks (-)", "safety_clear", "action", ""),
            ("Safety: Configure Checks (F, B, P, V)", "safety_custom", "safety", ""),
            ("Pixel: Search Radius (±px)", "pixel_radius", int, "5"),
            ("Pixel: Tolerance (±)", "pixel_tolerance", int, "35"),
            ("±Pos (Random pos ±px)", "randomize_pos", int, "50"),
            ("±Time (Random time ±s)", "randomize_time", float, "1.0"),
            ("Next(s) (Seconds to next op)", "delay_to_next", float, "2.0"),
            ("Rep (Repeat count)", "repeat", int, "1"),
            ("Action Type (left/right/double/drag/pinch/zoom_out/read_loot/find_wall_gold/find_wall_elixir/record_info/builder_status/capacity_trigger/hotkey/raid_decision/raid_loot_read/base_scan/read_home_storage/read_code/setting/none)", "click_type", str, "left"),
        ]

        col_names = [opt[0] for opt in col_options]
        selected_col_var = tk.StringVar(value=col_names[0])  # Default to Remove ALL Checks
        col_combo = ttk.Combobox(
            frame, textvariable=selected_col_var, values=col_names, state="readonly", width=34
        )
        col_combo.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 10))

        # Dynamic Value Area
        val_label = ttk.Label(frame, text="Action:", font=("Arial", 10, "bold"))
        val_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 4))

        # Frame for standard numeric/text entry
        entry_frame = ttk.Frame(frame)
        val_var = tk.StringVar(value="")
        val_entry = ttk.Entry(entry_frame, textvariable=val_var, width=15, font=("Arial", 11))
        val_entry.pack(side="left")

        # Frame for safety checkboxes
        safety_frame = ttk.Frame(frame)
        cb_focus = tk.BooleanVar(value=False)
        cb_bounds = tk.BooleanVar(value=False)
        cb_pixel = tk.BooleanVar(value=False)
        cb_verify = tk.BooleanVar(value=False)

        ttk.Checkbutton(safety_frame, text="Focus (F)", variable=cb_focus).grid(row=0, column=0, sticky="w", padx=5, pady=2)
        ttk.Checkbutton(safety_frame, text="Bounds (B)", variable=cb_bounds).grid(row=0, column=1, sticky="w", padx=5, pady=2)
        ttk.Checkbutton(safety_frame, text="Pixel (P)", variable=cb_pixel).grid(row=1, column=0, sticky="w", padx=5, pady=2)
        ttk.Checkbutton(safety_frame, text="Verify (V)", variable=cb_verify).grid(row=1, column=1, sticky="w", padx=5, pady=2)

        # Message label for quick actions
        info_label = ttk.Label(frame, text="", foreground="#555", wraplength=380)

        def update_ui_for_column(event=None):
            chosen = selected_col_var.get()
            entry_frame.grid_forget()
            safety_frame.grid_forget()
            info_label.grid_forget()

            if chosen == "Safety: Remove ALL Checks (-)":
                val_label.config(text="Action:")
                info_label.config(text="⚠️ This will turn OFF Focus (F), Bounds (B), Pixel (P), and Verify (V) checks for all operations (Safety will display as '-').")
                info_label.grid(row=3, column=0, columnspan=2, sticky="w", pady=(0, 10))
            elif chosen == "Safety: Configure Checks (F, B, P, V)":
                val_label.config(text="Select Which Safety Checks to Enable:")
                safety_frame.grid(row=3, column=0, columnspan=2, sticky="w", pady=(0, 10))
            else:
                val_label.config(text="New Value (same for all):")
                for name, _, _, default_val in col_options:
                    if name == chosen:
                        val_var.set(default_val)
                        break
                entry_frame.grid(row=3, column=0, sticky="w", pady=(0, 10))
                val_entry.focus()
                val_entry.select_range(0, "end")

        col_combo.bind("<<ComboboxSelected>>", update_ui_for_column)
        update_ui_for_column()

        # Target scope: All vs Selected
        scope_var = tk.StringVar(value="all")
        selected_count = len(self.tree.selection())

        scope_frame = ttk.Frame(frame)
        scope_frame.grid(row=4, column=0, columnspan=2, sticky="w", pady=(0, 12))

        ttk.Radiobutton(
            scope_frame, text=f"All Operations ({len(self.click_actions)})",
            variable=scope_var, value="all"
        ).pack(side="left", padx=(0, 15))

        if selected_count > 0:
            ttk.Radiobutton(
                scope_frame, text=f"Selected Only ({selected_count})",
                variable=scope_var, value="selected"
            ).pack(side="left")

        def apply_batch():
            chosen_name = selected_col_var.get()
            opt_entry = next((o for o in col_options if o[0] == chosen_name), None)
            if not opt_entry:
                return

            _, attr_name, val_type, _ = opt_entry

            # Targets
            if scope_var.get() == "selected" and self.tree.selection():
                target_indices = [self.tree.index(item) for item in self.tree.selection()]
            else:
                target_indices = list(range(len(self.click_actions)))

            if attr_name == "safety_clear":
                for idx in target_indices:
                    action = self.click_actions[idx]
                    action.check_focus = False
                    action.check_bounds = False
                    action.check_pixel = False
                    action.verify_click = False
                self._refresh_tree()
                self._log(f"🧹 Removed ALL safety checks from {len(target_indices)} operation(s)")
                dlg.destroy()
                return

            elif attr_name == "safety_custom":
                f_val = cb_focus.get()
                b_val = cb_bounds.get()
                p_val = cb_pixel.get()
                v_val = cb_verify.get()
                for idx in target_indices:
                    action = self.click_actions[idx]
                    action.check_focus = f_val
                    action.check_bounds = b_val
                    action.check_pixel = p_val
                    action.verify_click = v_val
                self._refresh_tree()
                self._log(f"🛡️ Updated safety checks on {len(target_indices)} operation(s)")
                dlg.destroy()
                return

            # Normal column values
            raw_val = val_var.get().strip()
            try:
                if val_type == int:
                    new_val = int(raw_val)
                    if new_val < 0:
                        raise ValueError("Value cannot be negative")
                elif val_type == float:
                    new_val = float(raw_val)
                    if new_val < 0:
                        raise ValueError("Value cannot be negative")
                else:
                    new_val = raw_val.lower()
                    valid_types = [
                        "left", "right", "double", "drag", "pinch", "record", "zoom_out", "read_loot",
                        "find_wall_gold", "find_wall_elixir", "upgrade_priority_building", "upgrade_priority_troop", "upgrade_priority_pet",
                        "upgrade a specific building", "record_info", "builder_status", "capacity_trigger", "hotkey",
                        "raid_decision", "raid_loot_read", "base_scan", "read_home_storage", "read_code", "setting", "none"
                    ]
                    if new_val not in valid_types:
                        raise ValueError(f"Action type must be one of: {', '.join(valid_types)}")
            except ValueError as e:
                messagebox.showerror("Invalid Value", f"Please enter a valid value:\n{e}", parent=dlg)
                return

            for idx in target_indices:
                setattr(self.click_actions[idx], attr_name, new_val)

            self._refresh_tree()
            self._log(f"⚡ Batch set '{chosen_name}' to '{new_val}' across {len(target_indices)} op(s)")
            dlg.destroy()

        val_entry.bind("<Return>", lambda e: apply_batch())
        ttk.Button(frame, text="✅ Apply to All", command=apply_batch).grid(
            row=5, column=0, columnspan=2, pady=5
        )

    # ═══════════════════════════════════════════════════════════════════
    #  SAVE / LOAD
    # ═══════════════════════════════════════════════════════════════════

    def _save_sequence(self):
        seq_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sequences")
        os.makedirs(seq_dir, exist_ok=True)
        path = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON files", "*.json")],
            initialdir=seq_dir
        )
        if path:
            # Capture current BlueStacks window if not already saved (CoC modes only)
            if getattr(self, "village_mode", "home") != "common":
                if self.baseline_window_rect is None:
                    bs_rect = get_bluestacks_rect()
                    if bs_rect:
                        self.baseline_window_rect = {
                            "x": bs_rect[0], "y": bs_rect[1],
                            "w": bs_rect[2], "h": bs_rect[3]
                        }
            else:
                self.baseline_window_rect = None

            data = {
                "village_mode": getattr(self, "village_mode", "home"),
                "loop_mode": self.loop_mode_var.get(),
                "loop_count": self.loop_count_var.get(),
                "duration_minutes": self.duration_var.get(),
                "baseline_window_rect": self.baseline_window_rect,
                "settings": {
                    "human_mode": self.human_mode_var.get(),
                    "speed": self.speed_var.get(),
                    "overshoot": self.overshoot_var.get(),
                    "countdown": self.countdown_var.get(),
                    "beep": self.beep_var.get(),
                    "emergency_watchdog": self.emergency_watchdog_var.get(),
                    "watchdog_timeout": self.watchdog_timeout_var.get(),
                    "auto_track_loot": self.auto_track_loot_var.get() if hasattr(self, "auto_track_loot_var") else True,
                    "auto_wall_dump": self.auto_wall_dump_var.get() if hasattr(self, "auto_wall_dump_var") else False,
                    "wall_dump_gold": self.wall_dump_gold_var.get() if hasattr(self, "wall_dump_gold_var") else "3800000",
                    "wall_dump_elixir": self.wall_dump_elixir_var.get() if hasattr(self, "wall_dump_elixir_var") else "3800000",
                    "wall_dump_dry_run": self.wall_dump_dry_run_var.get() if hasattr(self, "wall_dump_dry_run_var") else False,
                },
                "actions": [a.to_dict() for a in self.click_actions],
            }
            with open(path, "w") as f:
                json.dump(data, f, indent=2)
            self._log(f"💾 Saved {len(self.click_actions)} ops to {os.path.basename(path)}")

    def load_sequence_file(self, path: str) -> bool:
        """Loads sequence from JSON file path into autoclicker state with thread-safe UI updates."""
        if not path or not os.path.isfile(path):
            self._log(f"❌ Sequence file not found: {path}")
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)

            def _apply():
                # Detect and restore village mode
                v_mode = data.get("village_mode")
                if not v_mode:
                    fname = os.path.basename(path).lower()
                    has_s2 = any("stage 2" in (a.get("description") or "").lower() or "stage2" in (a.get("description") or "").lower() for a in data.get("actions", []))
                    if has_s2 or "bb" in fname or "builder" in fname:
                        v_mode = "builder"
                    elif "common" in fname or "daily" in fname or "work" in fname:
                        v_mode = "common"
                    elif "hv" in fname or "home" in fname:
                        v_mode = "home"
                    else:
                        v_mode = "home"
                self.set_village_mode(v_mode)

                self.loop_mode_var.set(data.get("loop_mode", "infinite"))
                self.loop_count_var.set(data.get("loop_count", "5"))
                self.duration_var.set(data.get("duration_minutes", "30"))

                settings = data.get("settings", {})
                self.human_mode_var.set(settings.get("human_mode", True))
                self.speed_var.set(settings.get("speed", "1.0"))
                self.overshoot_var.set(settings.get("overshoot", "30"))
                self.countdown_var.set(settings.get("countdown", "3"))
                self.beep_var.set(settings.get("beep", True))
                self.emergency_watchdog_var.set(settings.get("emergency_watchdog", True))
                self.watchdog_timeout_var.set(settings.get("watchdog_timeout", "5"))

                if hasattr(self, "auto_track_loot_var") and "auto_track_loot" in settings:
                    self.auto_track_loot_var.set(settings["auto_track_loot"])
                if hasattr(self, "auto_wall_dump_var") and "auto_wall_dump" in settings:
                    self.auto_wall_dump_var.set(settings["auto_wall_dump"])
                if hasattr(self, "wall_dump_gold_var") and "wall_dump_gold" in settings:
                    self.wall_dump_gold_var.set(str(settings["wall_dump_gold"]))
                if hasattr(self, "wall_dump_elixir_var") and "wall_dump_elixir" in settings:
                    self.wall_dump_elixir_var.set(str(settings["wall_dump_elixir"]))
                if hasattr(self, "wall_dump_dry_run_var") and "wall_dump_dry_run" in settings:
                    self.wall_dump_dry_run_var.set(settings["wall_dump_dry_run"])

                self.baseline_window_rect = data.get("baseline_window_rect", None)
                self.click_actions = [ClickAction.from_dict(d) for d in data.get("actions", [])]
                self._refresh_tree()
                self._log(f"📂 Loaded {len(self.click_actions)} ops from {os.path.basename(path)}")

                if hasattr(self, "telegram_bot") and self.telegram_bot:
                    self.telegram_bot.active_sequence_name = os.path.basename(path)

                # Check if BlueStacks window has moved compared to saved baseline
                if self.baseline_window_rect and hasattr(self, "root"):
                    self.root.after(300, lambda: self._open_window_align_dialog(auto_check=True))

            if threading.current_thread() is threading.main_thread():
                _apply()
            else:
                self.root.after(0, _apply)
            return True
        except Exception as e:
            self._log(f"❌ Failed to load sequence: {e}")
            return False

    def _load_sequence(self):
        seq_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sequences")
        os.makedirs(seq_dir, exist_ok=True)
        path = filedialog.askopenfilename(
            filetypes=[("JSON files", "*.json")],
            initialdir=seq_dir
        )
        if path:
            self.load_sequence_file(path)

    def _open_flow_visualizer(self):
        """Launches the 2D/3D Diagram Flow Visualizer, Simulator & Security Bot in browser."""
        self._log("🗺️ Opening Sequence Flow Studio & Security Bot...")
        def _launch():
            try:
                import subprocess, webbrowser
                if hasattr(self, "visualizer_proc") and self.visualizer_proc and self.visualizer_proc.poll() is None:
                    webbrowser.open("http://localhost:8000")
                    return
                vis_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flow_visualizer.py")
                self.visualizer_proc = subprocess.Popen([sys.executable, vis_script])
            except Exception as e:
                self._log(f"⚠️ Failed to launch Flow Visualizer: {e}")
        threading.Thread(target=_launch, daemon=True).start()

    def _open_window_align_dialog(self, auto_check=False):
        """Detect BlueStacks window, compare with baseline, and adjust or snap."""
        curr_rect = get_bluestacks_rect()
        if not curr_rect:
            if not auto_check:
                messagebox.showwarning(
                    "Window Align",
                    "BlueStacks window not detected.\nPlease make sure BlueStacks is running and visible."
                )
            return

        curr_x, curr_y, curr_w, curr_h = curr_rect

        # If no baseline is recorded yet, prompt to save current window
        if not self.baseline_window_rect:
            if auto_check:
                self.baseline_window_rect = {"x": curr_x, "y": curr_y, "w": curr_w, "h": curr_h}
                return
            if messagebox.askyesno(
                "Save Window Baseline",
                f"BlueStacks window detected at:\n"
                f"• Position: ({curr_x}, {curr_y})\n"
                f"• Size: {curr_w} x {curr_h}\n\n"
                f"Would you like to save this as the baseline window position for your clicks?"
            ):
                self.baseline_window_rect = {"x": curr_x, "y": curr_y, "w": curr_w, "h": curr_h}
                self._log(f"🪟 Saved BlueStacks baseline: ({curr_x}, {curr_y}) {curr_w}x{curr_h}")
            return

        base = self.baseline_window_rect
        base_x, base_y = base["x"], base["y"]
        base_w, base_h = base.get("w", curr_w), base.get("h", curr_h)

        dx = curr_x - base_x
        dy = curr_y - base_y
        dw = curr_w - base_w
        dh = curr_h - base_h

        if abs(dx) < 5 and abs(dy) < 5 and abs(dw) < 10 and abs(dh) < 10:
            if not auto_check:
                messagebox.showinfo(
                    "Window Align",
                    f"✅ BlueStacks window matches the saved position and size perfectly!\n\n"
                    f"Position: ({curr_x}, {curr_y})\n"
                    f"Size: {curr_w} x {curr_h}"
                )
            return

        # Position or size changed — open alignment modal!
        dlg = tk.Toplevel(self.root)
        dlg.title("🪟 BlueStacks Window Align & Calibrate")
        dlg.geometry("480x370")
        dlg.resizable(False, False)
        dlg.grab_set()

        frame = ttk.Frame(dlg, padding=15)
        frame.pack(fill="both", expand=True)

        ttk.Label(
            frame, text="⚠️ BlueStacks Window Position Changed!",
            font=("Arial", 11, "bold"), foreground="#d9534f"
        ).pack(anchor="w", pady=(0, 6))

        info_text = (
            f"Saved Position:  X={base_x}, Y={base_y}  ({base_w}x{base_h})\n"
            f"Current Position: X={curr_x}, Y={curr_y}  ({curr_w}x{curr_h})\n"
            f"Difference:      Shift: ΔX={dx:+d}px, ΔY={dy:+d}px"
        )
        if dw != 0 or dh != 0:
            info_text += f", ΔW={dw:+d}px, ΔH={dh:+d}px"

        ttk.Label(frame, text=info_text, font=("Consolas", 10), justify="left").pack(anchor="w", pady=(0, 15))

        ttk.Label(frame, text="Choose how to align:", font=("Arial", 10, "bold")).pack(anchor="w", pady=(0, 8))

        def do_auto_shift():
            scale_x = curr_w / base_w if base_w > 0 else 1.0
            scale_y = curr_h / base_h if base_h > 0 else 1.0
            for action in self.click_actions:
                rel_x = action.x - base_x
                rel_y = action.y - base_y
                action.x = int(curr_x + rel_x * scale_x)
                action.y = int(curr_y + rel_y * scale_y)

                if getattr(action, "drag_to_x", 0) or getattr(action, "drag_to_y", 0):
                    rel_dx = action.drag_to_x - base_x
                    rel_dy = action.drag_to_y - base_y
                    action.drag_to_x = int(curr_x + rel_dx * scale_x)
                    action.drag_to_y = int(curr_y + rel_dy * scale_y)

                if getattr(action, "pixel2_x", 0) or getattr(action, "pixel2_y", 0):
                    rel_p2x = action.pixel2_x - base_x
                    rel_p2y = action.pixel2_y - base_y
                    action.pixel2_x = int(curr_x + rel_p2x * scale_x)
                    action.pixel2_y = int(curr_y + rel_p2y * scale_y)

                if getattr(action, "recorded_events", None):
                    from gesture_recorder import shift_recorded_events
                    action.recorded_events = shift_recorded_events(
                        action.recorded_events,
                        base_x=base_x, base_y=base_y,
                        curr_x=curr_x, curr_y=curr_y,
                        scale_x=scale_x, scale_y=scale_y
                    )
            self.baseline_window_rect = {"x": curr_x, "y": curr_y, "w": curr_w, "h": curr_h}
            self._refresh_tree()
            self._log(f"🪟 Auto-adjusted all {len(self.click_actions)} clicks by ({dx:+d}, {dy:+d} px)")
            messagebox.showinfo(
                "Success",
                f"All {len(self.click_actions)} click positions were shifted by ({dx:+d}, {dy:+d}) px to match the new BlueStacks location!",
                parent=dlg
            )
            dlg.destroy()

        def do_snap_window():
            hwnd = find_bluestacks_window()
            if hwnd:
                success = move_window_to(hwnd, base_x, base_y, base_w, base_h)
                if success:
                    self._log(f"🪟 Snapped BlueStacks window back to ({base_x}, {base_y}) {base_w}x{base_h}")
                    messagebox.showinfo("Success", "BlueStacks window moved back to saved position!", parent=dlg)
                    dlg.destroy()
                    return
            messagebox.showerror("Error", "Could not move BlueStacks window.", parent=dlg)

        def do_update_baseline():
            self.baseline_window_rect = {"x": curr_x, "y": curr_y, "w": curr_w, "h": curr_h}
            self._log(f"📸 Baseline updated to ({curr_x}, {curr_y}) {curr_w}x{curr_h} (clicks unchanged)")
            dlg.destroy()

        ttk.Button(
            frame, text=f"🎯 Auto-Shift All Clicks ({dx:+d}, {dy:+d} px)",
            command=do_auto_shift
        ).pack(fill="x", pady=4)

        ttk.Button(
            frame, text=f"🪟 Move BlueStacks Window Back to ({base_x}, {base_y})",
            command=do_snap_window
        ).pack(fill="x", pady=4)

        ttk.Button(
            frame, text="📸 Set Current Window as New Base (Keep Clicks As-Is)",
            command=do_update_baseline
        ).pack(fill="x", pady=4)

        ttk.Button(frame, text="Cancel / Keep As-Is", command=dlg.destroy).pack(fill="x", pady=(10, 0))

    # ═══════════════════════════════════════════════════════════════════
    #  LIVE LOOT & FARM ANALYTICS (PiP HUD & EMBEDDED DASHBOARD)
    # ═══════════════════════════════════════════════════════════════════

    def _build_loot_analytics_panel(self):
        """Builds the embedded Live Loot & Farm Analytics dashboard panel."""
        self.loot_panel = ttk.LabelFrame(
            self.root, text="📊 Live Loot & Farm Analytics", padding=6
        )
        self.loot_panel.pack(fill="x", padx=5, pady=(2, 4))

        # ── 3 Main Metric Cards ──
        cards_frame = ttk.Frame(self.loot_panel)
        cards_frame.pack(fill="x", expand=True)

        # Card 1: Gold
        gold_box = tk.LabelFrame(
            cards_frame, text="🪙 Gold Tracker", font=("Segoe UI", 9, "bold"),
            bg="#25241e", fg="#ffd700", bd=1, padx=8, pady=4
        )
        gold_box.pack(side="left", fill="both", expand=True, padx=(0, 4))

        self.lbl_panel_gold_gain = tk.Label(
            gold_box, text="+0 Gold", font=("Consolas", 13, "bold"),
            bg="#25241e", fg="#3fb950"
        )
        self.lbl_panel_gold_gain.pack(anchor="w")

        self.lbl_panel_gold_details = tk.Label(
            gold_box, text="Start: --  |  Current: --", font=("Segoe UI", 8),
            bg="#25241e", fg="#cccccc"
        )
        self.lbl_panel_gold_details.pack(anchor="w")

        self.lbl_panel_gold_rate = tk.Label(
            gold_box, text="⚡ Speed: 0 Gold/hr", font=("Segoe UI", 8, "bold"),
            bg="#25241e", fg="#ffd700"
        )
        self.lbl_panel_gold_rate.pack(anchor="w")

        # Card 2: Elixir
        elixir_box = tk.LabelFrame(
            cards_frame, text="🧪 Elixir Tracker", font=("Segoe UI", 9, "bold"),
            bg="#251e2b", fg="#e040fb", bd=1, padx=8, pady=4
        )
        elixir_box.pack(side="left", fill="both", expand=True, padx=4)

        self.lbl_panel_elixir_gain = tk.Label(
            elixir_box, text="+0 Elixir", font=("Consolas", 13, "bold"),
            bg="#251e2b", fg="#e040fb"
        )
        self.lbl_panel_elixir_gain.pack(anchor="w")

        self.lbl_panel_elixir_details = tk.Label(
            elixir_box, text="Start: --  |  Current: --", font=("Segoe UI", 8),
            bg="#251e2b", fg="#cccccc"
        )
        self.lbl_panel_elixir_details.pack(anchor="w")

        self.lbl_panel_elixir_rate = tk.Label(
            elixir_box, text="⚡ Speed: 0 Elixir/hr", font=("Segoe UI", 8, "bold"),
            bg="#251e2b", fg="#e040fb"
        )
        self.lbl_panel_elixir_rate.pack(anchor="w")

        # Card 2.5: Dark Elixir (Home Village)
        self.dark_box = tk.LabelFrame(
            cards_frame, text="💧 Dark Elixir", font=("Segoe UI", 9, "bold"),
            bg="#182026", fg="#00ffff", bd=1, padx=8, pady=4
        )
        self.lbl_panel_dark_gain = tk.Label(
            self.dark_box, text="+0 Dark", font=("Consolas", 13, "bold"),
            bg="#182026", fg="#00ffff"
        )
        self.lbl_panel_dark_gain.pack(anchor="w")

        self.lbl_panel_dark_details = tk.Label(
            self.dark_box, text="Start: --  |  Current: --", font=("Segoe UI", 8),
            bg="#182026", fg="#cccccc"
        )
        self.lbl_panel_dark_details.pack(anchor="w")

        self.lbl_panel_dark_rate = tk.Label(
            self.dark_box, text="⚡ Speed: 0 Dark/hr", font=("Segoe UI", 8, "bold"),
            bg="#182026", fg="#00ffff"
        )
        self.lbl_panel_dark_rate.pack(anchor="w")
        if getattr(self, "village_mode", "home") == "home":
            self.dark_box.pack(side="left", fill="both", expand=True, padx=4)

        # Card 3: Session & Speed
        self.sess_box = tk.LabelFrame(
            cards_frame, text="⚡ Total Farm Speed", font=("Segoe UI", 9, "bold"),
            bg="#18232c", fg="#00e5ff", bd=1, padx=8, pady=4
        )
        self.sess_box.pack(side="left", fill="both", expand=True, padx=(4, 0))

        self.lbl_panel_total_speed = tk.Label(
            self.sess_box, text="0 Loot / hr", font=("Consolas", 13, "bold"),
            bg="#18232c", fg="#00e5ff"
        )
        self.lbl_panel_total_speed.pack(anchor="w")

        self.lbl_panel_time_runs = tk.Label(
            self.sess_box, text="⏱ Time: 00h 00m 00s  •  🔁 0 Attacks", font=("Segoe UI", 8),
            bg="#18232c", fg="#cccccc"
        )
        self.lbl_panel_time_runs.pack(anchor="w")

        self.lbl_panel_total_gain = tk.Label(
            self.sess_box, text="Total Gained: +0 Loot", font=("Segoe UI", 8, "bold"),
            bg="#18232c", fg="#58a6ff"
        )
        self.lbl_panel_total_gain.pack(anchor="w")

        # ── Action Buttons Row ──
        actions_row = ttk.Frame(self.loot_panel)
        actions_row.pack(fill="x", pady=(5, 0))

        ttk.Button(
            actions_row, text="📊 Floating HUD (PiP)", command=self._toggle_floating_hud
        ).pack(side="left", padx=2)

        ttk.Button(
            actions_row, text="🔍 Test Read Screen", command=self._test_read_resources_now
        ).pack(side="left", padx=2)

        ttk.Button(
            actions_row, text="⚙️ Calibrate Area", command=self._open_resource_calibration_dialog
        ).pack(side="left", padx=2)

        ttk.Button(
            actions_row, text="🔄 Reset Stats", command=self._reset_loot_stats
        ).pack(side="left", padx=2)

        ttk.Checkbutton(
            actions_row, text="Auto-track each attack/loop", variable=self.auto_track_loot_var
        ).pack(side="right", padx=5)

        # ── Auto Wall Dump (Trial Feature) Row ──
        wall_dump_row = tk.LabelFrame(
            self.loot_panel, text="🧱 Auto Wall Dump (Trial Feature)", font=("Segoe UI", 8, "bold"),
            fg="#ffcf44", bg="#14171f", padx=6, pady=4
        )
        wall_dump_row.pack(fill="x", pady=(4, 0))

        ttk.Checkbutton(
            wall_dump_row, text="Enable Auto Dump", variable=self.auto_wall_dump_var
        ).pack(side="left", padx=4)

        tk.Label(wall_dump_row, text="🪙 Gold ≥", fg="#ffcf44", bg="#14171f", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(8, 2))
        ttk.Entry(wall_dump_row, textvariable=self.wall_dump_gold_var, width=9).pack(side="left")

        tk.Label(wall_dump_row, text="🧪 Elixir ≥", fg="#e040fb", bg="#14171f", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(8, 2))
        ttk.Entry(wall_dump_row, textvariable=self.wall_dump_elixir_var, width=9).pack(side="left")

        ttk.Checkbutton(
            wall_dump_row, text="🛡️ Dry-Run", variable=self.wall_dump_dry_run_var
        ).pack(side="left", padx=8)

        ttk.Button(
            wall_dump_row, text="🚀 Test Dump Now", command=self._test_wall_dump_manual
        ).pack(side="right", padx=4)

    def _test_wall_dump_manual(self):
        """Allows user to manually trigger the wall dumper routine directly from autoclicker UI."""
        if hasattr(self, "clicker_thread") and self.clicker_thread and self.clicker_thread.is_alive():
            messagebox.showwarning(
                "Clicker Running",
                "Please pause or stop the main clicker sequence before running a manual wall dump."
            )
            return

        self.is_running = True
        self.stop_event.clear()
        if hasattr(self, "wall_dumper"):
            self.wall_dumper.reset_stop()
        self.stop_btn.config(state="normal")
        self.start_btn.config(state="disabled")
        if hasattr(self, "start_sel_btn"):
            self.start_sel_btn.config(state="disabled")
        self.pause_btn.config(state="disabled")
        self.status_label.config(text="🧪 TEST MODE", foreground="orange")

        def _worker():
            try:
                self._log("🧱 [MANUAL TEST] Starting Automated Wall Dump Routine...")
                dry_run = self.wall_dump_dry_run_var.get()
                self.wall_dumper.run_full_wall_dump(mode="Both", dry_run=dry_run, max_passes=1)
            except Exception as e:
                self._log(f"❌ Error during manual wall dump: {e}")
            finally:
                self.root.after(0, self._set_stopped)

        self.clicker_thread = threading.Thread(target=_worker, daemon=True)
        self.clicker_thread.start()

    def _watchdog_worker(self):
        """
        Background Emergency Watchdog Thread:
        Monitors bot activity continuously. If the bot makes no forward progress
        for more than 5 minutes (configurable), it executes an emergency clean
        game restart and signals the clicker loop to re-synchronize from Step 1.
        """
        while not self.stop_event.is_set():
            time.sleep(2.0)
            if not getattr(self, "emergency_watchdog_var", None) or not self.emergency_watchdog_var.get():
                continue
            if not self.is_running:
                continue
            if not self.pause_event.is_set():
                # User paused the clicker — don't count paused time
                self.last_progress_time = time.time()
                continue
            if not hasattr(self, "last_progress_time") or self.last_progress_time is None:
                self.last_progress_time = time.time()
                continue

            try:
                max_stuck = float(self.watchdog_timeout_var.get()) * 60.0
            except Exception:
                max_stuck = 300.0

            stuck_sec = time.time() - self.last_progress_time
            if stuck_sec >= max_stuck and self.is_running:
                if getattr(self, "village_mode", "home") == "common":
                    self._log(f"⚠️ [WATCHDOG] Sequence idle for {stuck_sec/60:.1f} minutes.")
                    self.last_progress_time = time.time()
                    continue
                self._log(f"🚨 [EMERGENCY WATCHDOG] Bot detected STUCK for {stuck_sec/60:.1f} minutes straight without progress!")
                self._log("🔄 Initiating Emergency Clean Game Restart & Loop Re-sync...")
                self.emergency_restart_requested = True
                if hasattr(self, "wall_dumper"):
                    self.wall_dumper.request_stop()
                    self.wall_dumper.reset_stop()
                    self.wall_dumper.clean_game_restart()
                self.last_progress_time = time.time()

    def find_cheapest_wall_gold(self, select: bool = True, auto_open: bool = False, scroll: bool = True):
        """
        Finds the least cost wall tier in the Builder Menu for Gold dumping.
        :param select: If True, selects the wall on the village map.
        :param auto_open: If True, auto opens menu. If False (default), assumes menu is already open.
        :param scroll: If True (default), scrolls list down to reveal all wall tiers.
        :return: Wall dict if found, else None.
        """
        if hasattr(self, "wall_dumper"):
            self.wall_dumper.village_mode = getattr(self, "village_mode", "home")
            return self.wall_dumper.find_cheapest_wall_gold(select=select, auto_open=auto_open, scroll=scroll)
        return None

    def find_cheapest_wall_elixir(self, min_cost: int = 400000, select: bool = True, auto_open: bool = False, scroll: bool = True):
        """
        Finds the least cost wall tier in the Builder Menu that supports Elixir upgrades.
        - Home Village: Level 5+ (costs >= 20,000) up to Level 19 for TH18.
        - Builder Base: Level 7+ (costs >= 400,000).
        :param min_cost: Minimum cost required for Elixir (default 400,000, or 20,000 for Home Village).
        :param select: If True, selects the wall.
        :param auto_open: If True, auto opens menu. If False (default), assumes menu is already open.
        :param scroll: If True (default), scrolls list down to reveal all wall tiers.
        :return: Wall dict if confirmed, else None.
        """
        if hasattr(self, "wall_dumper"):
            self.wall_dumper.village_mode = getattr(self, "village_mode", "home")
            min_c = min_cost if min_cost != 400000 else (20000 if getattr(self, "village_mode", "home") == "home" else 400000)
            return self.wall_dumper.find_cheapest_wall_elixir(min_cost=min_c, select=select, auto_open=auto_open, scroll=scroll)
        return None

    def record_info(self, box: tuple = None, max_scrolls: int = 40, village: str = None) -> list:
        """
        Scans and records all available written info cards from the specified screen box
        (or Builder Menu if box is None). Uses small, slow, steady scrolls up to max_scrolls times.
        Optimized for Home Village and Builder Base.
        Read-only: does not click upgrade or select anything.
        Returns the collected list of card dictionaries:
        [{'name': '...', 'subtitle': '...', 'cost': 1234, 'resource': 'Gold'|'Builder Gold', 'time': '8d'}, ...]
        """
        if hasattr(self, "builder_scanner") and self.builder_scanner is not None:
            scanner = self.builder_scanner
        else:
            from builder_vision import BuilderVisionScanner
            scanner = BuilderVisionScanner()
            self.builder_scanner = scanner

        cards = scanner.record_info_cards(box=box, max_scrolls=max_scrolls, village=village)
        self.last_recorded_info = cards
        return cards

    def get_builder_status(self, box: tuple = None, village: str = None) -> list:
        """
        Scans active ongoing building upgrades in the user-specified box
        (or automatically opens and scans the builder banner if box is None).
        Optimized for Home Village (up to 6 builders + Apprentice) and Builder Base (up to 2 builders).
        Returns list of active builder rows:
        [{'building': '...', 'time_remaining': '...', 'has_apprentice': True/False, 'village': '...'}, ...]
        """
        if hasattr(self, "builder_scanner") and self.builder_scanner is not None:
            scanner = self.builder_scanner
        else:
            from builder_vision import BuilderVisionScanner
            scanner = BuilderVisionScanner()
            self.builder_scanner = scanner

        rows = scanner.get_builder_status(box=box, close_banner=(box is None), village=village)
        self.last_builder_status = rows
        return rows

    def upgrade_specific_building(self, target_building: str, box: tuple = None, max_scrolls: int = 40, village: str = None) -> dict:
        """
        Locates a specific building in the user-specified screen box or Builder Menu,
        selects that exact building on the village map, and confirms its upgrade.
        """
        if hasattr(self, "builder_scanner") and self.builder_scanner is not None:
            scanner = self.builder_scanner
        else:
            from builder_vision import BuilderVisionScanner
            scanner = BuilderVisionScanner(logger=self._log)
            self.builder_scanner = scanner

        return scanner.scroll_to_and_select_building(
            target_building_name=target_building,
            box=box,
            max_scrolls=max_scrolls,
            village=village,
            confirm_upgrade=True
        )

    def read_code_from_screen_box(self, box: tuple) -> dict:
        """
        Captures the screen box (x1, y1, x2, y2), extracts the numerical code from
        text messages (e.g. 'code: 123456', 'OTP: 839201'), and copies it to the clipboard.
        """
        from code_reader import read_code_from_box
        return read_code_from_box(box)

    def find_setting_element(self, query: str = "720P | Smart Ratio | 5s", box: tuple = None, strategy: str = "auto", click_target: str = "center") -> dict:
        """
        Locates the described setting box/pill/element on screen or DOM
        using OCR text matching, visual template matching, or DOM accessibility.
        Returns dict with keys: 'found', 'box', 'click_x', 'click_y', 'strategy_used', 'confidence', etc.
        """
        from setting_finder import find_and_locate_setting_box
        return find_and_locate_setting_box(query, search_box=box, strategy=strategy, click_target=click_target)

    def pinch_zoom(self, direction: str = "zoom_out", method: str = "auto", cx: int = None, cy: int = None, span: int = 300, duration_sec: float = 0.35, repeat: int = 1, f1: tuple = None, f2: tuple = None, box: tuple = None) -> dict:
        """
        Executes two-finger pinch (zoom out / clamp) or outward motion (zoom in / spread).
        Supports explicit finger points (f1, f2) or describe box (box).
        """
        from pinch_engine import perform_pinch_zoom
        return perform_pinch_zoom(direction=direction, method=method, cx=cx, cy=cy, span=span, f1=f1, f2=f2, box=box, duration_sec=duration_sec, repeat=repeat, logger_fn=self._log)

    def replay_gesture(self, events: list, speed: float = 1.0, repeat: int = 1, offset_x: int = 0, offset_y: int = 0) -> dict:
        """
        Replays a recorded list of exact screen movements, clicks, drags, scrolls, and keystrokes.
        """
        from gesture_recorder import replay_recorded_events
        return replay_recorded_events(
            events=events,
            speed=speed,
            repeat=repeat,
            offset_x=offset_x,
            offset_y=offset_y,
            stop_event=getattr(self, "stop_event", None),
            pause_event=getattr(self, "pause_event", None),
            logger_fn=self._log
        )

    def run_standalone_sequence(self, path: str) -> bool:
        """Executes the given sequence file from disk with 100% fidelity to the AutoClicker engine.
        Includes window focus, auto-alignment of coordinates, full pixel verification, and branching."""
        if not path or not os.path.isfile(path):
            self._log(f"❌ Sequence file not found: {path}")
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            actions = [ClickAction.from_dict(d) for d in data.get("actions", [])]
            if not actions:
                self._log(f"⚠️ Sequence file {os.path.basename(path)} has no actions.")
                return False

            # Restore sequence village mode early
            v_mode = data.get("village_mode")
            if not v_mode:
                fname = os.path.basename(path).lower()
                if "bb" in fname or "builder" in fname:
                    v_mode = "builder"
                elif "common" in fname or "daily" in fname or "work" in fname:
                    v_mode = "common"
                else:
                    v_mode = getattr(self, "village_mode", "home")
            if hasattr(self, "set_village_mode"):
                self.set_village_mode(v_mode)
            self.village_mode = v_mode

            is_common = (v_mode in ("common", "daily", "desktop", "general", "work") or getattr(self, "village_mode", "home") == "common")

            if not is_common:
                # 1. Bring BlueStacks to the foreground
                try:
                    from anomaly_detector import focus_bluestacks_window, get_bluestacks_rect
                    focus_bluestacks_window()
                    time.sleep(0.3)
                except Exception:
                    pass

                # 2. Align / scale coordinates if BlueStacks window is shifted from baseline
                base = data.get("baseline_window_rect")
                if base:
                    self.baseline_window_rect = base
                    try:
                        curr = get_bluestacks_rect()
                        if curr:
                            curr_x, curr_y, curr_w, curr_h = curr
                            base_x, base_y = base.get("x", curr_x), base.get("y", curr_y)
                            base_w, base_h = base.get("w", curr_w), base.get("h", curr_h)
                            dx = curr_x - base_x
                            dy = curr_y - base_y
                            if abs(dx) > 3 or abs(dy) > 3 or abs(curr_w - base_w) > 5 or abs(curr_h - base_h) > 5:
                                scale_x = curr_w / float(base_w) if base_w > 0 else 1.0
                                scale_y = curr_h / float(base_h) if base_h > 0 else 1.0
                                for action in actions:
                                    is_dummy_coord = (action.x == 0 and action.y == 0) or getattr(action, "click_type", "") in ("hotkey", "capacity_trigger")
                                    if not is_dummy_coord:
                                        rel_x = action.x - base_x
                                        rel_y = action.y - base_y
                                        action.x = int(curr_x + rel_x * scale_x)
                                        action.y = int(curr_y + rel_y * scale_y)
                                    if getattr(action, "drag_to_x", 0) or getattr(action, "drag_to_y", 0):
                                        rel_dx = action.drag_to_x - base_x
                                        rel_dy = action.drag_to_y - base_y
                                        action.drag_to_x = int(curr_x + rel_dx * scale_x)
                                        action.drag_to_y = int(curr_y + rel_dy * scale_y)
                                    if getattr(action, "pixel2_x", 0) or getattr(action, "pixel2_y", 0):
                                        rel_p2x = action.pixel2_x - base_x
                                        rel_p2y = action.pixel2_y - base_y
                                        action.pixel2_x = int(curr_x + rel_p2x * scale_x)
                                        action.pixel2_y = int(curr_y + rel_p2y * scale_y)
                                    if getattr(action, "recorded_events", None):
                                        from gesture_recorder import shift_recorded_events
                                        action.recorded_events = shift_recorded_events(
                                            action.recorded_events,
                                            base_x=base_x, base_y=base_y,
                                            curr_x=curr_x, curr_y=curr_y,
                                            scale_x=scale_x, scale_y=scale_y
                                        )
                                self._log(f"🪟 Auto-adjusted {len(actions)} sequence clicks by ({dx:+d}, {dy:+d} px) to match live BlueStacks position.")
                    except Exception as align_err:
                        self._log(f"⚠️ Window alignment notice: {align_err}")
            else:
                self._log("🌐 [Common Work] Daily life automation active: BlueStacks focus enforcement and window scaling bypassed.")

            settings = data.get("settings", {})
            if hasattr(self, "human_mode_var"):
                self.human_mode_var.set(settings.get("human_mode", True))
            if hasattr(self, "speed_var"):
                self.speed_var.set(settings.get("speed", "1.0"))
            if hasattr(self, "overshoot_var"):
                self.overshoot_var.set(settings.get("overshoot", "30"))
            if hasattr(self, "_read_settings"):
                self._read_settings()

            self.stop_event.clear()
            self.pause_event.set()
            self.is_running = True

            self._log(f"▶️ Executing sequence '{os.path.basename(path)}' ({len(actions)} actions with full pixel matching)...")
            saved_actions = self.click_actions
            saved_index = getattr(self, "current_step_index", 0)
            try:
                self.click_actions = actions
                idx = 0
                n = len(actions)
                iteration_count = 0
                max_iterations = max(1000, n * 50)
                while idx < n and not self.stop_event.is_set():
                    iteration_count += 1
                    if iteration_count > max_iterations:
                        self._log(f"⚠️ Sequence terminated: exceeded safety iteration limit ({max_iterations}) — probable infinite jump loop.")
                        return False
                    while not self.pause_event.is_set():
                        if self.stop_event.is_set():
                            return False
                        time.sleep(0.1)
                    try:
                        if hasattr(self, "root") and self.root:
                            self.root.update_idletasks()
                    except Exception:
                        pass
                    action = actions[idx]
                    outcome, next_target = self._perform_click(action, idx)
                    if outcome == "jump":
                        idx = max(0, min(next_target, n - 1))
                    elif outcome == "stop":
                        return False
                    elif outcome == "restart":
                        idx = 0
                    else:
                        idx += 1
                return True
            finally:
                self.is_running = False
                self.click_actions = saved_actions
                self.current_step_index = saved_index
        except Exception as ex:
            self._log(f"❌ Failed to run standalone sequence: {ex}")
            return False

    def run_village_map_subroutine(self, chat_id: str = None) -> bool:
        """
        Runs the verified RD ('only reading or copying raw data inside a account.json') sequence, extracts the village JSON
        from the Windows clipboard, parses it with Town Hall gating, and posts
        the report to Telegram (and logs).
        """
        ability_rd_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sequences", "abilities", "only reading or copying raw data inside a account.json")
        rdc_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sequences", "rdc.json")
        raw_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sequences", "raw data copied.json")
        if os.path.isfile(ability_rd_path):
            seq_path = ability_rd_path
        elif os.path.isfile(rdc_path):
            seq_path = rdc_path
        else:
            seq_path = raw_path
        seq_name = os.path.basename(seq_path)

        if not os.path.isfile(seq_path):
            msg = f"❌ Sequence file not found: {seq_path}"
            self._log(msg)
            if hasattr(self, "telegram_bot") and self.telegram_bot and chat_id:
                self.telegram_bot.send_message(chat_id, msg)
            return False

        # Execute sequence
        ok = self.run_standalone_sequence(seq_path)
        if not ok:
            err = f"❌ Failed to execute '{seq_name}' sequence."
            self._log(err)
            if hasattr(self, "telegram_bot") and self.telegram_bot and chat_id:
                self.telegram_bot.send_message(chat_id, err)
            return False

        # Give BlueStacks a brief moment to finish copying to clipboard
        time.sleep(0.8)

        # Read clipboard
        raw_clipboard = get_windows_clipboard_text()
        if not raw_clipboard:
            err = f"❌ Clipboard is empty. '{seq_name}' may have failed to click Copy."
            self._log(err)
            if hasattr(self, "telegram_bot") and self.telegram_bot and chat_id:
                self.telegram_bot.send_message(chat_id, err)
            return False

        # Parse JSON
        try:
            village_json = json.loads(raw_clipboard.strip())
        except Exception as ex:
            err = f"❌ Clipboard content is not valid Clash of Clans JSON:\n<code>{raw_clipboard[:150]}...</code>"
            self._log(err)
            if hasattr(self, "telegram_bot") and self.telegram_bot and chat_id:
                self.telegram_bot.send_message(chat_id, err)
            return False

        # Analyze village
        try:
            from village_data_analyzer import VillageAnalyzer
            db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "coc_game_data.json")
            analyzer = VillageAnalyzer(db_path)
            summary = analyzer.parse_village(village_json)
            self.last_village_summary = summary
            self._log(f"✅ Village Map successfully generated for {summary.get('tag')} (Town Hall {summary.get('th_level')})")

            # Deliver to Telegram
            if hasattr(self, "telegram_bot") and self.telegram_bot and chat_id:
                tg_messages = analyzer.format_telegram_messages(summary)
                for part in tg_messages:
                    self.telegram_bot.send_message(chat_id, part, self.telegram_bot.get_status_keyboard())
                    time.sleep(0.4)
            return True
        except Exception as ex:
            err = f"❌ Error analyzing village JSON: {ex}"
            self._log(err)
            if hasattr(self, "telegram_bot") and self.telegram_bot and chat_id:
                self.telegram_bot.send_message(chat_id, err)
            return False

    def trigger_wall_dump_on_capacity_limit(self, gold_limit: int = None, elixir_limit: int = None, dry_run: bool = None) -> bool:
        """
        Public trigger function: checks current Gold and Elixir against capacity thresholds.
        If limit is hit, triggers automated wall dumping (Gold, Elixir, or Both) and clean restart.
        Can be called directly from custom sequences or automation scripts.
        """
        if not hasattr(self, "wall_dumper"):
            return False

        try:
            curr_gold = getattr(self.loot_tracker, "current_gold", None)
            curr_elixir = getattr(self.loot_tracker, "current_elixir", None)
            if curr_gold is None or curr_elixir is None:
                res = self._read_resources_safe()
                if res.get("success"):
                    if curr_gold is None:
                        curr_gold = res.get("gold", 0)
                    if curr_elixir is None:
                        curr_elixir = res.get("elixir", 0)
            curr_gold = curr_gold or 0
            curr_elixir = curr_elixir or 0

            if gold_limit is None:
                try:
                    gold_limit = int(str(self.wall_dump_gold_var.get()).replace(",", "").strip())
                except Exception:
                    gold_limit = 6000000
            if elixir_limit is None:
                try:
                    elixir_limit = int(str(self.wall_dump_elixir_var.get()).replace(",", "").strip())
                except Exception:
                    elixir_limit = 5000000
            if dry_run is None:
                dry_run = self.wall_dump_dry_run_var.get() if hasattr(self, "wall_dump_dry_run_var") else False

            executed = self.wall_dumper.check_and_trigger_dump(
                curr_gold=curr_gold,
                curr_elixir=curr_elixir,
                gold_limit=gold_limit,
                elixir_limit=elixir_limit,
                dry_run=dry_run,
                max_passes=1,
            )
            if executed:
                self.wall_dump_executed = True
                self.last_progress_time = time.time()
                self._log("🎉 Wall Dump Complete & Clean Game Restarted! Re-synchronizing sequence from Step 1...")
            return executed
        except Exception as ex:
            self._log(f"⚠️ Error during capacity trigger check: {ex}")
            return False

    def _check_and_run_auto_wall_dump(self, action_index=None):
        """
        Evaluates whether current Gold or Elixir meets or exceeds wall dumping thresholds.
        If triggered, executes the wall dumper routine, clean restarts the game, and signals
        the loop to re-synchronize from Step 1.
        Returns True if a wall dump was executed, False otherwise.
        """
        if getattr(self, "village_mode", "home") == "common":
            return False

        if not getattr(self, "auto_wall_dump_var", None) or not self.auto_wall_dump_var.get():
            return False

        step_str = f" at Step #{action_index+1}" if action_index is not None else ""
        return self.trigger_wall_dump_on_capacity_limit()

    def _schedule_loot_ui_ticker(self):
        """Periodic 1-second GUI ticker for smooth live updates."""
        try:
            if hasattr(self, "loot_tracker"):
                m = self.loot_tracker.get_metrics()
                self._update_embedded_loot_ui(m)
                if self.floating_hud:
                    self.floating_hud.update_data(m)
        except Exception:
            pass
        finally:
            self.root.after(1000, self._schedule_loot_ui_ticker)

    def _update_embedded_loot_ui(self, m: dict):
        """Updates labels in the embedded analytics panel."""
        try:
            g_curr = m.get("current_gold")
            g_start = m.get("start_gold")
            g_gain = m.get("gold_gained", 0)
            g_rate = m.get("gold_rate_hr", 0.0)

            self.lbl_panel_gold_gain.config(text=f"+{g_gain:,} Gold")
            self.lbl_panel_gold_details.config(
                text=f"Start: {g_start:,}  |  Current: {g_curr:,}" if (g_start is not None and g_curr is not None) else "Start: --  |  Current: --"
            )
            self.lbl_panel_gold_rate.config(text=f"⚡ Speed: {g_rate:,.0f} Gold/hr")

            e_curr = m.get("current_elixir")
            e_start = m.get("start_elixir")
            e_gain = m.get("elixir_gained", 0)
            e_rate = m.get("elixir_rate_hr", 0.0)

            self.lbl_panel_elixir_gain.config(text=f"+{e_gain:,} Elixir")
            self.lbl_panel_elixir_details.config(
                text=f"Start: {e_start:,}  |  Current: {e_curr:,}" if (e_start is not None and e_curr is not None) else "Start: --  |  Current: --"
            )
            self.lbl_panel_elixir_rate.config(text=f"⚡ Speed: {e_rate:,.0f} Elixir/hr")

            if hasattr(self, "lbl_panel_dark_gain"):
                d_curr = m.get("current_dark")
                d_start = m.get("start_dark")
                d_gain = m.get("dark_gained", 0)
                d_rate = m.get("dark_rate_hr", 0.0)

                self.lbl_panel_dark_gain.config(text=f"+{d_gain:,} Dark")
                self.lbl_panel_dark_details.config(
                    text=f"Start: {d_start:,}  |  Current: {d_curr:,}" if (d_start is not None and d_curr is not None) else "Start: --  |  Current: --"
                )
                self.lbl_panel_dark_rate.config(text=f"⚡ Speed: {d_rate:,.0f} Dark/hr")

            tot_rate = m.get("total_rate_hr", 0.0)
            tot_gain = m.get("total_gained", 0)
            elapsed_str = m.get("elapsed_str", "00h 00m 00s")
            runs = m.get("runs_completed", 0)

            self.lbl_panel_total_speed.config(text=f"{tot_rate:,.0f} Loot / hr")
            self.lbl_panel_time_runs.config(text=f"⏱ Time: {elapsed_str}  •  🔁 {runs} Attacks")
            self.lbl_panel_total_gain.config(text=f"Total Gained: +{tot_gain:,} Loot")
        except Exception:
            pass

    def _toggle_floating_hud(self):
        """Toggles the Floating PiP Loot HUD."""
        if self.floating_hud is None:
            self.floating_hud = FloatingLootHUD(
                self.root, self.loot_tracker, on_close_callback=self._on_floating_hud_closed
            )
            self.hud_btn.config(text="📊 PiP HUD (Active)")
            self._log("📊 Floating Loot HUD opened (PiP mode)")
        else:
            self.floating_hud.close()
            self.floating_hud = None
            self.hud_btn.config(text="📊 PiP HUD")
            self._log("📊 Floating Loot HUD closed")

    def _on_floating_hud_closed(self):
        self.floating_hud = None
        self.hud_btn.config(text="📊 PiP HUD")

    def set_village_mode(self, mode: str):
        """Switches the active village mode between 'home' (Home Village), 'builder' (Builder Base), and 'common' (Common Work)."""
        mode_str = str(mode).lower().strip() if mode else "home"
        if mode_str in ("common", "daily", "desktop", "general", "work"):
            mode = "common"
        elif mode_str in ("builder", "bb"):
            mode = "builder"
        else:
            mode = "home"
        self.village_mode = mode
        if hasattr(self, "village_mode_var"):
            self.village_mode_var.set(mode)

        if hasattr(self, "btn_mode_home") and hasattr(self, "btn_mode_builder"):
            if mode == "home":
                self.btn_mode_home.config(bg="#2e7d32", fg="#ffffff", activebackground="#1b5e20", activeforeground="#ffffff")
                self.btn_mode_builder.config(bg="#f0f0f0", fg="#444444", activebackground="#d97706", activeforeground="#ffffff")
                if hasattr(self, "btn_mode_common"):
                    self.btn_mode_common.config(bg="#f0f0f0", fg="#444444", activebackground="#1976d2", activeforeground="#ffffff")
            elif mode == "builder":
                self.btn_mode_home.config(bg="#f0f0f0", fg="#444444", activebackground="#1b5e20", activeforeground="#ffffff")
                self.btn_mode_builder.config(bg="#d97706", fg="#ffffff", activebackground="#b45309", activeforeground="#ffffff")
                if hasattr(self, "btn_mode_common"):
                    self.btn_mode_common.config(bg="#f0f0f0", fg="#444444", activebackground="#1976d2", activeforeground="#ffffff")
            else:  # common
                self.btn_mode_home.config(bg="#f0f0f0", fg="#444444", activebackground="#1b5e20", activeforeground="#ffffff")
                self.btn_mode_builder.config(bg="#f0f0f0", fg="#444444", activebackground="#d97706", activeforeground="#ffffff")
                if hasattr(self, "btn_mode_common"):
                    self.btn_mode_common.config(bg="#1976d2", fg="#ffffff", activebackground="#1565c0", activeforeground="#ffffff")

        if hasattr(self, "loot_tracker") and self.loot_tracker is not None:
            self.loot_tracker.village_mode = mode

        if hasattr(self, "floating_hud") and self.floating_hud is not None:
            self.floating_hud.set_village_mode(mode)

        if hasattr(self, "wall_dumper") and self.wall_dumper is not None:
            self.wall_dumper.village_mode = mode

        if hasattr(self, "telegram_bot") and self.telegram_bot is not None:
            self.telegram_bot.village_mode = mode
            self.telegram_bot.config["village_mode"] = mode

        if hasattr(self, "dark_box") and hasattr(self, "sess_box"):
            if mode == "home":
                self.dark_box.pack(side="left", fill="both", expand=True, padx=4, before=self.sess_box)
            else:
                self.dark_box.pack_forget()

        if mode == "home":
            mode_name = "🏰 Home Village (3 Resources)"
        elif mode == "builder":
            mode_name = "🔨 Builder Base (2 Resources)"
        else:
            mode_name = "🌐 Common Work (Daily Life Automation — Zero CoC Restrictions)"
        self._log(f"🔄 Switched Village Mode to {mode_name}")

    def _load_active_account_slot(self) -> int:
        """Load active account slot from config/active_account.json."""
        active_file = os.path.join("config", "active_account.json")
        if os.path.isfile(active_file):
            try:
                with open(active_file, "r", encoding="utf-8") as f:
                    d = json.load(f)
                    slot = int(d.get("slot", d.get("active_slot", d.get("slot_index", 1))))
                    if 1 <= slot <= 5:
                        return slot
            except Exception:
                pass
        return 1

    def _save_active_account_slot(self, slot: int) -> None:
        """Persist active account slot to config/active_account.json."""
        active_file = os.path.join("config", "active_account.json")
        try:
            os.makedirs(os.path.dirname(active_file), exist_ok=True)
            acc_name = f"Slot {slot}"
            acc_tag = ""
            acc_th = 17
            accounts_file = os.path.join("config", "accounts.json")
            if os.path.isfile(accounts_file):
                with open(accounts_file, "r", encoding="utf-8") as f:
                    accs = json.load(f)
                    for tag, d in accs.items():
                        if d.get("slot_index") == slot:
                            acc_name = d.get("name", acc_name)
                            acc_tag = tag
                            acc_th = d.get("th_level", acc_th)
                            break
            with open(active_file, "w", encoding="utf-8") as f:
                json.dump({
                    "slot": slot,
                    "active_slot": slot,
                    "name": acc_name,
                    "tag": acc_tag,
                    "th": acc_th
                }, f, indent=2)
        except Exception:
            pass

    def _refresh_account_selector_options(self) -> None:
        """Populate account dropdown options from config/accounts.json."""
        if not hasattr(self, "account_cb"):
            return
        accounts_file = os.path.join("config", "accounts.json")
        options = []
        default_names = {
            1: ("Main TH17", 17),
            2: ("Acc 2", 8),
            3: ("Acc 3", 5),
            4: ("Acc 4", 7),
            5: ("Acc 5", 5)
        }
        live_info = {}
        if os.path.isfile(accounts_file):
            try:
                with open(accounts_file, "r", encoding="utf-8") as f:
                    accs = json.load(f)
                    for tag, d in accs.items():
                        s = d.get("slot_index")
                        if s:
                            live_info[int(s)] = (d.get("name", f"Slot {s}"), d.get("th_level", 1))
            except Exception:
                pass

        for s in range(1, 6):
            nm, th = live_info.get(s, default_names.get(s, (f"Slot {s}", 1)))
            options.append(f"Slot {s}: {nm} (TH{th})")

        self.account_cb["values"] = options
        cur = getattr(self, "current_account_slot", 1)
        if 1 <= cur <= len(options):
            self.account_var.set(options[cur - 1])

    def _on_account_selected(self, event=None) -> None:
        """Handle user changing account dropdown."""
        val = self.account_var.get()
        if val.startswith("Slot "):
            try:
                slot = int(val.split(":")[0].replace("Slot", "").strip())
                self.set_active_account_slot(slot)
            except Exception:
                pass

    def set_active_account_slot(self, slot: int, tag: Optional[str] = None) -> None:
        """Set active account slot, update UI, persist, and log."""
        if not (1 <= slot <= 5):
            return
        old_slot = getattr(self, "current_account_slot", None)
        self.current_account_slot = slot
        self._save_active_account_slot(slot)
        if hasattr(self, "account_cb"):
            self._refresh_account_selector_options()

        acc_name = f"Slot {slot}"
        acc_th = "?"
        try:
            from brain.priority_manager import PriorityManager
            pm = PriorityManager()
            acc_info = pm.data.get("accounts", {}).get(str(slot), {})
            acc_name = acc_info.get("name", acc_name)
            acc_th = pm.get_account_th(str(slot))
        except Exception:
            pass

        if old_slot != slot:
            self._log(f"🔄 Switched Active Account Slot to Slot {slot}: {acc_name} (TH{acc_th})")

    def _read_resources_safe(self) -> dict:
        """Attempts to capture and read resources from BlueStacks window based on current village mode."""
        curr_rect = get_bluestacks_rect()
        if not curr_rect:
            if self.baseline_window_rect:
                curr_rect = (
                    self.baseline_window_rect["x"],
                    self.baseline_window_rect["y"],
                    self.baseline_window_rect["w"],
                    self.baseline_window_rect["h"],
                )
        if not curr_rect:
            return {"success": False, "error": "BlueStacks window not found"}

        win_rect_dict = {
            "x": curr_rect[0],
            "y": curr_rect[1],
            "w": curr_rect[2],
            "h": curr_rect[3],
        }
        if getattr(self, "village_mode", "home") == "home":
            res = self.home_storage_reader.scan_window(win_rect_dict)
            if res.get("success"):
                g = res.get("gold")
                e = res.get("elixir")
                de = res.get("dark_elixir")
                if g is not None: self.home_gold = g
                if e is not None: self.home_elixir = e
                if de is not None: self.home_dark_elixir = de
                if hasattr(self, "loot_tracker") and self.loot_tracker:
                    if g is not None: self.loot_tracker.current_gold = g
                    if e is not None: self.loot_tracker.current_elixir = e
                    if de is not None: self.loot_tracker.current_dark = de
            return res
        else:
            res = self.resource_reader.read(win_rect_dict)
            if res.get("success"):
                g = res.get("gold")
                e = res.get("elixir")
                if hasattr(self, "loot_tracker") and self.loot_tracker:
                    if g is not None: self.loot_tracker.current_gold = g
                    if e is not None: self.loot_tracker.current_elixir = e
            return res

    def _wait_and_update_loot(self, iteration=1, max_wait_sec=12.0, reason="loop_restart"):
        """
        Polls the BlueStacks screen waiting for cloud transition animation to clear
        and resource bars to become visible with valid digits.
        """
        if getattr(self, "village_mode", "home") == "common":
            return False

        if not hasattr(self, "auto_track_loot_var") or not self.auto_track_loot_var.get():
            return False

        if not hasattr(self, "loot_tracker") or not self.loot_tracker.is_active:
            return False

        start_poll = time.time()
        self._log(f"⏳ Waiting for Home Village & clouds to clear (Run {iteration})...")
        cloud_logged = False
        last_err = ""

        while (time.time() - start_poll) < max_wait_sec:
            if self.stop_event.is_set():
                return False

            res = self._read_resources_safe()
            if res.get("success"):
                g = res.get("gold")
                e = res.get("elixir")
                de = res.get("dark_elixir")
                # Must be valid non-trivial numbers
                if (g is not None and g > 500) or (e is not None and e > 500) or (de is not None and de > 50):
                    self.loot_tracker.update_resources(g, e, dark_elixir=de, increment_run=(iteration > 1))
                    m = self.loot_tracker.get_metrics()
                    if getattr(self, "village_mode", "home") == "home":
                        self._log(
                            f"📊 Live Loot Update [Run {iteration}]: 🪙 Gold={g or 0:,} (+{m.get('gold_gained', 0):,}), "
                            f"🧪 Elixir={e or 0:,} (+{m.get('elixir_gained', 0):,}), "
                            f"💧 Dark={de or 0:,} (+{m.get('dark_gained', 0):,}) | ⚡ Speed: {m.get('total_rate_hr', 0):,.0f}/hr"
                        )
                    else:
                        self._log(
                            f"📊 Live Loot Update [Run {iteration}]: 🪙 Gold={g or 0:,} (+{m.get('gold_gained', 0):,}), "
                            f"🧪 Elixir={e or 0:,} (+{m.get('elixir_gained', 0):,}) | ⚡ Speed: {m.get('total_rate_hr', 0):,.0f}/hr"
                        )
                    # Proactively check auto wall dump threshold upon resource update
                    self._check_and_run_auto_wall_dump()
                    return True

            if res.get("is_clouds") and not cloud_logged:
                self._log("☁️ Cloud animation active — waiting for Home Village to load...")
                cloud_logged = True

            last_err = res.get("error", "Waiting for resource bars...")

            # Interruptible 0.5s poll
            t_end = time.time() + 0.5
            while time.time() < t_end:
                if self.stop_event.is_set():
                    return False
                time.sleep(0.05)

        self._log(f"⚠️ Loot scan timeout ({max_wait_sec:.0f}s): {last_err}")
        return False

    def _check_and_update_loot(self, iteration=1, is_final=False):
        """Captures and updates live loot metrics."""
        try:
            res = self._read_resources_safe()
            if res.get("success"):
                g = res.get("gold")
                e = res.get("elixir")
                de = res.get("dark_elixir")
                self.loot_tracker.update_resources(g, e, dark_elixir=de, increment_run=(iteration > 1 or is_final))
                m = self.loot_tracker.get_metrics()
                if getattr(self, "village_mode", "home") == "home":
                    self._log(
                        f"📊 Loot Update [Run {iteration}]: Gold={g or 0:,} (+{m.get('gold_gained', 0):,}), "
                        f"Elixir={e or 0:,} (+{m.get('elixir_gained', 0):,}), "
                        f"Dark={de or 0:,} (+{m.get('dark_gained', 0):,}) | Speed: {m.get('total_rate_hr', 0):,.0f}/hr"
                    )
                else:
                    self._log(
                        f"📊 Loot Update [Run {iteration}]: Gold={g or 0:,} (+{m.get('gold_gained', 0):,}), "
                        f"Elixir={e or 0:,} (+{m.get('elixir_gained', 0):,}) | Speed: {m.get('total_rate_hr', 0):,.0f}/hr"
                    )
        except Exception as ex:
            self._log(f"⚠️ Loot check error: {ex}")

    def _test_read_resources_now(self):
        """Immediately captures and reads resources from BlueStacks screen."""
        self._log("🔍 Scanning screen for Clash of Clans resources...")
        res = self._read_resources_safe()
        if res.get("success"):
            g = res.get("gold")
            e = res.get("elixir")
            de = res.get("dark_elixir")
            if getattr(self, "village_mode", "home") == "home":
                self._log(f"✅ Resource Read Success: 🪙 Gold={g or 0:,} | 🧪 Elixir={e or 0:,} | 💧 Dark={de or 0:,}")
            else:
                self._log(f"✅ Resource Read Success: 🪙 Gold={g or 0:,} | 🧪 Elixir={e or 0:,}")
            if not self.loot_tracker.is_active:
                if self.loot_tracker.start_gold is None:
                    self.loot_tracker.start_session(initial_gold=g, initial_elixir=e, initial_dark=de)
                else:
                    self.loot_tracker.update_resources(g, e, dark_elixir=de)
            else:
                self.loot_tracker.update_resources(g, e, dark_elixir=de)
            info_text = f"✅ Successfully read Clash of Clans resources!\n\n🪙 Gold:   {g or 0:,}\n🧪 Elixir: {e or 0:,}"
            if getattr(self, "village_mode", "home") == "home":
                info_text += f"\n💧 Dark:   {de or 0:,}"
            messagebox.showinfo(
                "Resource Read Success",
                info_text
            )
        else:
            err = res.get("error", "Could not detect numbers in resource bars.")
            raw_g = res.get("raw_gold") or res.get("gold_str", "")
            raw_e = res.get("raw_elixir") or res.get("elixir_str", "")
            raw_de = res.get("raw_dark") or res.get("de_str", "")
            is_home = getattr(self, "village_mode", "home") == "home"
            if is_home and raw_de:
                self._log(f"⚠️ Read warning: {err} (Raw Gold: '{raw_g}', Raw Elixir: '{raw_e}', Raw Dark: '{raw_de}')")
                detected_str = f"Gold='{raw_g}', Elixir='{raw_e}', Dark='{raw_de}'"
                tip_str = "Make sure BlueStacks is showing the Home Village where Gold, Elixir, and Dark Elixir bars are visible at top right, or click 'Calibrate Area'."
            else:
                self._log(f"⚠️ Read warning: {err} (Raw Gold: '{raw_g}', Raw Elixir: '{raw_e}')")
                detected_str = f"Gold='{raw_g}', Elixir='{raw_e}'"
                tip_str = "Make sure BlueStacks is showing the village where resource bars are visible at top right, or click 'Calibrate Area'."
            messagebox.showwarning(
                "Resource Read Notice",
                f"⚠️ Could not detect complete resource numbers.\n\n"
                f"Reason: {err}\n"
                f"Raw detected: {detected_str}\n\n"
                f"Tip: {tip_str}"
            )

    def _open_resource_calibration_dialog(self):
        """Opens interactive modal to preview and calibrate resource detection area."""
        dlg = tk.Toplevel(self.root)
        dlg.title("⚙️ Calibrate Resource Detection ROI")
        dlg.geometry("520x420")
        dlg.resizable(False, False)
        dlg.grab_set()

        frame = ttk.Frame(dlg, padding=12)
        frame.pack(fill="both", expand=True)

        ttk.Label(
            frame, text="⚙️ Clash of Clans Resource ROI Calibration",
            font=("Segoe UI", 11, "bold")
        ).pack(anchor="w", pady=(0, 4))

        ttk.Label(
            frame,
            text="Verify that the preview below clearly captures the resource storage bars.",
            font=("Segoe UI", 9)
        ).pack(anchor="w", pady=(0, 8))

        preview_label = tk.Label(frame, bg="#111", bd=1, relief="sunken")
        preview_label.pack(fill="x", pady=6)

        result_label = ttk.Label(frame, text="Reading...", font=("Segoe UI", 10, "bold"))
        result_label.pack(anchor="w", pady=4)

        def refresh_preview():
            res = self._read_resources_safe()
            crop = res.get("crop")
            if crop is not None and crop.size > 0:
                import cv2
                from PIL import Image, ImageTk
                rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
                ph, pw = rgb.shape[:2]
                disp_w = 480
                disp_h = max(10, int(ph * (disp_w / float(pw))))
                resized = cv2.resize(rgb, (disp_w, disp_h))
                img_pil = Image.fromarray(resized)
                photo = ImageTk.PhotoImage(img_pil)
                preview_label.config(image=photo)
                preview_label.image = photo

                g = res.get("gold")
                e = res.get("elixir")
                de = res.get("dark_elixir")
                v_mode = getattr(self, "village_mode", getattr(self.village_mode_var, "get", lambda: "home")())
                if res.get("success"):
                    g_str = f"{g:,}" if g is not None else "N/A"
                    e_str = f"{e:,}" if e is not None else "N/A"
                    if v_mode == "home" and de is not None:
                        de_str = f"{de:,}"
                        text = f"✅ Detection Success: 🪙 Gold={g_str} | 🧪 Elixir={e_str} | 💧 Dark={de_str}"
                    else:
                        text = f"✅ Detection Success: 🪙 Gold={g_str} | 🧪 Elixir={e_str}"
                    result_label.config(text=text, foreground="#28a745")
                else:
                    raw_g = res.get('raw_gold') or ''
                    raw_e = res.get('raw_elixir') or ''
                    raw_de = res.get('raw_dark') or ''
                    if v_mode == "home" and raw_de:
                        text = f"⚠️ Partial / Unread: Gold='{raw_g}', Elixir='{raw_e}', Dark='{raw_de}'"
                    else:
                        text = f"⚠️ Partial / Unread: Gold='{raw_g}', Elixir='{raw_e}'"
                    result_label.config(text=text, foreground="#d9534f")
            else:
                result_label.config(text="❌ BlueStacks window not found or area empty", foreground="#d9534f")

        refresh_preview()

        btn_row = ttk.Frame(frame)
        btn_row.pack(fill="x", pady=(10, 0))

        ttk.Button(btn_row, text="🔄 Refresh Snapshot", command=refresh_preview).pack(side="left", padx=4)
        ttk.Button(btn_row, text="Close", command=dlg.destroy).pack(side="right", padx=4)

    def _reset_loot_stats(self):
        """Resets the loot tracker statistics."""
        self.loot_tracker.reset()
        self._log("🔄 Loot session metrics reset to 0.")

    # ═══════════════════════════════════════════════════════════════════
    #  CLICK ENGINE
    # ═══════════════════════════════════════════════════════════════════

    def _read_settings(self):
        """Read current settings from UI."""
        self.human_mode = self.human_mode_var.get() if hasattr(self, "human_mode_var") else getattr(self, "human_mode", True)
        try:
            self.movement_speed = float(self.speed_var.get()) if hasattr(self, "speed_var") else getattr(self, "movement_speed", 1.0)
        except (ValueError, TypeError):
            self.movement_speed = 1.0
        try:
            self.overshoot_chance = (int(self.overshoot_var.get()) / 100.0) if hasattr(self, "overshoot_var") else getattr(self, "overshoot_chance", 0.3)
        except (ValueError, TypeError):
            self.overshoot_chance = 0.3
        self.timing_sigma = 0.2
        try:
            self.start_countdown_sec = int(self.countdown_var.get()) if hasattr(self, "countdown_var") else getattr(self, "start_countdown_sec", 3)
        except (ValueError, TypeError):
            self.start_countdown_sec = 3
        self.beep_enabled = self.beep_var.get() if hasattr(self, "beep_var") else getattr(self, "beep_enabled", False)

        if hasattr(self, "loop_mode_var"):
            self.loop_mode = self.loop_mode_var.get()
        if hasattr(self, "auto_track_loot_var"):
            self.auto_track_loot = self.auto_track_loot_var.get()
        if hasattr(self, "auto_wall_dump_var"):
            self.auto_wall_dump = self.auto_wall_dump_var.get()
        if hasattr(self, "wall_dump_gold_var"):
            self.wall_dump_gold = self.wall_dump_gold_var.get()
        if hasattr(self, "wall_dump_elixir_var"):
            self.wall_dump_elixir = self.wall_dump_elixir_var.get()
        if hasattr(self, "wall_dump_dry_run_var"):
            self.wall_dump_dry_run = self.wall_dump_dry_run_var.get()
        if hasattr(self, "village_mode_var"):
            self.village_mode = self.village_mode_var.get()

    def _build_checks_config(self, action):
        """Construct full checks config including compound multi-pixel settings."""
        is_non_click = getattr(action, "click_type", "") in (
            "none", "check_only", "hotkey", "key", "press_key", "shortcut",
            "capacity_trigger", "wall_dump_trigger",
            "upgrade_priority_building", "priority_building",
            "upgrade_priority_troop", "priority_troop",
            "upgrade_priority_pet", "priority_pet",
            "raid_decision", "raid_loot_read", "base_scan",
            "read_code", "copy_code", "read_and_copy_code",
            "setting", "setting_action", "settings",
            "pinch", "zoom", "two_finger_pinch", "clamp", "climp", "pinch_zoom",
            "record", "record_gesture", "replay_record", "macro_record"
        ) or (action.x <= 0 and action.y <= 0)

        is_common = (getattr(self, "village_mode", "home") == "common")

        # In Common mode, disable CoC-specific window focus & bounds constraints
        if is_common:
            check_focus = False
            check_bounds = False
        else:
            check_focus = action.check_focus
            # Non-click operations must never enforce coordinate screen bounds
            check_bounds = action.check_bounds and not is_non_click

        return {
            "check_focus": check_focus,
            "check_bounds": check_bounds,
            "is_non_click": is_non_click,
            "click_type": getattr(action, "click_type", "left"),
            "check_pixel": action.check_pixel,
            "reference_color": action.reference_color,
            "pixel_tolerance": getattr(action, "pixel_tolerance", 30),
            "pixel_radius": getattr(action, "pixel_radius", 5),
            "pixel_mode": getattr(action, "pixel_mode", "rgb_hue"),
            "anchor_x": action.x,
            "anchor_y": action.y,
            "check_pixel2": getattr(action, "check_pixel2", False),
            "pixel2_x": getattr(action, "pixel2_x", action.x),
            "pixel2_y": getattr(action, "pixel2_y", action.y),
            "pixel2_color": getattr(action, "pixel2_color", None),
            "pixel2_tolerance": getattr(action, "pixel2_tolerance", 30),
            "pixel2_radius": getattr(action, "pixel2_radius", 5),
            "pixel2_mode": getattr(action, "pixel2_mode", "rgb_hue"),
            "pixel_logic": getattr(action, "pixel_logic", "AND"),
        }

    def _handle_check_failure(self, action, check_result):
        """
        Handle a failed safety check according to the action's on_failure setting.

        Returns:
            "continue"            — proceed to click (check was non-critical)
            "retry"               — caller should retry the check
            "skip"                — skip this click action entirely (ELIF)
            ("jump", target_idx)  — jump to specific step index (ELSE branch)
            "stop"                — stop the clicker
        """
        msg = f"⚠️ {check_result.check_name}: {check_result.message}"
        self._log(msg)

        # Screen Bounds failure can never be resolved by waiting in an idle loop
        if check_result.check_name == "Screen Bounds":
            if getattr(action, "click_type", "") in ("none", "check_only", "hotkey", "capacity_trigger") or (action.x <= 0 and action.y <= 0):
                self._log("ℹ️ Bypassing screen bounds check for non-click operation.")
                return "continue"
            from input_sender import get_screen_size
            sw, sh = get_screen_size()
            action.x = max(0, min(sw - 1, action.x))
            action.y = max(0, min(sh - 1, action.y))
            self._log(f"🔧 Auto-clamped target to screen bounds: ({action.x}, {action.y})")
            return "retry"

        if action.on_failure == FAIL_PAUSE_BEEP:
            if getattr(self, "beep_enabled", False):
                beep_async(beep_warning)
            self._log("⏸ Auto-paused. Fix the issue and click Resume.")
            self._set_paused(True)
            # Block until unpaused or stopped
            while not self.stop_event.is_set():
                if self.pause_event.wait(timeout=0.2):
                    break
            if self.stop_event.is_set():
                return "stop"
            return "retry"

        elif action.on_failure == FAIL_BEEP_ONLY:
            if getattr(self, "beep_enabled", False):
                beep_async(beep_warning, count=1, freq=800, duration_ms=300)
            return "continue"

        elif action.on_failure == FAIL_WAIT_RETRY:
            if getattr(self, "beep_enabled", False):
                beep_async(beep_info)
            timeout = getattr(action, "wait_timeout", 0.0)
            timeout_str = f" (max {int(timeout)}s)" if timeout > 0 else " (unlimited)"
            self._log(f"⏳ Waiting for [{check_result.check_name}] to match{timeout_str}...")
            checks_config = self._build_checks_config(action)
            start_wait = time.time()
            last_status_log = time.time()
            # Fast poll every 50ms: the instant the pixel or condition matches, launch immediately!
            while not self.stop_event.is_set():
                if not self.pause_event.is_set():
                    time.sleep(0.1)
                    continue
                time.sleep(0.05)
                # Re-run checks against anchor coordinates
                result = run_pre_click_checks(action.x, action.y, checks_config)
                if result.passed:
                    elapsed = time.time() - start_wait
                    self._log(f"⚡ Condition met after {elapsed:.1f}s! Executing operation immediately.")
                    return "retry"  # Retry from the beginning of the click

                if getattr(self, "emergency_restart_requested", False):
                    self.emergency_restart_requested = False
                    return "restart"

                now = time.time()
                # Check dynamic timeout
                if timeout > 0 and (now - start_wait) >= timeout:
                    t_action = getattr(action, "timeout_action", TIMEOUT_JUMP)
                    self._log(f"⏱ Timeout ({int(timeout)}s) reached waiting for [{check_result.check_name}]. Executing Timeout Action...")
                    if t_action == TIMEOUT_JUMP:
                        target = getattr(action, "fail_jump_target", 1)
                        raw_actions = getattr(self, "click_actions", None)
                        total = len(raw_actions) if (raw_actions is not None and hasattr(raw_actions, "__len__")) else 0
                        if not target or target <= 0 or (total > 0 and target > total):
                            self._log(f"⚠️ Wait timeout jump target #{target} is invalid/deleted! Continuing to next step.")
                            return "skip"
                        self._log(f"↪ Wait timeout reached — Jumping to Step #{target} (Timeout ELSE branch)")
                        return ("jump", target - 1)
                    elif t_action == TIMEOUT_RESTART:
                        self._log("🔄 Wait timeout reached — Restarting loop from Step 1")
                        return "restart"
                    elif t_action == TIMEOUT_PAUSE_BEEP:
                        if getattr(self, "beep_enabled", False):
                            beep_async(beep_warning)
                        self._log("⏸ Wait timeout reached — Sequence auto-paused.")
                        self._set_paused(True)
                        while not self.stop_event.is_set():
                            if self.pause_event.wait(timeout=0.2):
                                break
                        if self.stop_event.is_set():
                            return "stop"
                        return "retry"
                    elif t_action == TIMEOUT_STOP:
                        self._log("⏹ Wait timeout reached — Stopping sequence.")
                        return "stop"
                    else:  # TIMEOUT_NEXT ("next" or "skip")
                        self._log("⏭ Wait timeout reached — Continuing to next operation (Skip).")
                        return "skip"

                # 🚨 Emergency Watchdog: auto-restart game and loop if stuck >= 5 min
                if hasattr(self, "emergency_watchdog_var") and self.emergency_watchdog_var.get():
                    try:
                        max_stuck_sec = float(self.watchdog_timeout_var.get()) * 60.0
                    except Exception:
                        max_stuck_sec = 300.0
                    if (now - start_wait) >= max_stuck_sec:
                        if not getattr(self, "emergency_restart_requested", False):
                            self._log(f"🚨 [EMERGENCY WATCHDOG] Bot stuck waiting for [{check_result.check_name}] for {int(now - start_wait)}s (>= {int(max_stuck_sec/60)} min) straight!")
                            self._log("🔄 Executing Emergency Clean Game Restart & restarting sequence from Step 1...")
                            if hasattr(self, "wall_dumper"):
                                self.wall_dumper.reset_stop()
                                self.wall_dumper.clean_game_restart()
                        self.emergency_restart_requested = False
                        self.last_progress_time = time.time()
                        return "restart"

                # Live status update every 3.0s so user can see what color is currently on screen
                if now - last_status_log >= 3.0:
                    last_status_log = now
                    if action.check_pixel and action.reference_color:
                        rad = getattr(action, "pixel_radius", 5)
                        mode = getattr(action, "pixel_mode", "rgb_hue")
                        curr = get_pixel_color(action.x, action.y)
                        diffs = [abs(c - r) for c, r in zip(curr, action.reference_color)]
                        ref_hint = color_name_hint(*action.reference_color)
                        curr_hint = color_name_hint(*curr)
                        matched, best_diff, best_coord, match_info = check_pixel_in_radius(
                            action.x, action.y, action.reference_color,
                            tolerance=action.pixel_tolerance, radius=rad, mode=mode
                        )
                        elapsed_s = now - start_wait
                        limit_s = f"/{int(timeout)}s" if timeout > 0 else ""
                        status_str = (
                            f"   ↳ Waiting [{elapsed_s:.0f}s{limit_s}] at ({action.x},{action.y}): Screen is {curr} {curr_hint}, "
                            f"Expected ~{action.reference_color} {ref_hint} "
                            f"(Diff: {best_diff}/{action.pixel_tolerance})"
                        )
                        if getattr(action, "check_pixel2", False) and getattr(action, "pixel2_color", None):
                            p2x = getattr(action, "pixel2_x", action.x)
                            p2y = getattr(action, "pixel2_y", action.y)
                            p2col = action.pixel2_color
                            p2_curr = get_pixel_color(p2x, p2y)
                            _, p2_diff, _, _ = check_pixel_in_radius(
                                p2x, p2y, p2col,
                                tolerance=getattr(action, "pixel2_tolerance", 30),
                                radius=getattr(action, "pixel2_radius", 5),
                                mode=getattr(action, "pixel2_mode", "rgb_hue")
                            )
                            status_str += f" | P2 ({p2x},{p2y}): Diff {p2_diff}/{getattr(action, 'pixel2_tolerance', 30)}"
                        self._log(status_str)
            return "stop"

        elif action.on_failure == FAIL_SKIP:
            self._log("⏭ Condition not met — Skipping this operation (ELIF)")
            return "skip"

        elif action.on_failure == FAIL_JUMP:
            target = getattr(action, "fail_jump_target", 1)
            raw_actions = getattr(self, "click_actions", None)
            total = len(raw_actions) if (raw_actions is not None and hasattr(raw_actions, "__len__")) else 0
            if not target or target <= 0 or (total > 0 and target > total):
                self._log(f"⚠️ Failure jump target #{target} is invalid/deleted! Continuing to next step.")
                return "skip"
            target_idx = max(0, target - 1)
            self._log(f"↪ Condition not met — Jumping to Step #{target} (ELSE branch)")
            return ("jump", target_idx)

        return "continue"

    def _perform_watch_mode(self, action, action_index):
        """
        Dynamic Battle Watcher (0-55s Multi-Signal Polling):
        Continuously polls during the battle phase:
          Signal 1 (Fast-Forward at P1): Battle running at ~50s ➔ Click Fast-Forward, wait 7s, proceed to next step.
          Signal 2 (Return Home at P2): Player lost early (< 55s) ➔ Click Return Home, wait 5s, restart loop.
          Signal 3 (Stage 2 Troop / 3-star early win): Won Stage 1 early (< 55s) ➔ Jump directly to Stage 2 deploy.
          Timeout: If max wait reached without match ➔ proceed to next step.
        """
        max_wait = getattr(action, "wait_timeout", 55.0)
        if max_wait <= 0:
            max_wait = 55.0

        p1_x = getattr(action, "anchor_x", action.x)
        p1_y = getattr(action, "anchor_y", action.y)
        p1_ref = action.reference_color
        p1_tol = getattr(action, "pixel_tolerance", 30)
        p1_rad = getattr(action, "pixel_radius", 5)
        p1_mode = getattr(action, "pixel_mode", "rgb_hue")

        # Check if the last step is Return Home; inherit P2 properties so single change cures whole workflow
        last_step = self.click_actions[-1] if self.click_actions else None
        if last_step and "return home" in (last_step.description or "").lower() and last_step.reference_color:
            p2_x = last_step.x
            p2_y = last_step.y
            p2_ref = last_step.reference_color
            p2_tol = getattr(last_step, "pixel_tolerance", 30)
            p2_rad = getattr(last_step, "pixel_radius", 5)
            p2_mode = getattr(last_step, "pixel_mode", "rgb_hue")
        else:
            p2_x = getattr(action, "pixel2_x", action.x)
            p2_y = getattr(action, "pixel2_y", action.y)
            p2_ref = getattr(action, "pixel2_color", None)
            p2_tol = getattr(action, "pixel2_tolerance", 30)
            p2_rad = getattr(action, "pixel2_radius", 5)
            p2_mode = getattr(action, "pixel2_mode", "rgb_hue")

        # Potential Stage 2 troop step (Builder Base only: scan forward for step with "stage 2" in description)
        stage2_step = None
        stage2_idx = None
        if getattr(self, "village_mode", "home") == "builder":
            for i in range(action_index + 1, len(self.click_actions)):
                cand = self.click_actions[i]
                if cand.check_pixel and cand.reference_color and cand.on_success != "restart":
                    cand_desc = (cand.description or "").lower()
                    if "stage 2" in cand_desc or "stage2" in cand_desc:
                        stage2_step = cand
                        stage2_idx = i
                        break

        log_extra = f" | Stage 2 ({stage2_step.x},{stage2_step.y})" if stage2_step else ""
        self._log(
            f"👀 [Step {action_index+1}] Battle Watcher Active (Max {int(max_wait)}s): "
            f"Watching P1 FastFwd ({p1_x},{p1_y}) | P2 ReturnHome ({p2_x},{p2_y}){log_extra}"
        )

        def _click_pos(cx_target, cy_target, btn="left"):
            cx, cy = gaussian_jitter(cx_target, cy_target, min(8, action.randomize_pos))
            try:
                if self.human_mode:
                    move_with_overshoot(cx, cy, overshoot_chance=self.overshoot_chance, speed=self.movement_speed)
                else:
                    set_cursor_pos(cx, cy)
                send_click(cx, cy, button=btn)
            except Exception as e:
                self._log(f"❌ Click error: {e}")
            return cx, cy

        def _sleep_interruptible(seconds):
            w_end = time.time() + max(0.1, seconds)
            while time.time() < w_end:
                if self.stop_event.is_set():
                    return False
                if not self.pause_event.is_set():
                    time.sleep(0.1)
                    continue
                time.sleep(min(0.05, max(0.01, w_end - time.time())))
            return True

        start_time = time.time()
        last_log_time = time.time()

        while not self.stop_event.is_set():
            while not self.pause_event.is_set():
                if self.stop_event.is_set():
                    return ("stop", None)
                time.sleep(0.1)

            if action.check_focus and not check_bluestacks_focus():
                time.sleep(0.3)
                continue

            elapsed = time.time() - start_time
            if elapsed >= max_wait:
                self._log(f"⏱ Battle Watcher timeout ({int(max_wait)}s reached) — proceeding to Step #{action_index+2}")
                return ("next", action_index + 1)

            # Periodic status log every 5s
            if time.time() - last_log_time >= 5.0:
                last_log_time = time.time()
                self._log(f"⏳ Watching battle phase... {elapsed:.0f}/{int(max_wait)}s elapsed")

            # ── PRIORITY 1: Stage 2 Troop Detection (100% Win Confirmation) ──
            # If Stage 2 troop appears, we 100% WON Stage 1!
            # Never check Return Home or mistake green grass theme for it.
            if stage2_step is not None:
                s2_matched, s2_diff, _, _ = check_pixel_in_radius(
                    stage2_step.x, stage2_step.y, stage2_step.reference_color,
                    tolerance=stage2_step.pixel_tolerance,
                    radius=stage2_step.pixel_radius,
                    mode=stage2_step.pixel_mode
                )
                if s2_matched:
                    self._log(
                        f"⭐ Stage 2 Troop detected at {elapsed:.1f}s ({stage2_step.description})! "
                        f"Priority Win: Ignoring Return Home/green grass and jumping directly to Step #{stage2_idx+1}!"
                    )
                    return ("jump", stage2_idx)

            # ── PRIORITY 2: Fast-Forward Button (Normal match ongoing ~50s) ──
            if p1_ref is not None:
                p1_matched, p1_diff, p1_coord, _ = check_pixel_in_radius(
                    p1_x, p1_y, p1_ref, tolerance=p1_tol, radius=p1_rad, mode=p1_mode
                )
                if p1_matched:
                    self._log(f"⏩ Fast-Forward button appeared at {elapsed:.1f}s! Speeding up battle (4x)...")
                    cx, cy = _click_pos(p1_coord[0], p1_coord[1], btn=action.click_type or "left")
                    fast_fwd_delay = max(1.0, action.delay_to_next)
                    self._log(f"🖱 Clicked Fast-Forward at ({cx},{cy}). Waiting {fast_fwd_delay:.1f}s for 4x battle finish...")
                    if not _sleep_interruptible(fast_fwd_delay):
                        return ("stop", None)
                    return ("next", action_index + 1)

            # ── PRIORITY 3: Return Home (Early Loss / Battle End < 55s) ──
            if p2_ref is not None:
                p2_matched, p2_diff, p2_coord, _ = check_pixel_in_radius(
                    p2_x, p2_y, p2_ref, tolerance=p2_tol, radius=p2_rad, mode=p2_mode
                )
                if p2_matched:
                    # Extra guard against green grass: ensure Stage 2 is definitely NOT active
                    if stage2_step is not None:
                        s2_check, _, _, _ = check_pixel_in_radius(
                            stage2_step.x, stage2_step.y, stage2_step.reference_color,
                            tolerance=stage2_step.pixel_tolerance,
                            radius=stage2_step.pixel_radius,
                            mode=stage2_step.pixel_mode
                        )
                        if s2_check:
                            self._log(
                                f"⭐ Stage 2 Troop visible — ignoring green pixel at Return Home position! "
                                f"Jumping to Step #{stage2_idx+1} ({stage2_step.description})!"
                            )
                            return ("jump", stage2_idx)

                    self._log(f"💥 Early Battle End / Loss detected at {elapsed:.1f}s! Return Home button appeared.")
                    cx, cy = _click_pos(p2_coord[0], p2_coord[1], btn="left")
                    self._log(f"🖱 Clicked Return Home at ({cx},{cy}). Waiting for village reload...")
                    if not _sleep_interruptible(max(2.0, action.delay_to_next)):
                        return ("stop", None)
                    return ("restart", 0)

            # Fast polling: 50ms
            time.sleep(0.05)

        return ("stop", None)

    def _perform_click(self, action, action_index):
        """
        Execute one click action with safety checks, human-like behavior,
        and workflow branching (IF / ELIF / ELSE).

        Returns:
            (outcome, target_index)
            outcome: "next", "jump", "restart", or "stop"
        """
        self.last_progress_time = time.time()
        self._highlight_step(action_index)
        is_common = (getattr(self, "village_mode", "home") == "common")

        # ── Auto-Detect Account Switch From Action Description (CoC-only) ──
        if not is_common:
            desc_l = (action.description or "").lower()
            if "account switching to " in desc_l or "switch to slot " in desc_l or "switch to account " in desc_l:
                for s_num in (1, 2, 3, 4, 5):
                    if f"switching to {s_num}" in desc_l or f"switch to slot {s_num}" in desc_l or f"switch to account {s_num}" in desc_l:
                        if getattr(self, "current_account_slot", 1) != s_num:
                            self.set_active_account_slot(s_num)
                        break
                if "switching to main" in desc_l or "switch to main" in desc_l:
                    if getattr(self, "current_account_slot", 1) != 1:
                        self.set_active_account_slot(1)

        # ── Battle Watcher Mode (Dynamic 0-55s multi-signal watcher, CoC-only) ──
        if not is_common and getattr(action, "pixel_logic", "") == "WATCH" and action.check_pixel:
            return self._perform_watch_mode(action, action_index)

        # ── Builder Base Only: Stage 2 Priority & Return Home Sync ──
        # In Builder Base, winning Stage 1 transitions directly to Stage 2 without showing Return Home.
        # Guard: ONLY apply this if in builder mode AND the sequence actually has Builder Base "stage 2" actions!
        is_builder_mode = (getattr(self, "village_mode", "home") == "builder")
        has_bb_stage2 = is_builder_mode and any("stage 2" in (a.description or "").lower() or "stage2" in (a.description or "").lower() for a in self.click_actions)
        if has_bb_stage2 and "return home" in (action.description or "").lower():
            # Sync intermediate Return Home with final step (Builder Base layout)
            if action_index < len(self.click_actions) - 1:
                last_step = self.click_actions[-1]
                if "return home" in (last_step.description or "").lower():
                    action.x = last_step.x
                    action.y = last_step.y
                    action.reference_color = last_step.reference_color
                    action.pixel_tolerance = getattr(last_step, "pixel_tolerance", 30)
                    action.pixel_radius = getattr(last_step, "pixel_radius", 5)
                    action.pixel_mode = getattr(last_step, "pixel_mode", "rgb_hue")

            # Skip Return Home ONLY if next action is ACTUALLY a Stage 2 step and its pixel matches
            if action_index + 1 < len(self.click_actions):
                next_action = self.click_actions[action_index + 1]
                next_desc = (next_action.description or "").lower()
                is_stage2_step = ("stage 2" in next_desc or "stage2" in next_desc)
                if is_stage2_step and next_action.check_pixel and next_action.reference_color:
                    s2_ok, _, _, _ = check_pixel_in_radius(
                        next_action.x, next_action.y, next_action.reference_color,
                        tolerance=getattr(next_action, "pixel_tolerance", 30),
                        radius=getattr(next_action, "pixel_radius", 5),
                        mode=getattr(next_action, "pixel_mode", "rgb_hue")
                    )
                    if s2_ok:
                        self._log(
                            f"⭐ Stage 2 Troop ({next_action.description}) is visible! "
                            f"Priority Win: Ignoring Return Home at ({action.x},{action.y}) "
                            f"— Skipping Step #{action_index+1} and proceeding directly to Stage 2!"
                        )
                        return ("next", action_index + 1)

        # ── Two-Finger Pinch / Zoom Gesture (Clamp Inward or Outward Motion) ──
        if action.click_type in ("pinch", "zoom", "two_finger_pinch", "clamp", "climp", "pinch_zoom"):
            if action.check_focus and not is_common and not check_bluestacks_focus():
                self._log("⚠️ BlueStacks not focused for pinch/zoom — focusing window...")
                try:
                    from anomaly_detector import focus_bluestacks_window
                    focus_bluestacks_window()
                except Exception:
                    pass
                time.sleep(0.2)

            p_dir = getattr(action, "pinch_direction", "zoom_out") or "zoom_out"
            p_meth = getattr(action, "pinch_method", "auto") or "auto"
            p_span = getattr(action, "pinch_span", 300) or 300
            p_dur = getattr(action, "pinch_duration", 0.35) or 0.35
            reps = max(1, action.repeat)

            f1 = None
            f2 = None
            px1 = getattr(action, "pinch_x1", 0)
            py1 = getattr(action, "pinch_y1", 0)
            px2 = getattr(action, "pinch_x2", 0)
            py2 = getattr(action, "pinch_y2", 0)
            if (px1 > 0 or py1 > 0) and (px2 > 0 or py2 > 0):
                f1 = (px1, py1)
                f2 = (px2, py2)
            elif action.x > 0 and action.drag_to_x > 0 and action.drag_to_y > 0:
                f1 = (action.x, action.y)
                f2 = (action.drag_to_x, action.drag_to_y)

            box = None
            if getattr(action, "box_x1", 0) > 0 and getattr(action, "box_x2", 0) > action.box_x1:
                box = (action.box_x1, action.box_y1, action.box_x2, action.box_y2)

            cx = action.x
            cy = action.y
            if cx <= 0 or cy <= 0:
                rect = get_bluestacks_rect()
                if rect:
                    cx = rect[0] + rect[2] // 2
                    cy = rect[1] + rect[3] // 2
                else:
                    sw, sh = get_screen_size()
                    cx, cy = sw // 2, sh // 2

            d_name = "Pinch In (Clamp Inwards / Zoom Out)" if p_dir == "zoom_out" else "Pinch Out (Move Outwards / Zoom In)"
            icon = "🤏" if p_dir == "zoom_out" else "👐"
            desc = action.description or d_name
            f_info = f" [F1={f1}, F2={f2}]" if f1 and f2 else ""
            self._log(f"{icon} [{action_index+1}] {desc} at ({cx},{cy}){f_info} [method={p_meth}, span={p_span}px, x{reps}]...")

            from pinch_engine import perform_pinch_zoom
            res = perform_pinch_zoom(
                direction=p_dir,
                method=p_meth,
                f1=f1,
                f2=f2,
                box=box,
                cx=cx,
                cy=cy,
                span=p_span,
                duration_sec=p_dur,
                repeat=reps,
                logger_fn=self._log
            )

            # Delay to next op
            delay = action.delay_to_next
            if action.randomize_time > 0:
                delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
            delay = max(0.05, delay)
            el = 0.0
            while el < delay:
                if self.stop_event.is_set():
                    return ("stop", None)
                if getattr(self, "emergency_restart_requested", False):
                    self.emergency_restart_requested = False
                    return ("restart", 0)
                if not self.pause_event.is_set():
                    time.sleep(0.1)
                    continue
                chunk = min(0.05, delay - el)
                time.sleep(chunk)
                el += chunk

            succ = getattr(action, "on_success", SUCCESS_NEXT)
            if succ == SUCCESS_JUMP:
                return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
            elif succ == SUCCESS_RESTART:
                return ("restart", 0)
            elif succ == SUCCESS_STOP:
                return ("stop", None)
            return ("next", action_index + 1)

        # ── Recorded Screen Movement / Touch / Click Replay ──
        if action.click_type in ("record", "record_gesture", "replay_record", "macro_record"):
            if action.check_focus and not is_common and not check_bluestacks_focus():
                self._log("⚠️ BlueStacks not focused for recorded replay — focusing window...")
                try:
                    from anomaly_detector import focus_bluestacks_window
                    focus_bluestacks_window()
                except Exception:
                    pass
                time.sleep(0.2)

            rec_events = getattr(action, "recorded_events", None) or []
            rec_speed = max(0.1, float(getattr(action, "record_speed", 1.0) or 1.0))
            reps = max(1, action.repeat)
            desc = action.description or "Recorded Gesture Replay"

            if not rec_events:
                self._log(f"⚠️ [{action_index+1}] {desc}: No recorded events found — routing to Failure Action.")
                fail_act = getattr(action, "on_failure", FAIL_SKIP)
                if fail_act == FAIL_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
                elif fail_act == FAIL_RESTART:
                    return ("restart", 0)
                elif fail_act == FAIL_STOP:
                    return ("stop", None)
                return ("next", action_index + 1)

            dur_s = float(rec_events[-1].get("t", 0.0))
            self._log(f"🔴 [{action_index+1}] Replaying '{desc}' ({len(rec_events)} events, {dur_s:.2f}s @ {rec_speed:g}x, x{reps})...")

            from gesture_recorder import replay_recorded_events
            res = replay_recorded_events(
                events=rec_events,
                speed=rec_speed,
                repeat=reps,
                stop_event=self.stop_event,
                pause_event=self.pause_event,
                logger_fn=self._log
            )

            if res.get("stopped"):
                return ("stop", None)

            # Delay to next op
            delay = action.delay_to_next
            if action.randomize_time > 0:
                delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
            delay = max(0.05, delay)
            el = 0.0
            while el < delay:
                if self.stop_event.is_set():
                    return ("stop", None)
                if getattr(self, "emergency_restart_requested", False):
                    self.emergency_restart_requested = False
                    return ("restart", 0)
                if not self.pause_event.is_set():
                    time.sleep(0.1)
                    continue
                chunk = min(0.05, delay - el)
                time.sleep(chunk)
                el += chunk

            if res.get("success"):
                succ = getattr(action, "on_success", SUCCESS_NEXT)
                if succ == SUCCESS_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
                elif succ == SUCCESS_RESTART:
                    return ("restart", 0)
                elif succ == SUCCESS_STOP:
                    return ("stop", None)
                return ("next", action_index + 1)
            else:
                fail_act = getattr(action, "on_failure", FAIL_SKIP)
                if fail_act == FAIL_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
                elif fail_act == FAIL_RESTART:
                    return ("restart", 0)
                elif fail_act == FAIL_STOP:
                    return ("stop", None)
                return ("next", action_index + 1)

        # ── Zoom Out Action (Ctrl + Minus) ──
        if action.click_type == "zoom_out":
            if action.check_focus and not is_common and not check_bluestacks_focus():
                self._log("⚠️ BlueStacks not focused for zoom_out — waiting briefly...")
                time.sleep(0.3)
            reps = max(1, action.repeat)
            desc = action.description or "Zoom Out"
            self._log(f"🔍 [{action_index+1}] {desc} (Ctrl + Minus x{reps})")
            send_hotkey_ctrl_minus(repeat=reps)
            delay = action.delay_to_next
            if action.randomize_time > 0:
                delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
            delay = max(0.1, delay)
            el = 0.0
            while el < delay:
                if self.stop_event.is_set():
                    return ("stop", None)
                if not self.pause_event.is_set():
                    time.sleep(0.1)
                    continue
                chunk = min(0.05, delay - el)
                time.sleep(chunk)
                el += chunk

            succ = getattr(action, "on_success", SUCCESS_NEXT)
            if succ == SUCCESS_JUMP:
                return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
            elif succ == SUCCESS_RESTART:
                return ("restart", 0)
            elif succ == SUCCESS_STOP:
                return ("stop", None)
            return ("next", action_index + 1)

        # ── Read / Track Loot Action (pure scan, no click) ──
        if action.click_type in ("read_loot", "track_loot"):
            if is_common:
                desc = action.description or "Read / Track Loot"
                self._log(f"ℹ️ [{action_index+1}] {desc}: Skipped (Common mode active - zero CoC tracking)")
                return ("next", action_index + 1)
            desc = action.description or "Read / Track Loot"
            self._log(f"📊 [{action_index+1}] {desc} — Scanning resources...")
            if hasattr(self, "loot_tracker") and not self.loot_tracker.is_active:
                self.loot_tracker.start_session()
            self._wait_and_update_loot(iteration=self.loot_tracker.runs_completed + 1, max_wait_sec=10.0)

            # Auto Wall Dump Check (Trial Feature)
            if self._check_and_run_auto_wall_dump(action_index=action_index) or getattr(self, "wall_dump_executed", False):
                self.wall_dump_executed = False
                return ("restart", 0)
            delay = max(0.1, action.delay_to_next)
            el = 0.0
            while el < delay:
                if self.stop_event.is_set():
                    return ("stop", None)
                if getattr(self, "emergency_restart_requested", False):
                    self.emergency_restart_requested = False
                    return ("restart", 0)
                if not self.pause_event.is_set():
                    time.sleep(0.1)
                    continue
                chunk = min(0.05, delay - el)
                time.sleep(chunk)
                el += chunk

            succ = getattr(action, "on_success", SUCCESS_NEXT)
            if succ == SUCCESS_JUMP:
                return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
            elif succ == SUCCESS_RESTART:
                return ("restart", 0)
            elif succ == SUCCESS_STOP:
                return ("stop", None)
            return ("next", action_index + 1)

        # ── Camera Drag / Pan Action ──
        if action.click_type == "drag":
            checks_config = self._build_checks_config(action)
            result = run_pre_click_checks(action.x, action.y, checks_config)
            if not result.passed:
                outcome = self._handle_check_failure(action, result)
                if outcome == "stop":
                    return ("stop", None)
                elif outcome == "restart":
                    return ("restart", 0)
                elif outcome == "skip":
                    return ("next", action_index + 1)
                elif isinstance(outcome, tuple) and outcome[0] == "jump":
                    return outcome

            if action.check_focus and not is_common and not check_bluestacks_focus():
                self._log("⚠️ BlueStacks not focused for drag — waiting briefly...")
                time.sleep(0.3)
            dx_end = getattr(action, "drag_to_x", action.x)
            dy_end = getattr(action, "drag_to_y", action.y + 500)
            desc = action.description or "Camera Drag"
            reps = max(1, getattr(action, "repeat", 1))
            self._log(f"↔ [{action_index+1}] {desc}: Dragging from ({action.x},{action.y}) to ({dx_end},{dy_end}) (x{reps})")
            for rep_i in range(reps):
                if self.stop_event.is_set():
                    return ("stop", None)
                while not self.pause_event.is_set():
                    if self.stop_event.is_set():
                        return ("stop", None)
                    time.sleep(0.1)
                try:
                    if self.human_mode:
                        drag_with_curve(action.x, action.y, dx_end, dy_end, speed=self.movement_speed)
                    else:
                        from input_sender import mouse_down, mouse_up
                        try:
                            set_cursor_pos(action.x, action.y)
                            mouse_down(action.x, action.y)
                            time.sleep(0.08)
                            set_cursor_pos(dx_end, dy_end)
                            time.sleep(0.08)
                        finally:
                            mouse_up(dx_end, dy_end)
                except Exception as e:
                    self._log(f"❌ Drag error: {e}")
                    try:
                        from input_sender import mouse_up
                        mouse_up(dx_end, dy_end)
                    except Exception:
                        pass
                if rep_i < reps - 1:
                    time.sleep(0.15)
            delay = action.delay_to_next
            if action.randomize_time > 0:
                delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
            delay = max(0.1, delay)
            el = 0.0
            while el < delay:
                if self.stop_event.is_set():
                    return ("stop", None)
                if getattr(self, "emergency_restart_requested", False):
                    self.emergency_restart_requested = False
                    return ("restart", 0)
                if not self.pause_event.is_set():
                    time.sleep(0.1)
                    continue
                chunk = min(0.05, delay - el)
                time.sleep(chunk)
                el += chunk

            succ = getattr(action, "on_success", SUCCESS_NEXT)
            if succ == SUCCESS_JUMP:
                return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
            elif succ == SUCCESS_RESTART:
                return ("restart", 0)
            elif succ == SUCCESS_STOP:
                return ("stop", None)
            return ("next", action_index + 1)

        # ── Find Cheapest Wall (Gold) Action ──
        if action.click_type in ("find_wall_gold", "wall_gold", "cheapest_wall_gold"):
            desc = action.description or "Find Cheapest Wall (Gold)"
            self._log(f"🪙 [{action_index+1}] {desc} — Scrolling Builder Menu list and selecting cheapest Gold wall...")
            res = self.find_cheapest_wall_gold(select=True, auto_open=True, scroll=True)
            if res:
                lvl_info = f"Level {res.get('detected_level')}" if res.get('detected_level') else f"Rank #{res.get('rank')}"
                self._log(f"✅ [{action_index+1}] {desc}: Selected {lvl_info} (Rank #{res.get('rank')}) on base.")
                delay = action.delay_to_next
                if action.randomize_time > 0:
                    delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
                delay = max(0.05, delay)
                el = 0.0
                while el < delay:
                    if self.stop_event.is_set():
                        return ("stop", None)
                    if getattr(self, "emergency_restart_requested", False):
                        self.emergency_restart_requested = False
                        return ("restart", 0)
                    if not self.pause_event.is_set():
                        time.sleep(0.1)
                        continue
                    chunk = min(0.05, delay - el)
                    time.sleep(chunk)
                    el += chunk

                succ = getattr(action, "on_success", SUCCESS_NEXT)
                if succ == SUCCESS_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
                elif succ == SUCCESS_RESTART:
                    return ("restart", 0)
                elif succ == SUCCESS_STOP:
                    return ("stop", None)
                return ("next", action_index + 1)
            else:
                self._log(f"⚠️ [{action_index+1}] {desc}: Failed to find or select Gold wall tier.")
                fail = getattr(action, "on_failure", FAIL_SKIP)
                if fail == FAIL_SKIP:
                    return ("next", action_index + 1)
                elif fail == FAIL_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
                elif fail == FAIL_PAUSE_BEEP:
                    res = self._pause_sequence(reason="Wall search failure")
                    if res == "stop":
                        return ("stop", None)
                    return ("next", action_index + 1)
                elif fail == FAIL_BEEP_ONLY:
                    if getattr(self, "beep_enabled", True):
                        beep_async(beep_warning, count=1, freq=800, duration_ms=300)
                    return ("next", action_index + 1)
                elif fail == FAIL_WAIT_RETRY:
                    timeout = getattr(action, "wait_timeout", 0.0)
                    t_action = getattr(action, "timeout_action", "jump")
                    if timeout > 0:
                        start_w = time.time()
                        found = None
                        while not self.stop_event.is_set() and (time.time() - start_w) < timeout:
                            if not self.pause_event.is_set():
                                time.sleep(0.1)
                                continue
                            time.sleep(max(0.5, action.delay_to_next))
                            found = self.find_cheapest_wall_gold(select=True, auto_open=True, scroll=True)
                            if found:
                                break
                        if found:
                            return ("next", action_index + 1)
                        self._log(f"⏱ Timeout ({int(timeout)}s) reached waiting for Gold wall. Executing Timeout Action...")
                        if t_action == "jump":
                            return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Timeout")
                        elif t_action == "restart":
                            return ("restart", 0)
                        elif t_action == "stop":
                            return ("stop", None)
                        return ("next", action_index + 1)
                    else:
                        delay = max(0.2, action.delay_to_next)
                        time.sleep(delay)
                        return ("jump", action_index)
                return ("next", action_index + 1)

        # ── Find Cheapest Wall (Elixir) Action ──
        if action.click_type in ("find_wall_elixir", "wall_elixir", "cheapest_wall_elixir"):
            desc = action.description or "Find Cheapest Wall (Elixir)"
            self._log(f"🧪 [{action_index+1}] {desc} — Scrolling Builder Menu list and selecting cheapest Elixir wall...")
            is_h = (getattr(self, "village_mode", "home") == "home")
            min_c = 20000 if is_h else 400000
            res = self.find_cheapest_wall_elixir(min_cost=min_c, select=True, auto_open=True, scroll=True)
            if res:
                lvl_info = f"Level {res.get('detected_level')}" if res.get('detected_level') else f"Rank #{res.get('rank')}"
                price_str = f" ({res.get('price', 0):,} cost)" if res.get("price") else ""
                self._log(f"✅ [{action_index+1}] {desc}: Selected {lvl_info}{price_str} on base.")
                delay = action.delay_to_next
                if action.randomize_time > 0:
                    delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
                delay = max(0.05, delay)
                el = 0.0
                while el < delay:
                    if self.stop_event.is_set():
                        return ("stop", None)
                    if getattr(self, "emergency_restart_requested", False):
                        self.emergency_restart_requested = False
                        return ("restart", 0)
                    if not self.pause_event.is_set():
                        time.sleep(0.1)
                        continue
                    chunk = min(0.05, delay - el)
                    time.sleep(chunk)
                    el += chunk

                succ = getattr(action, "on_success", SUCCESS_NEXT)
                if succ == SUCCESS_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
                elif succ == SUCCESS_RESTART:
                    return ("restart", 0)
                elif succ == SUCCESS_STOP:
                    return ("stop", None)
                return ("next", action_index + 1)
            else:
                self._log(f"⚠️ [{action_index+1}] {desc}: No wall tier supporting Elixir upgrades (>= 400k) found.")
                fail = getattr(action, "on_failure", FAIL_SKIP)
                if fail == FAIL_SKIP:
                    return ("next", action_index + 1)
                elif fail == FAIL_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
                elif fail == FAIL_PAUSE_BEEP:
                    res = self._pause_sequence(reason="Elixir wall search failure")
                    if res == "stop":
                        return ("stop", None)
                    return ("next", action_index + 1)
                elif fail == FAIL_BEEP_ONLY:
                    if getattr(self, "beep_enabled", True):
                        beep_async(beep_warning, count=1, freq=800, duration_ms=300)
                    return ("next", action_index + 1)
                elif fail == FAIL_WAIT_RETRY:
                    timeout = getattr(action, "wait_timeout", 0.0)
                    t_action = getattr(action, "timeout_action", "jump")
                    if timeout > 0:
                        start_w = time.time()
                        found = None
                        while not self.stop_event.is_set() and (time.time() - start_w) < timeout:
                            if not self.pause_event.is_set():
                                time.sleep(0.1)
                                continue
                            time.sleep(max(0.5, action.delay_to_next))
                            found = self.find_cheapest_wall_elixir(min_cost=400000, select=True, auto_open=True, scroll=True)
                            if found:
                                break
                        if found:
                            return ("next", action_index + 1)
                        self._log(f"⏱ Timeout ({int(timeout)}s) reached waiting for Elixir wall. Executing Timeout Action...")
                        if t_action == "jump":
                            return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Timeout")
                        elif t_action == "restart":
                            return ("restart", 0)
                        elif t_action == "stop":
                            return ("stop", None)
                        return ("next", action_index + 1)
                    else:
                        delay = max(0.2, action.delay_to_next)
                        time.sleep(delay)
                        return ("jump", action_index)
                return ("next", action_index + 1)

        # ── Priority Upgrade Selection (Buildings, Troops, Pets) ──
        if action.click_type in (
            "upgrade_priority_building", "priority_building",
            "upgrade_priority_troop", "priority_troop",
            "upgrade_priority_pet", "priority_pet"
        ):
            category = "buildings"
            if "troop" in action.click_type:
                category = "troops"
            elif "pet" in action.click_type:
                category = "pets"

            desc = action.description or f"Select Priority {category.title()}"
            act_slot = getattr(action, "account_slot", None)
            if act_slot and str(act_slot).strip().isdigit() and int(act_slot) in (1, 2, 3, 4, 5):
                slot = int(act_slot)
            else:
                # 1. Check UI combobox if available
                slot = None
                if hasattr(self, "account_var"):
                    val = self.account_var.get()
                    if val.startswith("Slot "):
                        try:
                            slot = int(val.split(":")[0].replace("Slot", "").strip())
                        except Exception:
                            pass
                # 2. Check config/active_account.json
                if slot is None or slot not in (1, 2, 3, 4, 5):
                    slot = self._load_active_account_slot()
                # 3. Fallback to current_account_slot or 1
                if slot is None or slot not in (1, 2, 3, 4, 5):
                    slot = getattr(self, "current_account_slot", 1)

            # Ensure runtime synchronization across all modules
            self.current_account_slot = slot
            self._save_active_account_slot(slot)

            acc_name = f"Slot {slot}"
            acc_th = "?"
            try:
                from brain.priority_manager import PriorityManager
                pm = PriorityManager()
                acc_info = pm.data.get("accounts", {}).get(str(slot), {})
                acc_name = acc_info.get("name", acc_name)
                acc_th = pm.get_account_th(str(slot))
            except Exception:
                pass

            self._log(f"🎯 [{action_index+1}] {desc} — Locating top priority {category} for Slot {slot} ({acc_name} - TH{acc_th})...")
            auto_open = getattr(action, "auto_open", True)
            if category == "troops":
                if not hasattr(self, "army_lab_scanner") or self.army_lab_scanner is None:
                    from builder_vision import ArmyLabVisionScanner
                    self.army_lab_scanner = ArmyLabVisionScanner(stop_event=self.stop_event, logger=self._log)
                res = self.army_lab_scanner.select_priority_troop(slot_index=slot, auto_open=auto_open)
            elif category == "pets":
                if not hasattr(self, "hero_pet_scanner") or self.hero_pet_scanner is None:
                    from builder_vision import HeroPetVisionScanner
                    self.hero_pet_scanner = HeroPetVisionScanner(stop_event=self.stop_event, logger=self._log)
                res = self.hero_pet_scanner.select_priority_pet(slot_index=slot, auto_open=auto_open)
            else:
                if not hasattr(self, "building_hero_scanner") or self.building_hero_scanner is None:
                    from builder_vision import BuildingHeroVisionScanner
                    self.building_hero_scanner = BuildingHeroVisionScanner(stop_event=self.stop_event, logger=self._log)
                res = self.building_hero_scanner.select_priority_building(slot_index=slot, auto_open=auto_open)
            if res and res.get("success"):
                t_name = res.get("matched_name", res.get("target", "Target"))
                t_lvl = f" ➔ Lvl {res.get('target_level')}" if res.get("target_level") else ""
                self._log(f"✅ [{action_index+1}] {desc}: Selected '{t_name}'{t_lvl} in menu (Ready for confirmation click).")
                delay = action.delay_to_next
                if action.randomize_time > 0:
                    delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
                delay = max(0.05, delay)
                el = 0.0
                while el < delay:
                    if self.stop_event.is_set():
                        return ("stop", None)
                    if getattr(self, "emergency_restart_requested", False):
                        self.emergency_restart_requested = False
                        return ("restart", 0)
                    if not self.pause_event.is_set():
                        time.sleep(0.1)
                        continue
                    chunk = min(0.05, delay - el)
                    time.sleep(chunk)
                    el += chunk

                succ = getattr(action, "on_success", SUCCESS_NEXT)
                if succ == SUCCESS_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
                elif succ == SUCCESS_RESTART:
                    return ("restart", 0)
                elif succ == SUCCESS_STOP:
                    return ("stop", None)
                return ("next", action_index + 1)
            else:
                err_msg = res.get("error", "Priority upgrade target not found") if res else "Unknown vision error"
                self._log(f"⚠️ [{action_index+1}] {desc}: {err_msg}")
                fail = getattr(action, "on_failure", FAIL_SKIP)
                if fail == FAIL_SKIP:
                    return ("next", action_index + 1)
                elif fail == FAIL_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
                elif fail == FAIL_PAUSE_BEEP:
                    res = self._pause_sequence(reason=f"Priority {category} selection failure")
                    if res == "stop":
                        return ("stop", None)
                    return ("next", action_index + 1)
                elif fail == FAIL_BEEP_ONLY:
                    if getattr(self, "beep_enabled", True):
                        beep_async(beep_warning, count=1, freq=800, duration_ms=300)
                    return ("next", action_index + 1)
                elif fail == FAIL_WAIT_RETRY:
                    delay = max(0.2, action.delay_to_next)
                    time.sleep(delay)
                    return ("jump", action_index)
                return ("next", action_index + 1)

        # ── Record Info Action (Collect Written Info Cards) ──
        if action.click_type in ("record_info", "collect_info", "scan_info"):
            desc = action.description or "Record Info Cards"
            bx1 = getattr(action, "box_x1", 0)
            by1 = getattr(action, "box_y1", 0)
            bx2 = getattr(action, "box_x2", 0)
            by2 = getattr(action, "box_y2", 0)
            if bx1 == 0 and bx2 == 0 and getattr(action, "drag_to_x", 0) > 0:
                bx1, by1 = action.x, action.y
                bx2, by2 = action.drag_to_x, action.drag_to_y

            box = (bx1, by1, bx2, by2) if (bx2 > bx1 and by2 > by1) else None
            max_s = getattr(action, "max_scrolls", getattr(action, "repeat", 40)) or 40
            v_mode = getattr(action, "village_mode", "auto")
            v_param = None if v_mode in ("auto", "", "none") else ("builder" if "builder" in v_mode.lower() else "home")
            v_lbl = f" [{v_param.replace('_', ' ').title()}]" if v_param else ""

            box_str = f" in Box ({bx1}, {by1})➔({bx2}, {by2})" if box else " (Builder Menu)"
            self._log(f"📋 [{action_index+1}] {desc}{v_lbl} — Recording info cards{box_str} (small slow scrolls up to {max_s} times)...")

            cards = self.record_info(box=box, max_scrolls=max_s, village=v_param)
            if cards:
                self._log(f"✅ [{action_index+1}] {desc}: Successfully recorded {len(cards)} card(s).")
                for c_idx, c in enumerate(cards[:5]):
                    c_name = c.get("name", "Unknown")
                    c_sub = f" ({c.get('subtitle')})" if c.get("subtitle") else ""
                    c_cost = f"{c.get('cost', 0):,} {c.get('resource', '')}".strip() if c.get("cost") else "N/A"
                    c_time = f"[{c.get('time', '')}]" if c.get("time") else ""
                    self._log(f"   • Card #{c_idx+1}: {c_name}{c_sub} | Cost: {c_cost} | Time: {c_time}")
                if len(cards) > 5:
                    self._log(f"   ... and {len(cards) - 5} more cards (saved to logs/recorded_info.json)")

                delay = action.delay_to_next
                if action.randomize_time > 0:
                    delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
                delay = max(0.05, delay)
                el = 0.0
                while el < delay:
                    if self.stop_event.is_set():
                        return ("stop", None)
                    if getattr(self, "emergency_restart_requested", False):
                        self.emergency_restart_requested = False
                        return ("restart", 0)
                    if not self.pause_event.is_set():
                        time.sleep(0.1)
                        continue
                    chunk = min(0.05, delay - el)
                    time.sleep(chunk)
                    el += chunk

                succ = getattr(action, "on_success", SUCCESS_NEXT)
                if succ == SUCCESS_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
                elif succ == SUCCESS_RESTART:
                    return ("restart", 0)
                elif succ == SUCCESS_STOP:
                    return ("stop", None)
                return ("next", action_index + 1)
            else:
                self._log(f"⚠️ [{action_index+1}] {desc}: No info cards could be recorded.")
                fail = getattr(action, "on_failure", FAIL_SKIP)
                if fail == FAIL_SKIP:
                    return ("next", action_index + 1)
                elif fail == FAIL_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
                elif fail == FAIL_PAUSE_BEEP:
                    res = self._pause_sequence(reason="Record info failure")
                    if res == "stop":
                        return ("stop", None)
                    return ("next", action_index + 1)
                elif fail == FAIL_BEEP_ONLY:
                    if getattr(self, "beep_enabled", True):
                        beep_async(beep_warning, count=1, freq=800, duration_ms=300)
                    return ("next", action_index + 1)
                elif fail == FAIL_WAIT_RETRY:
                    timeout = getattr(action, "wait_timeout", 0.0)
                    t_action = getattr(action, "timeout_action", "jump")
                    if timeout > 0:
                        start_w = time.time()
                        found = None
                        while not self.stop_event.is_set() and (time.time() - start_w) < timeout:
                            if not self.pause_event.is_set():
                                time.sleep(0.1)
                                continue
                            time.sleep(max(0.5, action.delay_to_next))
                            found = self.record_info(box=box, max_scrolls=max_s, village=v_param)
                            if found:
                                break
                        if found:
                            return ("next", action_index + 1)
                        self._log(f"⏱ Timeout ({int(timeout)}s) reached waiting for Record Info cards. Executing Timeout Action...")
                        if t_action == "jump":
                            return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Timeout")
                        elif t_action == "restart":
                            return ("restart", 0)
                        elif t_action == "stop":
                            return ("stop", None)
                        return ("next", action_index + 1)
                    else:
                        delay = max(0.2, action.delay_to_next)
                        time.sleep(delay)
                        return ("jump", action_index)
                return ("next", action_index + 1)

        # ── Read & Copy Numerical Code Action (Clipboard Extractor) ──
        if action.click_type in ("read_code", "copy_code", "read_and_copy_code"):
            desc = action.description or "Read & Copy Code"
            bx1 = getattr(action, "box_x1", 0)
            by1 = getattr(action, "box_y1", 0)
            bx2 = getattr(action, "box_x2", 0)
            by2 = getattr(action, "box_y2", 0)
            if bx1 == 0 and bx2 == 0 and getattr(action, "drag_to_x", 0) > 0:
                bx1, by1 = action.x, action.y
                bx2, by2 = action.drag_to_x, action.drag_to_y

            if bx2 <= bx1 or by2 <= by1:
                if action.x > 0 and action.y > 0:
                    bx1 = max(0, action.x - 150)
                    by1 = max(0, action.y - 30)
                    bx2 = action.x + 150
                    by2 = action.y + 30
                else:
                    bx1, by1, bx2, by2 = (0, 0, 500, 100)

            box = (bx1, by1, bx2, by2)
            self._log(f"🔢 [{action_index+1}] {desc} — Scanning screen box ({bx1}, {by1}) ➔ ({bx2}, {by2}) for numerical code...")

            from code_reader import read_code_from_box
            res = read_code_from_box(box)
            code = res.get("code")

            if not code:
                timeout = getattr(action, "wait_timeout", 0.0)
                if timeout > 0:
                    start_w = time.time()
                    self._log(f"⏳ [{action_index+1}] Code not yet visible. Waiting up to {int(timeout)}s for code to appear...")
                    while not self.stop_event.is_set() and (time.time() - start_w) < timeout:
                        if not self.pause_event.is_set():
                            time.sleep(0.1)
                            continue
                        time.sleep(max(0.5, min(1.5, action.delay_to_next)))
                        res = read_code_from_box(box)
                        code = res.get("code")
                        if code:
                            break

            if code:
                raw_text = res.get("raw_text", "")
                self._log(f"📋 [{action_index+1}] {desc} — Extracted numerical code '{code}' and copied to clipboard! (Raw: '{raw_text}')")

                delay = action.delay_to_next
                if action.randomize_time > 0:
                    delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
                delay = max(0.05, delay)
                el = 0.0
                while el < delay:
                    if self.stop_event.is_set():
                        return ("stop", None)
                    if getattr(self, "emergency_restart_requested", False):
                        self.emergency_restart_requested = False
                        return ("restart", 0)
                    if not self.pause_event.is_set():
                        time.sleep(0.1)
                        continue
                    chunk = min(0.05, delay - el)
                    time.sleep(chunk)
                    el += chunk

                succ = getattr(action, "on_success", SUCCESS_NEXT)
                if succ == SUCCESS_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
                elif succ == SUCCESS_RESTART:
                    return ("restart", 0)
                elif succ == SUCCESS_STOP:
                    return ("stop", None)
                return ("next", action_index + 1)
            else:
                err_msg = res.get("error", "No numerical code detected")
                self._log(f"⚠️ [{action_index+1}] {desc}: {err_msg}")
                fail = getattr(action, "on_failure", FAIL_WAIT_RETRY)
                if fail == FAIL_SKIP:
                    return ("next", action_index + 1)
                elif fail == FAIL_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
                elif fail == FAIL_PAUSE_BEEP:
                    res_p = self._pause_sequence(reason="Read code failure")
                    if res_p == "stop":
                        return ("stop", None)
                    return ("next", action_index + 1)
                elif fail == FAIL_BEEP_ONLY:
                    if getattr(self, "beep_enabled", True):
                        beep_async(beep_warning, count=1, freq=800, duration_ms=300)
                    return ("next", action_index + 1)
                elif fail == FAIL_WAIT_RETRY:
                    timeout = getattr(action, "wait_timeout", 0.0)
                    t_action = getattr(action, "timeout_action", "jump")
                    if timeout > 0:
                        self._log(f"⏱ Timeout ({int(timeout)}s) reached waiting for numerical code. Executing Timeout Action...")
                        if t_action == "jump":
                            return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Timeout")
                        elif t_action == "restart":
                            return ("restart", 0)
                        elif t_action == "stop":
                            return ("stop", None)
                        return ("next", action_index + 1)
                    else:
                        delay = max(0.2, action.delay_to_next)
                        time.sleep(delay)
                        return ("jump", action_index)
                return ("next", action_index + 1)

        # ── Setting Action (Find Described Box / Element on Screen or DOM and Click It) ──
        if action.click_type in ("setting", "setting_action", "settings"):
            desc = action.description or "Setting Find & Click"
            query = getattr(action, "setting_query", "720P | Smart Ratio | 5s") or "720P | Smart Ratio | 5s"
            strategy = getattr(action, "setting_strategy", "auto") or "auto"
            click_target = getattr(action, "setting_click_target", "center") or "center"

            bx1 = getattr(action, "box_x1", 0)
            by1 = getattr(action, "box_y1", 0)
            bx2 = getattr(action, "box_x2", 0)
            by2 = getattr(action, "box_y2", 0)
            if bx1 == 0 and bx2 == 0 and getattr(action, "drag_to_x", 0) > 0:
                bx1, by1 = action.x, action.y
                bx2, by2 = action.drag_to_x, action.drag_to_y

            box = (bx1, by1, bx2, by2) if (bx2 > bx1 and by2 > by1) else None
            box_str = f" in Box ({bx1}, {by1})➔({bx2}, {by2})" if box else " (Full Screen / Browser)"
            self._log(f"⚙️ [{action_index+1}] {desc} — Locating described box '{query}' (strategy: {strategy}){box_str}...")

            from setting_finder import find_and_locate_setting_box
            res = find_and_locate_setting_box(query, search_box=box, strategy=strategy, click_target=click_target)
            found = res.get("found", False)

            if not found:
                timeout = getattr(action, "wait_timeout", 0.0)
                if timeout > 0:
                    start_w = time.time()
                    self._log(f"⏳ [{action_index+1}] Setting box not yet visible. Waiting up to {int(timeout)}s...")
                    while not self.stop_event.is_set() and (time.time() - start_w) < timeout:
                        if not self.pause_event.is_set():
                            time.sleep(0.1)
                            continue
                        time.sleep(max(0.4, min(1.2, action.delay_to_next)))
                        res = find_and_locate_setting_box(query, search_box=box, strategy=strategy, click_target=click_target)
                        found = res.get("found", False)
                        if found:
                            break

            if found:
                click_x = res["click_x"]
                click_y = res["click_y"]
                strat_used = res.get("strategy_used", strategy)
                conf = res.get("confidence", 1.0)
                bounds = res.get("box", (0, 0, 0, 0))
                self._log(f"🎯 [{action_index+1}] {desc} — Found box at {bounds} via {strat_used.upper()} (conf: {conf:.2f}). Clicking target ({click_x}, {click_y}) [{click_target}]...")

                # Apply click randomization / human movement if enabled
                if self.human_mode:
                    move_with_overshoot(
                        click_x, click_y,
                        overshoot_chance=self.overshoot_chance,
                        speed=self.movement_speed
                    )
                else:
                    set_cursor_pos(click_x, click_y)

                btn_type = getattr(action, "button", "left") or "left"
                if btn_type == "double":
                    send_double_click(click_x, click_y)
                else:
                    send_click(click_x, click_y, button=btn_type)

                # Delay after click
                delay = action.delay_to_next
                if action.randomize_time > 0:
                    delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
                delay = max(0.05, delay)
                el = 0.0
                while el < delay:
                    if self.stop_event.is_set():
                        return ("stop", None)
                    if getattr(self, "emergency_restart_requested", False):
                        self.emergency_restart_requested = False
                        return ("restart", 0)
                    if not self.pause_event.is_set():
                        time.sleep(0.1)
                        continue
                    chunk = min(0.05, delay - el)
                    time.sleep(chunk)
                    el += chunk

                succ = getattr(action, "on_success", SUCCESS_NEXT)
                if succ == SUCCESS_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
                elif succ == SUCCESS_RESTART:
                    return ("restart", 0)
                elif succ == SUCCESS_STOP:
                    return ("stop", None)
                return ("next", action_index + 1)
            else:
                err_msg = res.get("error", "Described setting box not found")
                self._log(f"⚠️ [{action_index+1}] {desc}: {err_msg}")
                fail = getattr(action, "on_failure", FAIL_WAIT_RETRY)
                if fail == FAIL_SKIP:
                    return ("next", action_index + 1)
                elif fail == FAIL_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
                elif fail == FAIL_PAUSE_BEEP:
                    res_p = self._pause_sequence(reason="Setting element not found")
                    if res_p == "stop":
                        return ("stop", None)
                    return ("next", action_index + 1)
                elif fail == FAIL_BEEP_ONLY:
                    if getattr(self, "beep_enabled", True):
                        beep_async(beep_warning, count=1, freq=800, duration_ms=300)
                    return ("next", action_index + 1)
                elif fail == FAIL_WAIT_RETRY:
                    timeout = getattr(action, "wait_timeout", 0.0)
                    t_action = getattr(action, "timeout_action", "jump")
                    if timeout > 0:
                        self._log(f"⏱ Timeout ({int(timeout)}s) reached waiting for setting box. Executing Timeout Action...")
                        if t_action == "jump":
                            return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Timeout")
                        elif t_action == "restart":
                            return ("restart", 0)
                        elif t_action == "stop":
                            return ("stop", None)
                        return ("next", action_index + 1)
                    else:
                        delay = max(0.2, action.delay_to_next)
                        time.sleep(delay)
                        return ("jump", action_index)
                return ("next", action_index + 1)

        # ── Builder Status Action (Read Active Builders & Remaining Time) ──
        if action.click_type in ("builder_status", "read_builder_status", "scan_builder_status"):
            desc = action.description or "Read Builder Status"
            bx1 = getattr(action, "box_x1", 0)
            by1 = getattr(action, "box_y1", 0)
            bx2 = getattr(action, "box_x2", 0)
            by2 = getattr(action, "box_y2", 0)
            if bx1 == 0 and bx2 == 0 and getattr(action, "drag_to_x", 0) > 0:
                bx1, by1 = action.x, action.y
                bx2, by2 = action.drag_to_x, action.drag_to_y

            box = (bx1, by1, bx2, by2) if (bx2 > bx1 and by2 > by1) else None
            v_mode = getattr(action, "village_mode", "auto")
            v_param = None if v_mode in ("auto", "", "none") else ("builder" if "builder" in v_mode.lower() else "home")
            v_lbl = f" [{v_param.replace('_', ' ').title()}]" if v_param else ""
            box_str = f" in Box ({bx1}, {by1})➔({bx2}, {by2})" if box else " (Auto Banner Scan)"
            self._log(f"🔨 [{action_index+1}] {desc}{v_lbl} — Scanning ongoing upgrades{box_str}...")

            rows = self.get_builder_status(box=box, village=v_param)
            if rows:
                self._log(f"✅ [{action_index+1}] {desc}: Detected {len(rows)} active builder(s).")
                for r_idx, u in enumerate(rows):
                    b_name = u.get("building", "Unknown")
                    b_time = u.get("time_remaining", "N/A")
                    app_str = " [Apprentice]" if u.get("has_apprentice") else ""
                    self._log(f"   • Builder #{r_idx+1}: {b_name}{app_str} | Remaining: {b_time}")

                delay = action.delay_to_next
                if action.randomize_time > 0:
                    delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
                delay = max(0.05, delay)
                el = 0.0
                while el < delay:
                    if self.stop_event.is_set():
                        return ("stop", None)
                    if getattr(self, "emergency_restart_requested", False):
                        self.emergency_restart_requested = False
                        return ("restart", 0)
                    if not self.pause_event.is_set():
                        time.sleep(0.1)
                        continue
                    chunk = min(0.05, delay - el)
                    time.sleep(chunk)
                    el += chunk

                succ = getattr(action, "on_success", SUCCESS_NEXT)
                if succ == SUCCESS_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
                elif succ == SUCCESS_RESTART:
                    return ("restart", 0)
                elif succ == SUCCESS_STOP:
                    return ("stop", None)
                return ("next", action_index + 1)
            else:
                self._log(f"⚠️ [{action_index+1}] {desc}: No active builders detected.")
                fail = getattr(action, "on_failure", FAIL_SKIP)
                if fail == FAIL_SKIP:
                    return ("next", action_index + 1)
                elif fail == FAIL_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
                elif fail == FAIL_PAUSE_BEEP:
                    res = self._pause_sequence(reason="Builder status failure")
                    if res == "stop":
                        return ("stop", None)
                    return ("next", action_index + 1)
                elif fail == FAIL_BEEP_ONLY:
                    if getattr(self, "beep_enabled", True):
                        beep_async(beep_warning, count=1, freq=800, duration_ms=300)
                    return ("next", action_index + 1)
                elif fail == FAIL_WAIT_RETRY:
                    timeout = getattr(action, "wait_timeout", 0.0)
                    t_action = getattr(action, "timeout_action", "jump")
                    if timeout > 0:
                        start_w = time.time()
                        found = None
                        while not self.stop_event.is_set() and (time.time() - start_w) < timeout:
                            if not self.pause_event.is_set():
                                time.sleep(0.1)
                                continue
                            time.sleep(max(0.5, action.delay_to_next))
                            found = self.get_builder_status(box=box, village=v_param)
                            if found:
                                break
                        if found:
                            return ("next", action_index + 1)
                        self._log(f"⏱ Timeout ({int(timeout)}s) reached waiting for Active Builders. Executing Timeout Action...")
                        if t_action == "jump":
                            return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Timeout")
                        elif t_action == "restart":
                            return ("restart", 0)
                        elif t_action == "stop":
                            return ("stop", None)
                        return ("next", action_index + 1)
                    else:
                        delay = max(0.2, action.delay_to_next)
                        time.sleep(delay)
                        return ("jump", action_index)
                return ("next", action_index + 1)

        # ── Upgrade Specific Building Action ──
        if action.click_type in ("upgrade a specific building", "upgrade_specific_building", "upgrade a specefic building", "upgrade_specific", "upgrade_building"):
            desc = action.description or "Upgrade Specific Building"
            target_b = getattr(action, "target_building", "").strip()

            is_placeholder = (
                not target_b or
                target_b.lower() in (
                    "upgrade a specific building",
                    "upgrade the specific building",
                    "upgrade a specefic building",
                    "upgrade the specefic building",
                    "upgrade_specific_building",
                    "upgrade_specific",
                    "upgrade a building",
                    "upgrade building",
                    "building",
                    "action",
                    ""
                ) or
                target_b.lower() == (action.description or "").lower().strip()
            )

            bx1 = getattr(action, "box_x1", 0)
            by1 = getattr(action, "box_y1", 0)
            bx2 = getattr(action, "box_x2", 0)
            by2 = getattr(action, "box_y2", 0)
            if bx1 == 0 and bx2 == 0 and getattr(action, "drag_to_x", 0) > 0:
                bx1, by1 = action.x, action.y
                bx2, by2 = action.drag_to_x, action.drag_to_y

            box = (bx1, by1, bx2, by2) if (bx2 > bx1 and by2 > by1) else None

            # If target_b is placeholder or box is None, attempt to load recent scan from logs/recorded_info.json
            rec_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "recorded_info.json")
            if (is_placeholder or box is None) and os.path.exists(rec_path):
                try:
                    with open(rec_path, "r", encoding="utf-8") as fp:
                        rec_data = json.load(fp)
                        rec_cards = rec_data.get("cards", [])
                        rec_box = rec_data.get("box")
                        if box is None and rec_box and len(rec_box) == 4:
                            box = tuple(rec_box)
                            self._log(f"📦 Inherited search box from recent scan: ({box[0]}, {box[1]})➔({box[2]}, {box[3]})")
                        if is_placeholder and rec_cards:
                            avail_cards = [c for c in rec_cards if c.get("name") and c["name"].strip() and c.get("status") == "Available"]
                            top_card = avail_cards[0] if avail_cards else rec_cards[0]
                            t_name = top_card.get("name", "Unknown")
                            t_sub = top_card.get("subtitle", "")
                            sub_str = f" {t_sub}" if t_sub and t_sub != "Available" else ""
                            t_cost = top_card.get("cost")
                            t_res = top_card.get("resource", "Gold")
                            cost_str = f" {int(t_cost):,} {t_res}" if t_cost is not None and isinstance(t_cost, (int, float)) else ""
                            target_b = f"{t_name}{sub_str}{cost_str}".strip()
                            self._log(f"🎯 Target building not specified — auto-selected top upgrade from recent scan: '{target_b}'")
                except Exception as e:
                    self._log(f"⚠️ Could not load recent scan for target selection: {e}")

            if not target_b or target_b.lower() in ("upgrade a specific building", "upgrade the specefic building", "building"):
                target_b = "Available"

            max_s = getattr(action, "max_scrolls", getattr(action, "repeat", 40)) or 40
            v_mode = getattr(action, "village_mode", "auto")
            v_param = None if v_mode in ("auto", "", "none") else ("builder" if "builder" in v_mode.lower() else "home")
            v_lbl = f" [{v_param.replace('_', ' ').title()}]" if v_param else ""

            box_str = f" in Box ({box[0]}, {box[1]})➔({box[2]}, {box[3]})" if box else " (Builder Menu)"
            self._log(f"🏗️ [{action_index+1}] {desc}{v_lbl} — Targeting: '{target_b}'{box_str}...")

            res = self.upgrade_specific_building(target_b, box=box, max_scrolls=max_s, village=v_param)
            if res and res.get("success"):
                b_name = res.get("building", target_b)
                b_cost = res.get("cost", "N/A")
                b_time = res.get("time", "N/A")
                self._log(f"✅ [{action_index+1}] {desc}: Successfully located & upgraded '{b_name}' | Cost: {b_cost} | Time: {b_time}")

                delay = action.delay_to_next
                if action.randomize_time > 0:
                    delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
                delay = max(0.05, delay)
                el = 0.0
                while el < delay:
                    if self.stop_event.is_set():
                        return ("stop", None)
                    if getattr(self, "emergency_restart_requested", False):
                        self.emergency_restart_requested = False
                        return ("restart", 0)
                    if not self.pause_event.is_set():
                        time.sleep(0.1)
                        continue
                    chunk = min(0.05, delay - el)
                    time.sleep(chunk)
                    el += chunk

                succ = getattr(action, "on_success", SUCCESS_NEXT)
                if succ == SUCCESS_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
                elif succ == SUCCESS_RESTART:
                    return ("restart", 0)
                elif succ == SUCCESS_STOP:
                    return ("stop", None)
                return ("next", action_index + 1)
            else:
                err_msg = res.get("error", "Building not found") if isinstance(res, dict) else "Building not found"
                self._log(f"⚠️ [{action_index+1}] {desc}: Could not upgrade '{target_b}': {err_msg}")
                fail = getattr(action, "on_failure", FAIL_SKIP)
                if fail == FAIL_SKIP:
                    return ("next", action_index + 1)
                elif fail == FAIL_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
                elif fail == FAIL_PAUSE_BEEP:
                    r_pause = self._pause_sequence(reason=f"Upgrade building failed: {err_msg}")
                    if r_pause == "stop":
                        return ("stop", None)
                    return ("next", action_index + 1)
                elif fail == FAIL_BEEP_ONLY:
                    if getattr(self, "beep_enabled", True):
                        beep_async(beep_warning, count=1, freq=800, duration_ms=300)
                    return ("next", action_index + 1)
                elif fail == FAIL_WAIT_RETRY:
                    timeout = getattr(action, "wait_timeout", 0.0)
                    t_action = getattr(action, "timeout_action", "jump")
                    if timeout > 0:
                        start_w = time.time()
                        found = None
                        while not self.stop_event.is_set() and (time.time() - start_w) < timeout:
                            if not self.pause_event.is_set():
                                time.sleep(0.1)
                                continue
                            time.sleep(max(0.5, action.delay_to_next))
                            found = self.upgrade_specific_building(target_b, box=box, max_scrolls=max_s, village=v_param)
                            if found and found.get("success"):
                                break
                        if found and found.get("success"):
                            return ("next", action_index + 1)
                        self._log(f"⏱ Timeout ({int(timeout)}s) reached waiting to upgrade '{target_b}'. Executing Timeout Action...")
                        if t_action == "jump":
                            return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Timeout")
                        elif t_action == "restart":
                            return ("restart", 0)
                        elif t_action == "stop":
                            return ("stop", None)
                        return ("next", action_index + 1)
                    else:
                        delay = max(0.2, action.delay_to_next)
                        time.sleep(delay)
                        return ("jump", action_index)
                return ("next", action_index + 1)

        # ── Capacity Limit Trigger Action (Condition Watch) ──
        if action.click_type in ("capacity_trigger", "wall_dump_trigger", "trigger_capacity", "limit_trigger"):
            desc = action.description or "Capacity Limit Trigger"

            # Always attempt live resource read for real-time drainage & trigger decisions
            res = None
            if hasattr(self, "_read_resources_safe"):
                try:
                    res = self._read_resources_safe()
                except Exception:
                    res = None
            if isinstance(res, dict) and res.get("success"):
                curr_gold = res.get("gold", 0) or 0
                curr_elixir = res.get("elixir", 0) or 0
                curr_dark = res.get("dark_elixir", 0) or 0
                if hasattr(self, "loot_tracker") and self.loot_tracker:
                    self.loot_tracker.current_gold = curr_gold
                    self.loot_tracker.current_elixir = curr_elixir
                    self.loot_tracker.current_dark = curr_dark
            else:
                curr_gold = getattr(self.loot_tracker, "current_gold", 0) if hasattr(self, "loot_tracker") else 0
                curr_elixir = getattr(self.loot_tracker, "current_elixir", 0) if hasattr(self, "loot_tracker") else 0
                curr_dark = getattr(self.loot_tracker, "current_dark", 0) if hasattr(self, "loot_tracker") else 0

            try:
                curr_gold = int(curr_gold)
            except Exception:
                curr_gold = 0
            try:
                curr_elixir = int(curr_elixir)
            except Exception:
                curr_elixir = 0
            try:
                curr_dark = int(curr_dark)
            except Exception:
                curr_dark = 0

            # Limits from action attributes or fallback to global settings
            try:
                gold_limit = int(getattr(action, "capacity_gold_limit", 0) or 0)
            except Exception:
                gold_limit = 0
            if gold_limit <= 0:
                try:
                    gold_limit = int(str(self.wall_dump_gold_var.get()).replace(",", "").strip())
                except Exception:
                    gold_limit = 6000000

            try:
                elixir_limit = int(getattr(action, "capacity_elixir_limit", 0) or 0)
            except Exception:
                elixir_limit = 0
            if elixir_limit <= 0:
                try:
                    elixir_limit = int(str(self.wall_dump_elixir_var.get()).replace(",", "").strip())
                except Exception:
                    elixir_limit = 5000000

            try:
                dark_limit = int(getattr(action, "capacity_dark_elixir_limit", 0) or 0)
            except Exception:
                dark_limit = 0
            if dark_limit <= 0:
                dark_limit = 50000

            res_mode = getattr(action, "capacity_resource", "both")
            desc_lower = desc.lower()

            if res_mode in (CAP_RES_ANY3, "any_three") or ("any" in desc_lower and "storage" in desc_lower):
                is_hit = (curr_gold >= gold_limit) or (curr_elixir >= elixir_limit) or (curr_dark >= dark_limit)
                target_res_str = f"🪙 Gold >= {gold_limit:,} OR 🧪 Elixir >= {elixir_limit:,} OR 💧 Dark >= {dark_limit:,}"
            elif res_mode in (CAP_RES_ALL3, "all_three"):
                is_hit = (curr_gold >= gold_limit) and (curr_elixir >= elixir_limit) and (curr_dark >= dark_limit)
                target_res_str = f"🪙 Gold >= {gold_limit:,} AND 🧪 Elixir >= {elixir_limit:,} AND 💧 Dark >= {dark_limit:,}"
            elif res_mode in (CAP_RES_DARK, "dark_elixir") or ("dark" in desc_lower and "gold" not in desc_lower and "elixir" not in desc_lower):
                is_hit = curr_dark >= dark_limit
                target_res_str = f"💧 Dark Elixir >= {dark_limit:,}"
            elif res_mode == "gold" or ("gold" in desc_lower and "elixir" not in desc_lower and res_mode == "both"):
                is_hit = curr_gold >= gold_limit
                target_res_str = f"🪙 Gold >= {gold_limit:,}"
            elif res_mode == "elixir" or ("elixir" in desc_lower and "gold" not in desc_lower and res_mode == "both"):
                is_hit = curr_elixir >= elixir_limit
                target_res_str = f"🧪 Elixir >= {elixir_limit:,}"
            elif res_mode in ("both_and", "and"):
                is_hit = (curr_gold >= gold_limit) and (curr_elixir >= elixir_limit)
                target_res_str = f"🪙 Gold >= {gold_limit:,} AND 🧪 Elixir >= {elixir_limit:,}"
            else:
                is_hit = (curr_gold >= gold_limit) or (curr_elixir >= elixir_limit)
                target_res_str = f"🪙 Gold >= {gold_limit:,} OR 🧪 Elixir >= {elixir_limit:,}"

            g_diff = gold_limit - curr_gold
            e_diff = elixir_limit - curr_elixir
            d_diff = dark_limit - curr_dark
            need_items = []
            if g_diff > 0:
                need_items.append(f"Need +{g_diff:,} Gold")
            if e_diff > 0:
                need_items.append(f"Need +{e_diff:,} Elixir")
            if d_diff > 0 and (res_mode in (CAP_RES_ANY3, CAP_RES_ALL3, CAP_RES_DARK) or getattr(self, "village_mode", "home") == "home"):
                need_items.append(f"Need +{d_diff:,} Dark")
            need_str = f" ({', '.join(need_items)})" if need_items else ""

            is_home = (getattr(self, "village_mode", "home") == "home")
            curr_str = f"🪙 {curr_gold:,}/{gold_limit:,} | 🧪 {curr_elixir:,}/{elixir_limit:,}"
            if is_home or dark_limit > 0:
                curr_str += f" | 💧 {curr_dark:,}/{dark_limit:,}"

            if is_hit:
                self._log(
                    f"✅ [{action_index+1}] {desc} — CONDITION MET (Triggered)! "
                    f"Current: {curr_str} [{target_res_str}]. Executing Success Action..."
                )
                delay = action.delay_to_next
                if action.randomize_time > 0:
                    delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
                delay = max(0.05, delay)
                el = 0.0
                while el < delay:
                    if self.stop_event.is_set():
                        return ("stop", None)
                    if getattr(self, "emergency_restart_requested", False):
                        self.emergency_restart_requested = False
                        return ("restart", 0)
                    if not self.pause_event.is_set():
                        time.sleep(0.1)
                        continue
                    chunk = min(0.05, delay - el)
                    time.sleep(chunk)
                    el += chunk

                succ = getattr(action, "on_success", SUCCESS_NEXT)
                if succ == SUCCESS_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
                elif succ == SUCCESS_RESTART:
                    return ("restart", 0)
                elif succ == SUCCESS_STOP:
                    return ("stop", None)
                return ("next", action_index + 1)
            else:
                self._log(
                    f"ℹ️ [{action_index+1}] {desc} — Condition NOT met (Below limit): "
                    f"Current: {curr_str}{need_str}. "
                    f"Executing Failure/Else Action..."
                )
                fail = getattr(action, "on_failure", FAIL_SKIP)
                if fail == FAIL_SKIP:
                    return ("next", action_index + 1)
                elif fail == FAIL_JUMP:
                    return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
                elif fail == FAIL_PAUSE_BEEP:
                    pause_reason = f"Capacity limit condition not met: 🪙 {curr_gold:,} / 🧪 {curr_elixir:,}"
                    if is_home:
                        pause_reason += f" / 💧 {curr_dark:,}"
                    res = self._pause_sequence(reason=pause_reason)
                    if res == "stop":
                        return ("stop", None)
                    return ("next", action_index + 1)
                elif fail == FAIL_BEEP_ONLY:
                    if getattr(self, "beep_enabled", True):
                        beep_async(beep_warning, count=1, freq=800, duration_ms=300)
                    return ("next", action_index + 1)
                elif fail == FAIL_WAIT_RETRY:
                    timeout = getattr(action, "wait_timeout", 0.0)
                    t_action = getattr(action, "timeout_action", "jump")
                    if timeout > 0:
                        start_w = time.time()
                        met = False
                        while not self.stop_event.is_set() and (time.time() - start_w) < timeout:
                            if not self.pause_event.is_set():
                                time.sleep(0.1)
                                continue
                            time.sleep(max(0.5, action.delay_to_next))
                            try:
                                r_res = self._read_resources_safe()
                                if isinstance(r_res, dict) and r_res.get("success"):
                                    cg = r_res.get("gold", 0) or 0
                                    ce = r_res.get("elixir", 0) or 0
                                    cd = r_res.get("dark_elixir", 0) or 0
                                    if res_mode in (CAP_RES_ANY3, "any_three"):
                                        met = (cg >= gold_limit) or (ce >= elixir_limit) or (cd >= dark_limit)
                                    elif res_mode in (CAP_RES_ALL3, "all_three"):
                                        met = (cg >= gold_limit) and (ce >= elixir_limit) and (cd >= dark_limit)
                                    elif res_mode in (CAP_RES_DARK, "dark_elixir"):
                                        met = cd >= dark_limit
                                    elif res_mode == "gold":
                                        met = cg >= gold_limit
                                    elif res_mode == "elixir":
                                        met = ce >= elixir_limit
                                    elif res_mode in ("both_and", "and"):
                                        met = (cg >= gold_limit) and (ce >= elixir_limit)
                                    else:
                                        met = (cg >= gold_limit) or (ce >= elixir_limit)
                                    if met:
                                        break
                            except Exception:
                                pass
                        if met:
                            return ("next", action_index + 1)
                        self._log(f"⏱ Timeout ({int(timeout)}s) reached waiting for capacity condition. Executing Timeout Action...")
                        if t_action == "jump":
                            return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Timeout")
                        elif t_action == "restart":
                            return ("restart", 0)
                        elif t_action == "stop":
                            return ("stop", None)
                        return ("next", action_index + 1)
                    else:
                        delay = max(0.2, action.delay_to_next)
                        time.sleep(delay)
                        return ("jump", action_index)
                return ("next", action_index + 1)

        # ── Custom Hotkey Action (e.g. Ctrl+Shift+5, Esc, etc.) ──
        if action.click_type in ("hotkey", "key", "press_key", "shortcut"):
            return self._perform_hotkey_action(action, action_index)

        # ── Home Village Raid Decision & Base Scanning Actions ──
        if action.click_type in ("raid_decision", "raid_loot_read", "base_scan"):
            return self._perform_raid_action(action, action_index)

        # ── Home Village Own Storage Bar Scan (Top-Right HUD) ──
        if action.click_type in ("read_home_storage", "read_my_loot", "home_storage_read"):
            return self._perform_home_storage_action(action, action_index)

        checks_config = self._build_checks_config(action)

        for rep in range(action.repeat):
            if self.stop_event.is_set():
                return ("stop", None)

            # Wait for unpause
            while not self.pause_event.is_set():
                if self.stop_event.is_set():
                    return ("stop", None)
                time.sleep(0.1)

            # ── Pre-click safety checks ──
            fx, fy = gaussian_jitter(action.x, action.y, action.randomize_pos)

            check_passed = False
            while not check_passed:
                result = run_pre_click_checks(fx, fy, checks_config)
                if result.passed:
                    check_passed = True
                else:
                    outcome = self._handle_check_failure(action, result)
                    if outcome == "stop":
                        return ("stop", None)
                    elif outcome == "restart":
                        return ("restart", 0)
                    elif outcome == "skip":
                        return ("next", action_index + 1)
                    elif isinstance(outcome, tuple) and outcome[0] == "jump":
                        return outcome
                    elif outcome == "retry":
                        # Re-jitter position for retry
                        fx, fy = gaussian_jitter(action.x, action.y, action.randomize_pos)
                        continue
                    else:  # "continue"
                        check_passed = True

            # ── Capture pre-click pixel (for post-click verification) ──
            before_rgb = None
            if action.verify_click:
                before_rgb = get_pixel_color(fx, fy)

            # ── Move mouse (human-like or direct) & Click ──
            try:
                if action.click_type in ("none", "check_only"):
                    desc = action.description or f"({fx},{fy})"
                    self._log(f"👁 [{action_index+1}] {desc}: Condition verified at ({action.x},{action.y}) [check only - no click]")
                else:
                    if self.human_mode:
                        move_with_overshoot(
                            fx, fy,
                            overshoot_chance=self.overshoot_chance,
                            speed=self.movement_speed
                        )
                    else:
                        set_cursor_pos(fx, fy)

                    # ── Click ──
                    if action.click_type == "double":
                        send_double_click(fx, fy)
                    else:
                        send_click(fx, fy, button=action.click_type)

                    desc = action.description or f"({fx},{fy})"
                    self._log(f"🖱 [{action_index+1}] {desc} at ({fx},{fy}) [{action.click_type}]")

            except Exception as e:
                self._log(f"❌ Click error: {e}")
                if getattr(self, "beep_enabled", False):
                    beep_async(beep_critical)
                if action.on_failure == FAIL_PAUSE_BEEP:
                    self._set_paused(True)
                    while not self.stop_event.is_set():
                        if self.pause_event.wait(timeout=0.2):
                            break
                return ("stop", None)

            # ── Post-click verification ──
            if action.verify_click and before_rgb is not None:
                time.sleep(0.15)  # Brief wait for UI to update
                post_result = run_post_click_check(fx, fy, before_rgb)
                if not post_result.passed:
                    outcome = self._handle_check_failure(action, post_result)
                    if outcome == "stop":
                        return ("stop", None)
                    elif outcome == "restart":
                        return ("restart", 0)
                    elif outcome == "skip":
                        return ("next", action_index + 1)
                    elif isinstance(outcome, tuple) and outcome[0] == "jump":
                        return outcome

            # ── Delay to next (with log-normal randomization) ──
            if self.stop_event.is_set():
                return ("stop", None)

            delay = action.delay_to_next
            if action.randomize_time > 0:
                delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
            else:
                delay = lognormal_delay(delay, sigma=self.timing_sigma)
            delay = max(0.05, delay)

            # Interruptible sleep
            elapsed = 0.0
            while elapsed < delay:
                if self.stop_event.is_set():
                    return ("stop", None)
                if getattr(self, "emergency_restart_requested", False):
                    self.emergency_restart_requested = False
                    return ("restart", 0)
                if not self.pause_event.is_set():
                    # Paused — don't count this time
                    time.sleep(0.1)
                    continue
                chunk = min(0.05, delay - elapsed)
                time.sleep(chunk)
                elapsed += chunk

        # ── Check Cart Collection / Mid-loop Resource Changes ──
        if not is_common and hasattr(self, "auto_track_loot_var") and self.auto_track_loot_var.get() and hasattr(self, "loot_tracker") and self.loot_tracker.is_active:
            desc_lower = (action.description or "").lower()
            if any(k in desc_lower for k in ("collect", "cancel", "cart", "attack")):
                try:
                    res = self._read_resources_safe()
                    if res.get("success"):
                        g, e = res["gold"], res["elixir"]
                        de = res.get("dark_elixir")
                        cg = self.loot_tracker.current_gold or 0
                        ce = self.loot_tracker.current_elixir or 0
                        cd = self.loot_tracker.current_dark or 0
                        if (g is not None and g > cg) or (e is not None and e > ce) or (de is not None and de > cd):
                            self.loot_tracker.update_resources(g, e, dark_elixir=de, increment_run=False)
                            m = self.loot_tracker.get_metrics()
                            de_str = f", 💧 Dark={de:,} (+{m.get('dark_gained', 0):,})" if de is not None else ""
                            self._log(
                                f"🛒 Cart Loot Updated: 🪙 Gold={g:,} (+{m['gold_gained']:,}), "
                                f"🧪 Elixir={e:,} (+{m['elixir_gained']:,}){de_str} | ⚡ Speed: {m['total_rate_hr']:,.0f}/hr"
                            )
                except Exception:
                    pass

        # ── Workflow routing on successful click ──
        succ = getattr(action, "on_success", SUCCESS_NEXT)
        if succ == SUCCESS_JUMP:
            target = getattr(action, "jump_target", 1)
            res = AutoClickerApp._resolve_jump_target(self, target, action_index, "Success")
            if res[0] == "jump":
                self._log(f"↪ Condition met & clicked — Jumping to Step #{target}")
            return res
        elif succ == SUCCESS_RESTART:
            self._log("🔄 Condition met & clicked — Restarting loop from Step 1")
            return ("restart", 0)
        elif succ == SUCCESS_STOP:
            self._log("⏹ Condition met & clicked — Stopping sequence")
            return ("stop", None)

        self.last_progress_time = time.time()
        return ("next", action_index + 1)

    def _perform_hotkey_action(self, action, action_index):
        """
        Executes a custom keyboard shortcut command (e.g. 'ctrl+shift+5', 'esc')
        with window focus verification, pre/post visual verification, and IF/ELIF/ELSE workflow routing.
        """
        desc = action.description or "Hotkey Command"
        raw_keys = getattr(action, "hotkey_keys", "ctrl+shift+5")
        formatted = format_hotkey_string(raw_keys)
        verify_mode = getattr(action, "hotkey_verification", HOTKEY_VERIFY_NONE)
        repeat_count = max(1, getattr(action, "repeat", 1))

        self._log(f"⌨️ [{action_index+1}] {desc} — Triggering '{formatted}' (x{repeat_count})...")

        # 1. Window focus handling
        if getattr(action, "check_focus", True) and getattr(self, "village_mode", "home") != "common":
            if not check_bluestacks_focus():
                focus_bluestacks_window()
                time.sleep(0.08)
                if not check_bluestacks_focus():
                    self._log(f"⚠️ [{action_index+1}] {desc}: BlueStacks is not in foreground!")
                    if verify_mode == HOTKEY_VERIFY_FOCUS:
                        return self._handle_hotkey_failure(action, action_index, "BlueStacks window focus not active")

        # 2. Pre-Keystroke visual sampling (if screen change or pixel disappear verification)
        pre_pixel = None
        if verify_mode in (HOTKEY_VERIFY_SCREEN_CHANGE, HOTKEY_VERIFY_PIXEL_DISAPPEAR):
            px, py = action.x, action.y
            if px <= 0 or py <= 0:
                rect = get_bluestacks_rect()
                if rect:
                    px, py = rect[0] + rect[2] // 2, rect[1] + rect[3] // 2
                else:
                    px, py = 500, 400
            pre_pixel = get_pixel_color(px, py)

        # 3. Dispatch the hotkey via Windows low-level input
        success_dispatch = send_custom_hotkey(raw_keys, repeat=repeat_count, delay_between=0.08)
        if not success_dispatch:
            self._log(f"❌ [{action_index+1}] {desc}: Failed to parse or dispatch keys '{raw_keys}'")
            return self._handle_hotkey_failure(action, action_index, f"Unrecognized key string: {raw_keys}")

        # 4. Verification Check
        verification_passed = True
        fail_reason = ""

        if verify_mode == HOTKEY_VERIFY_NONE:
            verification_passed = True

        elif verify_mode == HOTKEY_VERIFY_FOCUS:
            verification_passed = check_bluestacks_focus() if getattr(self, "village_mode", "home") != "common" else True
            if not verification_passed:
                fail_reason = "BlueStacks window lost focus during keypress"

        elif verify_mode == HOTKEY_VERIFY_SCREEN_CHANGE:
            time.sleep(0.18)
            px, py = action.x, action.y
            if px <= 0 or py <= 0:
                rect = get_bluestacks_rect()
                if rect:
                    px, py = rect[0] + rect[2] // 2, rect[1] + rect[3] // 2
                else:
                    px, py = 500, 400
            post_pixel = get_pixel_color(px, py)
            diff = sum(abs(a - b) for a, b in zip(pre_pixel, post_pixel)) if pre_pixel else 0
            verification_passed = diff >= 15
            if not verification_passed:
                fail_reason = f"No UI motion/change detected at ({px},{py}) (pixel diff {diff} < 15)"

        elif verify_mode == HOTKEY_VERIFY_PIXEL_MATCH:
            time.sleep(0.15)
            ref_col = getattr(action, "reference_color", None)
            if ref_col is not None:
                matched, best_diff, _, _ = check_pixel_in_radius(
                    action.x, action.y, ref_col,
                    tolerance=getattr(action, "pixel_tolerance", 30),
                    radius=getattr(action, "pixel_radius", 5),
                    mode=getattr(action, "pixel_mode", "rgb_hue")
                )
                verification_passed = matched
                if not matched:
                    fail_reason = f"Target pixel at ({action.x},{action.y}) did not appear (best diff {best_diff})"
            else:
                verification_passed = True

        elif verify_mode == HOTKEY_VERIFY_PIXEL_DISAPPEAR:
            time.sleep(0.15)
            ref_col = getattr(action, "reference_color", None)
            if ref_col is not None:
                matched, best_diff, _, _ = check_pixel_in_radius(
                    action.x, action.y, ref_col,
                    tolerance=getattr(action, "pixel_tolerance", 30),
                    radius=getattr(action, "pixel_radius", 5),
                    mode=getattr(action, "pixel_mode", "rgb_hue")
                )
                verification_passed = not matched
                if matched:
                    fail_reason = f"Target pixel at ({action.x},{action.y}) is still visible (expected to close/disappear)"
            else:
                verification_passed = True

        # 5. Route Success or Failure
        if verification_passed:
            self._log(f"✅ [{action_index+1}] {desc}: Hotkey '{formatted}' executed and verified successfully.")
            delay = action.delay_to_next
            if action.randomize_time > 0:
                delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
            delay = max(0.05, delay)
            el = 0.0
            while el < delay:
                if self.stop_event.is_set():
                    return ("stop", None)
                if getattr(self, "emergency_restart_requested", False):
                    self.emergency_restart_requested = False
                    return ("restart", 0)
                if not self.pause_event.is_set():
                    time.sleep(0.1)
                    continue
                chunk = min(0.05, delay - el)
                time.sleep(chunk)
                el += chunk

            succ = getattr(action, "on_success", SUCCESS_NEXT)
            if succ == SUCCESS_JUMP:
                return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
            elif succ == SUCCESS_RESTART:
                return ("restart", 0)
            elif succ == SUCCESS_STOP:
                return ("stop", None)
            return ("next", action_index + 1)
        else:
            self._log(f"⚠️ [{action_index+1}] {desc}: Hotkey verification failed — {fail_reason}. Executing Failure/Else action...")
            return self._handle_hotkey_failure(action, action_index, fail_reason)

    def _handle_hotkey_failure(self, action, action_index, reason=""):
        fail = getattr(action, "on_failure", FAIL_SKIP)
        if fail == FAIL_SKIP:
            return ("next", action_index + 1)
        elif fail == FAIL_JUMP:
            return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
        elif fail == FAIL_PAUSE_BEEP:
            res = self._pause_sequence(reason=f"Hotkey failure: {reason}")
            if res == "stop":
                return ("stop", None)
            return ("next", action_index + 1)
        elif fail == FAIL_BEEP_ONLY:
            if getattr(self, "beep_enabled", True):
                beep_async(beep_warning, count=1, freq=800, duration_ms=300)
            return ("next", action_index + 1)
        elif fail == FAIL_WAIT_RETRY:
            delay = max(0.2, action.delay_to_next)
            time.sleep(delay)
            return ("jump", action_index)
        return ("next", action_index + 1)

    def _perform_raid_action(self, action, action_index):
        """
        Executes a Home Village raid inspection action:
        - 'raid_decision': Evaluates full 50/25/25 score (Loot + Outer Collectors + Edrag Clustering)
        - 'raid_loot_read': Reads available raid loot numbers only
        - 'base_scan': Scans battlefield layout for outer collectors & clustering only
        Dispatches on_success (pass) or on_failure (fail) flow control.
        """
        desc = action.description or f"Home Village Vision ({action.click_type})"
        self._log(f"🔍 [{action_index+1}] {desc} — Analyzing BlueStacks screen...")

        rect = get_bluestacks_rect()
        if not rect:
            self._log(f"⚠️ [{action_index+1}] {desc}: BlueStacks window not found!")
            return self._handle_raid_failure(action, action_index, "Window not found")

        from resource_tracker import capture_screen_rect
        full_img = capture_screen_rect(rect[0], rect[1], rect[2], rect[3])
        if full_img is None or full_img.size == 0:
            self._log(f"⚠️ [{action_index+1}] {desc}: Screen capture failed!")
            return self._handle_raid_failure(action, action_index, "Capture failed")

        tg = getattr(action, "raid_min_gold", 350000)
        te = getattr(action, "raid_min_elixir", 350000)
        tde = getattr(action, "raid_min_dark_elixir", 3500)
        min_score = getattr(action, "raid_min_score", 60.0)

        passed = False
        reason = ""

        if action.click_type == "raid_decision":
            engine = BaseDecisionEngine(target_gold=tg, target_elixir=te, target_dark_elixir=tde, min_pass_score=min_score)
            eval_res = engine.evaluate_screenshot(full_img, fast_fail=False)
            passed = eval_res["passed"]
            g_k = f"{eval_res['gold']//1000}k" if eval_res['gold'] >= 1000 else str(eval_res['gold'])
            e_k = f"{eval_res['elixir']//1000}k" if eval_res['elixir'] >= 1000 else str(eval_res['elixir'])
            de_k = f"{eval_res['dark_elixir']/1000:.1f}k" if eval_res['dark_elixir'] >= 1000 else str(eval_res['dark_elixir'])

            score_str = f"Score: {eval_res['total_score']:.1f}/100 [Target >={min_score:.0f}]"
            loot_str = f"Loot {eval_res['score_loot']:.1f}/50 (🪙 {g_k}, 🧪 {e_k}, 💧 {de_k})"
            base_str = f"Outer: {eval_res['outer_ratio']*100:.0f}% | Edrag: {eval_res['chain_value']*100:.0f}%"

            if passed:
                self._log(f"⚔️ [{action_index+1}] {desc} — BASE PASSED! {score_str} | {loot_str} | {base_str} -> PROCEED TO ATTACK!")
            else:
                self._log(f"⏩ [{action_index+1}] {desc} — BASE REJECTED: {score_str} | {loot_str} | {base_str} -> SKIP / NEXT!")
                reason = f"Score {eval_res['total_score']:.1f} < {min_score:.0f}"

        elif action.click_type == "raid_loot_read":
            scanner = RaidLootScanner()
            res = scanner.scan_image(full_img)
            gold = res.get("gold") or 0
            elixir = res.get("elixir") or 0
            de = res.get("dark_elixir") or 0
            passed = (gold >= tg) and (elixir >= te) and (de >= tde if tde > 0 else True)
            g_k = f"{gold//1000}k" if gold >= 1000 else str(gold)
            e_k = f"{elixir//1000}k" if elixir >= 1000 else str(elixir)
            de_k = f"{de/1000:.1f}k" if de >= 1000 else str(de)
            if passed:
                self._log(f"💰 [{action_index+1}] {desc} — LOOT TARGET MET: 🪙 {g_k}, 🧪 {e_k}, 💧 {de_k} -> PROCEED!")
            else:
                self._log(f"⏩ [{action_index+1}] {desc} — LOOT BELOW TARGET: 🪙 {g_k} (min {tg//1000}k), 🧪 {e_k} (min {te//1000}k), 💧 {de_k} -> SKIP!")
                reason = "Loot below target"

        elif action.click_type == "base_scan":
            b_scanner = BaseLayoutScanner()
            b_res = b_scanner.scan_base(full_img)
            layout_score = b_res.get("layout_score", 0.0)
            passed = layout_score >= min_score
            if passed:
                self._log(f"🏰 [{action_index+1}] {desc} — LAYOUT ACCEPTED: Score {layout_score:.1f}/100 (Outer: {b_res.get('outer_ratio', 0)*100:.0f}%, Edrag: {b_res.get('chain_value', 0)*100:.0f}%) -> PROCEED!")
            else:
                self._log(f"⏩ [{action_index+1}] {desc} — LAYOUT REJECTED: Score {layout_score:.1f}/100 < {min_score:.0f} -> SKIP!")
                reason = f"Layout score {layout_score:.1f} < {min_score:.0f}"

        if passed:
            delay = action.delay_to_next
            if action.randomize_time > 0:
                delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
            delay = max(0.05, delay)
            el = 0.0
            while el < delay:
                if self.stop_event.is_set():
                    return ("stop", None)
                if getattr(self, "emergency_restart_requested", False):
                    self.emergency_restart_requested = False
                    return ("restart", 0)
                if not self.pause_event.is_set():
                    time.sleep(0.1)
                    continue
                chunk = min(0.05, delay - el)
                time.sleep(chunk)
                el += chunk

            succ = getattr(action, "on_success", SUCCESS_NEXT)
            if succ == SUCCESS_JUMP:
                return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
            elif succ == SUCCESS_RESTART:
                return ("restart", 0)
            elif succ == SUCCESS_STOP:
                return ("stop", None)
            return ("next", action_index + 1)
        else:
            return self._handle_raid_failure(action, action_index, reason)

    def _handle_raid_failure(self, action, action_index, reason=""):
        fail = getattr(action, "on_failure", FAIL_JUMP)
        if fail == FAIL_SKIP:
            return ("next", action_index + 1)
        elif fail == FAIL_JUMP:
            return AutoClickerApp._resolve_jump_target(self, getattr(action, "fail_jump_target", 1), action_index, "Failure")
        elif fail == FAIL_PAUSE_BEEP:
            res = self._pause_sequence(reason=f"Raid check failed: {reason}")
            if res == "stop":
                return ("stop", None)
            return ("next", action_index + 1)
        elif fail == FAIL_BEEP_ONLY:
            if getattr(self, "beep_enabled", True):
                beep_async(beep_warning, count=1, freq=800, duration_ms=300)
            return ("next", action_index + 1)
        elif fail == FAIL_WAIT_RETRY:
            delay = max(0.2, action.delay_to_next)
            time.sleep(delay)
            return ("jump", action_index)
        return ("next", action_index + 1)

    def _perform_home_storage_action(self, action, action_index):
        """
        Executes a Home Village own storage bar scan (Top-Right HUD):
        - Scans player's own 3 resource storage bars (Gold, Elixir, Dark Elixir)
        - Updates self.home_gold, self.home_elixir, self.home_dark_elixir
        - Evaluates storage_rule if limits are configured (e.g. storage full / cap hit)
        - Dispatches on_success (pass) or on_failure (fail) flow control
        """
        desc = action.description or f"Home Village Storage ({action.click_type})"
        self._log(f"📦 [{action_index+1}] {desc} — Scanning top-right storage HUD...")

        rect = get_bluestacks_rect()
        if not rect:
            self._log(f"⚠️ [{action_index+1}] {desc}: BlueStacks window not found!")
            return self._handle_raid_failure(action, action_index, "Window not found")

        from resource_tracker import capture_screen_rect
        full_img = capture_screen_rect(rect[0], rect[1], rect[2], rect[3])
        if full_img is None or full_img.size == 0:
            self._log(f"⚠️ [{action_index+1}] {desc}: Screen capture failed!")
            return self._handle_raid_failure(action, action_index, "Capture failed")

        reader = HomeVillageStorageReader()
        res = reader.scan_image(full_img)

        if not res.get("success"):
            self._log(f"⚠️ [{action_index+1}] {desc}: Could not read storage bars ({res.get('error')})")
            return self._handle_raid_failure(action, action_index, res.get("error", "Scan error"))

        gold = res.get("gold") or 0
        elixir = res.get("elixir") or 0
        de = res.get("dark_elixir") or 0

        self.home_gold = gold
        self.home_elixir = elixir
        self.home_dark_elixir = de
        if hasattr(self, "loot_tracker") and self.loot_tracker and self.loot_tracker.is_active:
            self.loot_tracker.update_resources(gold, elixir, dark_elixir=de, increment_run=False)

        self._log(f"📊 [{action_index+1}] Own Storage: 🪙 {gold:,} Gold | 🧪 {elixir:,} Elixir | 💧 {de:,} Dark Elixir")

        # Evaluate rule
        rule = getattr(action, "storage_rule", "Read Only (Pass if detected)")
        limit_g = getattr(action, "storage_limit_gold", 0)
        limit_e = getattr(action, "storage_limit_elixir", 0)
        limit_de = getattr(action, "storage_limit_dark_elixir", 0)

        passed = True
        if "Any Storage >= Limit" in rule:
            passed = (limit_g > 0 and gold >= limit_g) or (limit_e > 0 and elixir >= limit_e) or (limit_de > 0 and de >= limit_de)
        elif "Gold >= Limit" in rule:
            passed = (limit_g > 0 and gold >= limit_g)
        elif "Elixir >= Limit" in rule:
            passed = (limit_e > 0 and elixir >= limit_e)
        elif "All >= Limit" in rule:
            passed = (gold >= limit_g if limit_g > 0 else True) and \
                     (elixir >= limit_e if limit_e > 0 else True) and \
                     (de >= limit_de if limit_de > 0 else True)
        else:
            # Read Only: passing by default since reading succeeded!
            passed = True

        if passed:
            delay = action.delay_to_next
            if action.randomize_time > 0:
                delay = lognormal_delay(delay, sigma=min(0.4, action.randomize_time / delay if delay > 0 else 0.2))
            delay = max(0.05, delay)
            el = 0.0
            while el < delay:
                if self.stop_event.is_set():
                    return ("stop", None)
                if getattr(self, "emergency_restart_requested", False):
                    self.emergency_restart_requested = False
                    return ("restart", 0)
                if not self.pause_event.is_set():
                    time.sleep(0.1)
                    continue
                chunk = min(0.05, delay - el)
                time.sleep(chunk)
                el += chunk

            succ = getattr(action, "on_success", SUCCESS_NEXT)
            if succ == SUCCESS_JUMP:
                return AutoClickerApp._resolve_jump_target(self, getattr(action, "jump_target", 1), action_index, "Success")
            elif succ == SUCCESS_RESTART:
                return ("restart", 0)
            elif succ == SUCCESS_STOP:
                return ("stop", None)
            return ("next", action_index + 1)
        else:
            return self._handle_raid_failure(action, action_index, "Storage limits not triggered")

    def _clicker_loop(self):
        """Main clicker loop running in background thread with IF/ELIF/ELSE branch routing."""
        try:
            self._read_settings()

            loop_mode = self.loop_mode_var.get()
            loop_count = 0
            duration_sec = 0

            if loop_mode == "count":
                try:
                    loop_count = int(self.loop_count_var.get())
                except ValueError:
                    loop_count = 5
            elif loop_mode == "duration":
                try:
                    duration_sec = float(self.duration_var.get()) * 60
                except ValueError:
                    duration_sec = 30 * 60

            start_time = time.time()
            iteration = 0

            while not self.stop_event.is_set():
                iteration += 1

                # Check loop termination
                if loop_mode == "count" and iteration > loop_count:
                    break
                if loop_mode == "duration" and (time.time() - start_time) >= duration_sec:
                    self._log(f"⏱ Duration ({self.duration_var.get()} min) reached. Stopping.")
                    break

                if loop_mode == "infinite":
                    self._log(f"── Loop {iteration} (infinite) ──")
                elif loop_mode == "count":
                    self._log(f"── Loop {iteration}/{loop_count} ──")
                else:
                    elapsed_min = (time.time() - start_time) / 60
                    total_min = duration_sec / 60
                    self._log(f"── Loop {iteration} ({elapsed_min:.1f}/{total_min:.0f} min) ──")

                # If returning to home village on subsequent loops, wait for clouds to clear & update loot
                if iteration > 1 and getattr(self, "village_mode", "home") != "common" and hasattr(self, "auto_track_loot_var") and self.auto_track_loot_var.get():
                    self._wait_and_update_loot(iteration=iteration, max_wait_sec=12.0)

                n_actions = len(self.click_actions)
                if iteration == 1 and getattr(self, "start_step_index", 0) > 0:
                    idx = min(self.start_step_index, n_actions - 1)
                    step_desc = self.click_actions[idx].description or f"Step #{idx + 1}"
                    self._log(f"▶️ Starting execution from selected Step #{idx + 1}: {step_desc}")
                    self.start_step_index = 0
                else:
                    idx = 0
                while idx < n_actions:
                    if self.stop_event.is_set():
                        break
                    # Check duration mid-loop
                    if loop_mode == "duration" and (time.time() - start_time) >= duration_sec:
                        break

                    if getattr(self, "emergency_restart_requested", False):
                        self.emergency_restart_requested = False
                        self._log("🔄 Emergency restart complete! Resuming loop from Step 1...")
                        self.last_progress_time = time.time()
                        break

                    action = self.click_actions[idx]
                    outcome, next_target = self._perform_click(action, idx)

                    if getattr(self, "emergency_restart_requested", False):
                        self.emergency_restart_requested = False
                        self._log("🔄 Emergency restart complete! Resuming loop from Step 1...")
                        self.last_progress_time = time.time()
                        break

                    if getattr(self, "wall_dump_executed", False):
                        self.wall_dump_executed = False
                        self._log("🧱 Wall dump complete! Resuming sequence from Step 1...")
                        self.last_progress_time = time.time()
                        break

                    if outcome == "stop" or self.stop_event.is_set():
                        break
                    elif outcome == "restart":
                        # Match ended & Return Home clicked: wait for clouds to clear & update loot
                        if getattr(self, "village_mode", "home") != "common" and hasattr(self, "auto_track_loot_var") and self.auto_track_loot_var.get():
                            self._wait_and_update_loot(iteration=iteration + 1, max_wait_sec=12.0)
                        self.last_progress_time = time.time()
                        break
                    elif outcome == "jump":
                        # If jumping back to step 1 (home village), break to outer loop so count/duration are honored
                        if next_target == 0:
                            if getattr(self, "village_mode", "home") != "common" and hasattr(self, "auto_track_loot_var") and self.auto_track_loot_var.get():
                                self._wait_and_update_loot(iteration=iteration + 1, max_wait_sec=12.0)
                            self.last_progress_time = time.time()
                            break
                        idx = max(0, min(next_target, n_actions - 1))
                        self.last_progress_time = time.time()
                    elif outcome == "pause":
                        idx = max(0, min(next_target, n_actions - 1))
                        self.last_progress_time = time.time()
                    else:  # "next"
                        idx += 1
                        self.last_progress_time = time.time()

                # ── Post-Cycle Queue Check (Village Map / Inter-Loop Tasks) ──
                if getattr(self, "pending_cycle_task", None) and not self.stop_event.is_set():
                    task_info = self.pending_cycle_task
                    self.pending_cycle_task = None
                    if isinstance(task_info, tuple) and task_info[0] == "village_map":
                        t_chat = task_info[1]
                        self._log("🗺️ Ongoing macro cycle completed. Running queued Village Map routine...")
                        if hasattr(self, "telegram_bot") and self.telegram_bot and t_chat:
                            self.telegram_bot.send_message(t_chat, "⏳ <i>Cycle complete! Reading village map now...</i>")
                        self.run_village_map_subroutine(t_chat)
                        self._log("▶️ Village Map finished. Continuing ongoing sequence loop...")

        except Exception as e:
            self._log(f"❌ Clicker loop error: {e}")
        finally:
            try:
                from input_sender import mouse_up, get_cursor_pos
                cx, cy = get_cursor_pos()
                mouse_up(cx, cy)
            except Exception:
                pass
            self._highlight_step(-1)
            if hasattr(self, "loot_tracker") and self.loot_tracker.is_active:
                try:
                    time.sleep(0.5)
                    self._check_and_update_loot(iteration, is_final=True)
                    self.loot_tracker.stop_session()
                    m = self.loot_tracker.get_metrics()
                    dark_summary = f" | 💧 +{m.get('dark_gained', 0):,} Dark ({m.get('dark_rate_hr', 0):,.0f}/hr)" if getattr(self, "village_mode", "home") == "home" else ""
                    self._log(
                        f"🏁 Farm Session Complete: Time: {m['elapsed_str']} | "
                        f"🪙 +{m['gold_gained']:,} Gold ({m['gold_rate_hr']:,.0f}/hr) | "
                        f"🧪 +{m['elixir_gained']:,} Elixir ({m['elixir_rate_hr']:,.0f}/hr)"
                        f"{dark_summary} | ⚡ Speed: {m['total_rate_hr']:,.0f} Loot/hr | 🔁 {m['runs_completed']} Runs"
                    )
                except Exception:
                    pass
            self.root.after(0, self._set_stopped)
            self._log("⏹ Stopped.")
            if getattr(self, "beep_enabled", False):
                beep_async(beep_info)

    # ═══════════════════════════════════════════════════════════════════
    #  START / PAUSE / STOP
    # ═══════════════════════════════════════════════════════════════════

    def _start_from_selected(self):
        """Starts sequence execution directly from the currently selected operation in the table."""
        if not self.click_actions:
            messagebox.showinfo("Empty", "Add or load operations first.")
            return
        if self.is_running:
            return
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select an Operation", "Please select an operation in the table first to start from.")
            return
        idx = self.tree.index(sel[0])
        self._start_clicker(from_step=idx)

    def _start_clicker(self, from_step=None):
        if not self.click_actions:
            messagebox.showinfo("Empty", "Add at least one operation first.")
            return
        if self.is_running:
            return

        self._read_settings()

        # Validate that all active jump targets in the sequence point to valid existing steps
        if not self._validate_sequence_jumps():
            return

        if from_step is not None:
            self.start_step_index = max(0, min(int(from_step), len(self.click_actions) - 1))
        else:
            self.start_step_index = 0

        # Check if BlueStacks window has moved significantly since baseline
        if self.baseline_window_rect:
            curr = get_bluestacks_rect()
            if curr:
                dx = abs(curr[0] - self.baseline_window_rect["x"])
                dy = abs(curr[1] - self.baseline_window_rect["y"])
                if dx > 15 or dy > 15:
                    self._open_window_align_dialog(auto_check=False)
                    return

        # Hide pins during run so clicks hit BlueStacks, not the pins
        if hasattr(self, "pin_manager") and self.pin_manager.visible:
            self.pin_manager.hide()

        # Synchronize active account slot from toolbar combobox
        if hasattr(self, "account_var"):
            val = self.account_var.get()
            if val.startswith("Slot "):
                try:
                    s_active = int(val.split(":")[0].replace("Slot", "").strip())
                    if 1 <= s_active <= 5:
                        self.set_active_account_slot(s_active)
                except Exception:
                    pass

        self.is_running = True
        self.is_paused = False
        self.stop_event.clear()
        self.pause_event.set()
        if hasattr(self, "wall_dumper"):
            self.wall_dumper.reset_stop()

        self.start_btn.config(state="disabled", bg="#999")
        if hasattr(self, "start_sel_btn"):
            self.start_sel_btn.config(state="disabled", bg="#999")
        self.pause_btn.config(state="normal")
        self.stop_btn.config(state="normal")
        self.status_label.config(text="▶️ RUNNING", foreground="green")

        # Start loot analytics session & record starting baseline
        if getattr(self, "village_mode", "home") != "common" and hasattr(self, "auto_track_loot_var") and self.auto_track_loot_var.get():
            self.loot_tracker.start_session()
            init_res = self._read_resources_safe()
            if init_res.get("success"):
                g = init_res.get("gold")
                e = init_res.get("elixir")
                de = init_res.get("dark_elixir")
                self.loot_tracker.update_resources(g, e, dark_elixir=de)
                if getattr(self, "village_mode", "home") == "home" and de is not None:
                    self._log(f"📊 Starting Loot Baseline: 🪙 Gold={g or 0:,} | 🧪 Elixir={e or 0:,} | 💧 Dark={de or 0:,}")
                else:
                    self._log(f"📊 Starting Loot Baseline: 🪙 Gold={g or 0:,} | 🧪 Elixir={e or 0:,}")

        # Countdown
        countdown = self.start_countdown_sec
        from_msg = f" (from Step #{self.start_step_index + 1})" if self.start_step_index > 0 else ""
        if countdown > 0:
            self._log(f"Starting in {countdown} seconds{from_msg}...")
            self.status_label.config(text=f"Starting in {countdown}...")

            def countdown_tick(remaining):
                if remaining <= 0 or self.stop_event.is_set():
                    if not self.stop_event.is_set():
                        self.status_label.config(text="▶️ RUNNING", foreground="green")
                        self._log("🚀 Go!")
                        if getattr(self, "beep_enabled", False):
                            beep_async(beep_success)
                        self.last_progress_time = time.time()
                        self.emergency_restart_requested = False
                        if not hasattr(self, "watchdog_thread") or self.watchdog_thread is None or not self.watchdog_thread.is_alive():
                            self.watchdog_thread = threading.Thread(
                                target=self._watchdog_worker, daemon=True
                            )
                            self.watchdog_thread.start()
                        self.clicker_thread = threading.Thread(
                            target=self._clicker_loop, daemon=True
                        )
                        self.clicker_thread.start()
                    return
                self.status_label.config(text=f"Starting in {remaining}...")
                self._log(f"  {remaining}...")
                if getattr(self, "beep_enabled", False):
                    beep_async(beep_info, freq=600, duration_ms=150)
                self.root.after(1000, countdown_tick, remaining - 1)

            countdown_tick(countdown)
        else:
            if getattr(self, "beep_enabled", False):
                beep_async(beep_success)
            self.last_progress_time = time.time()
            self.emergency_restart_requested = False
            if not hasattr(self, "watchdog_thread") or self.watchdog_thread is None or not self.watchdog_thread.is_alive():
                self.watchdog_thread = threading.Thread(
                    target=self._watchdog_worker, daemon=True
                )
                self.watchdog_thread.start()
            self.clicker_thread = threading.Thread(
                target=self._clicker_loop, daemon=True
            )
            self.clicker_thread.start()

    def _pause_clicker(self):
        if not self.is_running:
            return
        if self.is_paused:
            # Resume
            self._set_paused(False)
        else:
            # Pause
            self._set_paused(True)

    def _set_paused(self, paused):
        self.is_paused = paused
        if hasattr(self, "loot_tracker"):
            self.loot_tracker.set_paused(paused)
        if paused:
            self.pause_event.clear()
            self.root.after(0, lambda: self.status_label.config(
                text="⏸ PAUSED", foreground="orange"))
            self.root.after(0, lambda: self.pause_btn.config(text="▶️  RESUME"))
            self._log("⏸ Paused")
        else:
            self.pause_event.set()
            self.root.after(0, lambda: self.status_label.config(
                text="▶️ RUNNING", foreground="green"))
            self.root.after(0, lambda: self.pause_btn.config(text="⏸️  PAUSE"))
            self._log("▶️ Resumed")

    def _pause_sequence(self, reason="Condition alert"):
        """
        Pauses sequence execution with audible alert, updates GUI to paused state,
        and blocks the worker thread until user clicks Resume or Stop.
        """
        if getattr(self, "beep_enabled", True):
            beep_async(beep_warning)
        self._log(f"⏸ Auto-paused ({reason}). Click Resume to continue.")
        self._set_paused(True)
        while not self.stop_event.is_set():
            if self.pause_event.wait(timeout=0.2):
                break
        if self.stop_event.is_set():
            return "stop"
        return "continue"

    def _stop_clicker(self):
        self.stop_event.set()
        self.pause_event.set()  # Unblock if paused
        if hasattr(self, "wall_dumper"):
            self.wall_dumper.request_stop()
        self._log("⏹ Stopping...")
        try:
            from input_sender import mouse_up, get_cursor_pos
            cx, cy = get_cursor_pos()
            mouse_up(cx, cy)
        except Exception:
            pass
        th = getattr(self, "clicker_thread", None)
        if th is None or not th.is_alive() or not self.is_running:
            self._set_stopped()

    def _set_stopped(self):
        self.is_running = False
        self.is_paused = False
        if hasattr(self, "loot_tracker"):
            self.loot_tracker.stop_session()
        self.current_step_index = -1
        self.status_label.config(text="⏹ Stopped", foreground="black")
        self.start_btn.config(state="normal", bg="#28a745")
        if hasattr(self, "start_sel_btn"):
            self.start_sel_btn.config(state="normal", bg="#17a2b8")
        self.pause_btn.config(state="disabled", text="⏸️  PAUSE")
        self.stop_btn.config(state="disabled")
        self.step_label.config(text="")
        self._refresh_tree()

    def start_clicker_safe(self, from_step=None):
        """Thread-safe trigger to start the clicker loop."""
        if threading.current_thread() is threading.main_thread():
            self._start_clicker(from_step=from_step)
        elif hasattr(self, "root") and self.root:
            self.root.after(0, lambda: self._start_clicker(from_step=from_step))
        else:
            self._start_clicker(from_step=from_step)

    def stop_clicker_safe(self):
        """Thread-safe trigger to stop the clicker loop."""
        if threading.current_thread() is threading.main_thread():
            self._stop_clicker()
        elif hasattr(self, "root") and self.root:
            self.root.after(0, self._stop_clicker)
        else:
            self._stop_clicker()

    def pause_clicker_safe(self):
        """Thread-safe trigger to pause or resume the clicker loop."""
        if threading.current_thread() is threading.main_thread():
            self._pause_clicker()
        elif hasattr(self, "root") and self.root:
            self.root.after(0, self._pause_clicker)
        else:
            self._pause_clicker()

    # ═══════════════════════════════════════════════════════════════════
    #  UPGRADE PRIORITY MANAGER DIALOG
    # ═══════════════════════════════════════════════════════════════════

    def _open_priority_manager_dialog(self):
        """Opens dedicated Upgrade Priority Manager GUI across all 5 accounts."""
        try:
            from priority_ui import PriorityManagerUI
            PriorityManagerUI(
                master=self.root,
                initial_slot=getattr(self, "current_account_slot", 1),
                on_slot_change=self.set_active_account_slot
            )
        except Exception as e:
            messagebox.showerror("Error", f"Could not launch Priority Manager: {e}", parent=self.root)

    # ═══════════════════════════════════════════════════════════════════
    #  TELEGRAM BOT DIALOG
    # ═══════════════════════════════════════════════════════════════════

    def _open_telegram_dialog(self):
        """Opens settings dialog for configuring Telegram Bot token, admin chat ID, and service status."""
        import requests
        dlg = tk.Toplevel(self.root)
        dlg.title("Telegram Bot Integration")
        dlg.geometry("500x380")
        dlg.resizable(False, False)
        dlg.grab_set()

        cfg = load_telegram_config()
        token_var = tk.StringVar(value=cfg.get("bot_token", ""))
        chat_var = tk.StringVar(value=str(cfg.get("admin_chat_id", "")))
        enabled_var = tk.BooleanVar(value=bool(cfg.get("enabled", False)))

        frame = ttk.Frame(dlg, padding=16)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="🤖 Telegram Bot Remote Control", font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(0, 6))
        ttk.Label(
            frame, 
            text="Control village switching, check /build_list, and inspect /builder_status via Telegram.",
            font=("Segoe UI", 8), foreground="#555555"
        ).pack(anchor="w", pady=(0, 10))

        # Status indicator
        is_run = hasattr(self, "telegram_bot") and self.telegram_bot and self.telegram_bot.is_running()
        status_text = "🟢 Daemon Running" if is_run else "🔴 Daemon Stopped"
        status_lbl = ttk.Label(frame, text=f"Service Status: {status_text}", font=("Segoe UI", 9, "bold"))
        status_lbl.pack(anchor="w", pady=(0, 10))

        # Bot Token
        ttk.Label(frame, text="Bot Token (from @BotFather):").pack(anchor="w")
        token_entry = ttk.Entry(frame, textvariable=token_var, width=54, show="*")
        token_entry.pack(fill="x", pady=(2, 8))

        # Admin Chat ID
        ttk.Label(frame, text="Admin Chat ID (from @userinfobot):").pack(anchor="w")
        chat_entry = ttk.Entry(frame, textvariable=chat_var, width=54)
        chat_entry.pack(fill="x", pady=(2, 8))

        # Enable checkbox
        ttk.Checkbutton(frame, text="Start Telegram Daemon on App Launch", variable=enabled_var).pack(anchor="w", pady=(4, 14))

        # Buttons
        btn_frame = ttk.Frame(frame)
        btn_frame.pack(fill="x", pady=(5, 5))

        def test_ping():
            token = token_var.get().strip()
            cid = chat_var.get().strip()
            if not token or not cid:
                messagebox.showerror("Telegram Bot", "Please enter both Bot Token and Admin Chat ID.", parent=dlg)
                return
            try:
                url = f"https://api.telegram.org/bot{token}/sendMessage"
                resp = requests.post(url, json={
                    "chat_id": cid,
                    "text": "👑 <b>Test Ping:</b> Clash of Clans Bot is connected and ready!",
                    "parse_mode": "HTML"
                }, timeout=8)
                if resp.status_code == 200:
                    messagebox.showinfo("Telegram Bot", "✅ Test message sent successfully to your Telegram!", parent=dlg)
                else:
                    messagebox.showerror("Telegram Bot", f"Failed to send: HTTP {resp.status_code}\n{resp.text}", parent=dlg)
            except Exception as e:
                messagebox.showerror("Telegram Bot", f"Connection error: {e}", parent=dlg)

        def toggle_service():
            if hasattr(self, "telegram_bot") and self.telegram_bot:
                if self.telegram_bot.is_running():
                    self.telegram_bot.stop()
                    status_lbl.config(text="Service Status: 🔴 Daemon Stopped")
                    toggle_btn.config(text="▶️ Start Service")
                else:
                    save_action(silent=True)
                    started = self.telegram_bot.start()
                    if started:
                        status_lbl.config(text="Service Status: 🟢 Daemon Running")
                        toggle_btn.config(text="⏹ Stop Service")
                    else:
                        messagebox.showwarning("Telegram Bot", "Could not start bot. Check your token.", parent=dlg)

        def save_action(silent=False):
            new_cfg = {
                "bot_token": token_var.get().strip(),
                "admin_chat_id": chat_var.get().strip(),
                "enabled": enabled_var.get(),
                "village_mode": getattr(self, "village_mode", "home")
            }
            save_telegram_config(new_cfg)
            if hasattr(self, "telegram_bot") and self.telegram_bot:
                self.telegram_bot.reload_config()
            if not silent:
                messagebox.showinfo("Telegram Bot", "Configuration saved successfully!", parent=dlg)
                dlg.destroy()

        ttk.Button(btn_frame, text="🧪 Test Ping", command=test_ping).pack(side="left", padx=(0, 5))
        toggle_btn = ttk.Button(btn_frame, text="⏹ Stop Service" if is_run else "▶️ Start Service", command=toggle_service)
        toggle_btn.pack(side="left", padx=5)

        ttk.Button(btn_frame, text="💾 Save", command=lambda: save_action(silent=False)).pack(side="right")

    # ═══════════════════════════════════════════════════════════════════
    #  LIFECYCLE
    # ═══════════════════════════════════════════════════════════════════

    def _on_close(self):
        self.stop_event.set()
        self.pause_event.set()
        if hasattr(self, "telegram_bot") and self.telegram_bot:
            self.telegram_bot.stop()
        if hasattr(self, "floating_hud") and self.floating_hud:
            self.floating_hud.close()
        if hasattr(self, "pin_manager"):
            self.pin_manager.hide()
        if self.coord_tracker:
            self.coord_tracker.close()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


# ── Entry Point ────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = AutoClickerApp()
    app.run()
