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
import os
import math
import random

from input_sender import (
    get_cursor_pos, set_cursor_pos, send_click, send_double_click,
    get_screen_size, send_hotkey_ctrl_minus
)
from human_mouse import (
    move_human, move_with_overshoot, lognormal_delay, gaussian_jitter,
    drag_with_curve
)
from anomaly_detector import (
    beep_warning, beep_critical, beep_info, beep_success, beep_async,
    check_bluestacks_focus, check_screen_bounds, get_pixel_color,
    check_pixel_color, run_pre_click_checks, run_post_click_check,
    is_bluestacks_running, find_bluestacks_window, get_window_rect,
    move_window_to, get_bluestacks_rect,
    sample_patch_dominant_color, check_pixel_in_radius, color_name_hint, rgb_to_hsv
)
from resource_tracker import BlueStacksResourceReader, LootSessionTracker
from floating_hud import FloatingLootHUD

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
                 # Workflow Flow Control (IF / ELIF / ELSE)
                 on_success=SUCCESS_NEXT, jump_target=1,
                 on_failure=FAIL_WAIT_RETRY, fail_jump_target=1):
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
        # Flow Control
        self.on_success = on_success
        self.jump_target = jump_target
        self.on_failure = on_failure
        self.fail_jump_target = fail_jump_target

    def to_dict(self):
        d = vars(self).copy()
        if d.get("reference_color") is not None:
            d["reference_color"] = list(d["reference_color"])
        if d.get("pixel2_color") is not None:
            d["pixel2_color"] = list(d["pixel2_color"])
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
            "pixel_logic", "wait_timeout",
            "on_success", "jump_target", "on_failure", "fail_jump_target"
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
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("🎮 BlueStacks Auto-Clicker")
        self.root.geometry("930x860")
        self.root.resizable(True, True)
        self.root.configure(bg="#f0f0f0")

        self.click_actions: list[ClickAction] = []
        self.is_running = False
        self.is_paused = False
        self.clicker_thread = None
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.pause_event.set()  # Not paused initially
        self.coord_tracker = None
        self.current_step_index = -1
        self.pin_manager = TargetPinManager(self)
        self.baseline_window_rect = None

        # Loot Tracking & Analytics
        self.resource_reader = BlueStacksResourceReader()
        self.loot_tracker = LootSessionTracker()
        self.floating_hud = None
        self.auto_track_loot_var = tk.BooleanVar(value=True)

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
        self.step_label.pack(side="left", padx=15)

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

        # ── Sequence List ──
        list_frame = ttk.LabelFrame(self.root, text="Click Sequence", padding=5)
        list_frame.pack(fill="both", expand=True, padx=5, pady=(5, 2))

        columns = ("idx", "desc", "x", "y", "delay", "type", "rnd_pos",
                    "rnd_time", "repeat", "checks")
        self.tree = ttk.Treeview(
            list_frame, columns=columns, show="headings", height=10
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
        self.tree.tag_configure("normal", background="white")

        # Treeview selection event -> updates pin red highlight
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", lambda e: self._edit_selected())

        # ── Action Buttons ──
        btn_frame = ttk.Frame(self.root, padding=3)
        btn_frame.pack(fill="x", padx=5)

        buttons = [
            ("➕ Add", self._add_click),
            ("📌 Insert at #", self._insert_at_position),
            ("📋 Duplicate", self._duplicate_selected),
            ("✏️ Edit", self._edit_selected),
            ("🗑️ Remove", self._remove_selected),
            ("⬆️ Up", self._move_up),
            ("⬇️ Down", self._move_down),
            ("⚡ Set Column All", self._batch_set_column),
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
            padx=20, pady=5, relief="raised", cursor="hand2"
        )
        self.start_btn.pack(side="left", padx=5)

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

    def _refresh_tree(self, sync_pins=True):
        sel = self.tree.selection()
        selected_idx = self.tree.index(sel[0]) if sel else None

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
            succ = getattr(a, "on_success", "next")
            if succ == "jump":
                checks.append(f"➔#{getattr(a, 'jump_target', 1)}")
            elif succ == "restart":
                checks.append("➔🔄")
            fail = getattr(a, "on_failure", "")
            if fail == "jump":
                checks.append(f"≠➔#{getattr(a, 'fail_jump_target', 1)}")
            elif fail == "skip":
                checks.append("≠⏭")
            elif fail == "wait_retry":
                wt = getattr(a, "wait_timeout", 0.0)
                if wt > 0:
                    checks.append(f"⏳{int(wt)}s")

            checks_str = ",".join(checks) if checks else "-"

            type_str = a.click_type
            if a.click_type == "drag":
                type_str = f"drag➔({getattr(a, 'drag_to_x', a.x)},{getattr(a, 'drag_to_y', a.y)})"
            elif a.click_type == "zoom_out":
                type_str = f"zoom_out(x{a.repeat})"
            elif a.click_type in ("none", "check_only"):
                type_str = "check_only"

            tag = "running" if i == self.current_step_index else "normal"
            self.tree.insert("", "end", values=(
                i + 1, a.description or "-", a.x, a.y,
                f"{a.delay_to_next:.1f}", type_str,
                a.randomize_pos, f"{a.randomize_time:.1f}",
                a.repeat, checks_str
            ), tags=(tag,))

        # Restore tree selection
        if selected_idx is not None:
            children = self.tree.get_children()
            if selected_idx < len(children):
                self.tree.selection_set(children[selected_idx])

        if sync_pins and hasattr(self, "pin_manager") and self.pin_manager.visible:
            self.pin_manager.update_positions()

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
        dlg.geometry("580x565")
        dlg.resizable(False, False)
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
        ttk.Label(tab1, text="Click Position:").grid(row=1, column=0, sticky="w", pady=4)
        pos_frame = ttk.Frame(tab1)
        pos_frame.grid(row=1, column=1, sticky="w", pady=4)
        ttk.Label(pos_frame, text="X:").pack(side="left")
        x_var = tk.StringVar(value=str(action.x))
        ttk.Entry(pos_frame, textvariable=x_var, width=6).pack(side="left", padx=(2, 8))
        ttk.Label(pos_frame, text="Y:").pack(side="left")
        y_var = tk.StringVar(value=str(action.y))
        ttk.Entry(pos_frame, textvariable=y_var, width=6).pack(side="left", padx=(2, 10))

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

        ttk.Button(pos_frame, text="🎯 Pick from Screen", command=pick_position).pack(side="left")

        # Action Type & Repeat
        ttk.Label(tab1, text="Action Type:").grid(row=2, column=0, sticky="w", pady=4)
        act_frame = ttk.Frame(tab1)
        act_frame.grid(row=2, column=1, sticky="w", pady=4)
        type_var = tk.StringVar(value=action.click_type)
        type_combo = ttk.Combobox(
            act_frame, textvariable=type_var, values=["left", "right", "double", "drag", "zoom_out", "read_loot", "none"],
            state="readonly", width=11
        )
        type_combo.pack(side="left")
        ttk.Label(act_frame, text="   Repeat:").pack(side="left")
        repeat_var = tk.StringVar(value=str(action.repeat))
        ttk.Entry(act_frame, textvariable=repeat_var, width=4).pack(side="left", padx=2)
        ttk.Label(act_frame, text="time(s)").pack(side="left")

        # Drag Target Coordinates (Visible when Action Type is 'drag')
        drag_frame = ttk.Frame(tab1)
        drag_frame.grid(row=3, column=0, columnspan=2, sticky="w", pady=2)
        ttk.Label(drag_frame, text="Drag To (End):").pack(side="left")
        ttk.Label(drag_frame, text=" X:").pack(side="left")
        drag_x_var = tk.StringVar(value=str(getattr(action, "drag_to_x", action.x)))
        ttk.Entry(drag_frame, textvariable=drag_x_var, width=6).pack(side="left", padx=2)
        ttk.Label(drag_frame, text=" Y:").pack(side="left")
        drag_y_var = tk.StringVar(value=str(getattr(action, "drag_to_y", action.y + 500)))
        ttk.Entry(drag_frame, textvariable=drag_y_var, width=6).pack(side="left", padx=2)

        def pick_drag_end():
            dlg.grab_release()
            dlg.withdraw()

            def on_pick_end(px, py):
                drag_x_var.set(str(px))
                drag_y_var.set(str(py))
                dlg.deiconify()
                dlg.grab_set()
                dlg.focus_force()

            self.root.after(200, lambda: PositionPicker(self.root, on_pick_end))

        ttk.Button(drag_frame, text="🎯 Pick End Pos", command=pick_drag_end).pack(side="left", padx=6)

        def _update_drag_state(*_):
            if type_var.get() == "drag":
                drag_frame.grid()
            else:
                drag_frame.grid_remove()

        type_combo.bind("<<ComboboxSelected>>", _update_drag_state)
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
        ttk.Checkbutton(
            tab2, text="☑ Enable Conditional Logic (Check pixel condition before executing)",
            variable=pixel_var
        ).pack(anchor="w", pady=(0, 6))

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

        # ── Group 3: Workflow Routing (IF / ELIF / ELSE) ──
        lf3 = ttk.LabelFrame(tab2, text="⚡ Workflow Routing (IF / ELIF / ELSE)", padding=6)
        lf3.pack(fill="x", expand=False, pady=(0, 4))

        # On Match (TRUE)
        row_true = ttk.Frame(lf3)
        row_true.pack(fill="x", pady=2)
        ttk.Label(row_true, text="IF Matched (TRUE):", width=18).pack(side="left")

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

        jump_lbl = ttk.Label(row_true, text="➔ Step #:")
        jump_lbl.pack(side="left")
        jump_var = tk.StringVar(value=str(getattr(action, "jump_target", 1)))
        jump_entry = ttk.Entry(row_true, textvariable=jump_var, width=4)
        jump_entry.pack(side="left", padx=(2, 0))

        # On Mismatch (FALSE)
        row_false = ttk.Frame(lf3)
        row_false.pack(fill="x", pady=2)
        ttk.Label(row_false, text="IF Mismatch (FALSE):", width=18).pack(side="left")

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

        fail_jump_lbl = ttk.Label(row_false, text="➔ Step #:")
        fail_jump_lbl.pack(side="left")
        fail_jump_var = tk.StringVar(value=str(getattr(action, "fail_jump_target", 1)))
        fail_jump_entry = ttk.Entry(row_false, textvariable=fail_jump_var, width=4)
        fail_jump_entry.pack(side="left", padx=(2, 0))

        timeout_lbl = ttk.Label(row_false, text="  Max Wait:")
        timeout_lbl.pack(side="left")
        cur_wt = getattr(action, "wait_timeout", 0.0)
        timeout_var = tk.StringVar(value=str(int(cur_wt)) if cur_wt > 0 else "0")
        timeout_entry = ttk.Entry(row_false, textvariable=timeout_var, width=4)
        timeout_entry.pack(side="left", padx=2)
        timeout_sec_lbl = ttk.Label(row_false, text="s")
        timeout_sec_lbl.pack(side="left")

        def _update_succ_state(*_):
            if "Jump" in succ_var.get():
                jump_entry.config(state="normal")
                jump_lbl.config(foreground="black")
            else:
                jump_entry.config(state="disabled")
                jump_lbl.config(foreground="#999999")

        def _update_fail_state(*_):
            is_jump = "Jump" in fail_var.get()
            is_wait = "Wait" in fail_var.get()
            is_watch = "WATCH" in logic_var.get()

            if is_jump:
                fail_jump_entry.config(state="normal")
                fail_jump_lbl.config(foreground="black")
            else:
                fail_jump_entry.config(state="disabled")
                fail_jump_lbl.config(foreground="#999999")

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

        succ_combo.bind("<<ComboboxSelected>>", _update_succ_state)
        fail_combo.bind("<<ComboboxSelected>>", _update_fail_state)
        logic_combo.bind("<<ComboboxSelected>>", _update_fail_state)
        _update_succ_state()
        _update_fail_state()

        # Comprehensive Condition Test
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
                            if overall:
                                succ_choice = succ_var.get()
                                if "Jump" in succ_choice:
                                    route = f"Execute click ➔ Jump to Step #{jump_var.get()}"
                                elif "Restart" in succ_choice:
                                    route = "Execute click ➔ Restart loop from Step 1"
                                elif "Stop" in succ_choice:
                                    route = "Execute click ➔ Stop sequence"
                                else:
                                    route = "Execute click ➔ Continue to Next Op"
                                report_lines.append(f"Action: {route}")
                            else:
                                fail_choice = fail_var.get()
                                if "Skip" in fail_choice:
                                    route = "Skip click ➔ Go to next step (ELIF)"
                                elif "Jump" in fail_choice:
                                    route = f"Skip click ➔ Jump to Step #{fail_jump_var.get()} (ELSE branch)"
                                elif "Wait" in fail_choice:
                                    route = "Hold click ➔ Wait & retry until condition matches"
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

        ttk.Button(
            lf3, text="🔍 Test Entire Condition (Pixel 1 + Pixel 2 Rule)",
            command=test_full_condition
        ).pack(fill="x", pady=(4, 2))

        # ── Bottom Bar Buttons & Save Handler ──
        ttk.Label(
            bottom_bar, text="💡 Tip: Tab 1 = Click & Timing | Tab 2 = IF/ELIF/ELSE & Pixels",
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
                    check_pixel=pixel_var.get(),
                    reference_color=self._ref_color if pixel_var.get() else None,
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
                    # Workflow Routing
                    on_success=on_succ_val,
                    jump_target=int(jump_var.get() or "1"),
                    on_failure=on_fail_val,
                    fail_jump_target=int(fail_jump_var.get() or "1"),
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

    def _add_click(self):
        def on_save(action):
            self.click_actions.append(action)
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
                self.click_actions.insert(insert_idx, action)

            self._open_action_dialog(save_callback=on_save)

        pos_entry.bind("<Return>", on_confirm)
        ttk.Button(frame, text="Next →", command=on_confirm).pack(pady=8)

    def _edit_selected(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select", "Select a row to edit.")
            return
        idx = self.tree.index(sel[0])
        action = self.click_actions[idx]

        def on_save(new_action):
            self.click_actions[idx] = new_action

        self._open_action_dialog(action=action, save_callback=on_save)

    def _duplicate_selected(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select", "Select a row to duplicate.")
            return
        idx = self.tree.index(sel[0])
        clone = copy.deepcopy(self.click_actions[idx])
        clone.description = f"{clone.description} (copy)" if clone.description else "(copy)"
        self.click_actions.insert(idx + 1, clone)
        self._refresh_tree()

    def _remove_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        idx = self.tree.index(sel[0])
        del self.click_actions[idx]
        self._refresh_tree()

    def _move_up(self):
        sel = self.tree.selection()
        if not sel:
            return
        idx = self.tree.index(sel[0])
        if idx > 0:
            self.click_actions[idx], self.click_actions[idx - 1] = \
                self.click_actions[idx - 1], self.click_actions[idx]
            self._refresh_tree()
            children = self.tree.get_children()
            self.tree.selection_set(children[idx - 1])

    def _move_down(self):
        sel = self.tree.selection()
        if not sel:
            return
        idx = self.tree.index(sel[0])
        if idx < len(self.click_actions) - 1:
            self.click_actions[idx], self.click_actions[idx + 1] = \
                self.click_actions[idx + 1], self.click_actions[idx]
            self._refresh_tree()
            children = self.tree.get_children()
            self.tree.selection_set(children[idx + 1])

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
            ("Click Type (left/right/double)", "click_type", str, "left"),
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
                    if new_val not in ["left", "right", "double"]:
                        raise ValueError("Click type must be 'left', 'right', or 'double'")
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
            # Capture current BlueStacks window if not already saved
            if self.baseline_window_rect is None:
                bs_rect = get_bluestacks_rect()
                if bs_rect:
                    self.baseline_window_rect = {
                        "x": bs_rect[0], "y": bs_rect[1],
                        "w": bs_rect[2], "h": bs_rect[3]
                    }

            data = {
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
                },
                "actions": [a.to_dict() for a in self.click_actions],
            }
            with open(path, "w") as f:
                json.dump(data, f, indent=2)
            self._log(f"💾 Saved {len(self.click_actions)} ops to {os.path.basename(path)}")

    def _load_sequence(self):
        seq_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sequences")
        os.makedirs(seq_dir, exist_ok=True)
        path = filedialog.askopenfilename(
            filetypes=[("JSON files", "*.json")],
            initialdir=seq_dir
        )
        if path:
            with open(path) as f:
                data = json.load(f)

            self.loop_mode_var.set(data.get("loop_mode", "infinite"))
            self.loop_count_var.set(data.get("loop_count", "5"))
            self.duration_var.set(data.get("duration_minutes", "30"))

            settings = data.get("settings", {})
            self.human_mode_var.set(settings.get("human_mode", True))
            self.speed_var.set(settings.get("speed", "1.0"))
            self.overshoot_var.set(settings.get("overshoot", "30"))
            self.countdown_var.set(settings.get("countdown", "3"))
            self.beep_var.set(settings.get("beep", True))

            self.baseline_window_rect = data.get("baseline_window_rect", None)
            self.click_actions = [ClickAction.from_dict(d) for d in data["actions"]]
            self._refresh_tree()
            self._log(f"📂 Loaded {len(self.click_actions)} ops from {os.path.basename(path)}")

            # Check if BlueStacks window has moved compared to saved baseline
            if self.baseline_window_rect:
                self.root.after(300, lambda: self._open_window_align_dialog(auto_check=True))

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

        # Card 3: Session & Speed
        sess_box = tk.LabelFrame(
            cards_frame, text="⚡ Total Farm Speed", font=("Segoe UI", 9, "bold"),
            bg="#18232c", fg="#00e5ff", bd=1, padx=8, pady=4
        )
        sess_box.pack(side="left", fill="both", expand=True, padx=(4, 0))

        self.lbl_panel_total_speed = tk.Label(
            sess_box, text="0 Loot / hr", font=("Consolas", 13, "bold"),
            bg="#18232c", fg="#00e5ff"
        )
        self.lbl_panel_total_speed.pack(anchor="w")

        self.lbl_panel_time_runs = tk.Label(
            sess_box, text="⏱ Time: 00h 00m 00s  •  🔁 0 Attacks", font=("Segoe UI", 8),
            bg="#18232c", fg="#cccccc"
        )
        self.lbl_panel_time_runs.pack(anchor="w")

        self.lbl_panel_total_gain = tk.Label(
            sess_box, text="Total Gained: +0 Loot", font=("Segoe UI", 8, "bold"),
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

    def _read_resources_safe(self) -> dict:
        """Attempts to capture and read Gold and Elixir from BlueStacks window."""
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
        return self.resource_reader.read(win_rect_dict)

    def _wait_and_update_loot(self, iteration=1, max_wait_sec=12.0, reason="loop_restart"):
        """
        Polls the BlueStacks screen waiting for cloud transition animation to clear
        and resource bars to become visible with valid digits.
        """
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
                g = res["gold"]
                e = res["elixir"]
                # Must be valid non-trivial numbers
                if g is not None and e is not None and (g > 500 or e > 500):
                    self.loot_tracker.update_resources(g, e, increment_run=(iteration > 1))
                    m = self.loot_tracker.get_metrics()
                    self._log(
                        f"📊 Live Loot Update [Run {iteration}]: 🪙 Gold={g:,} (+{m['gold_gained']:,}), "
                        f"🧪 Elixir={e:,} (+{m['elixir_gained']:,}) | ⚡ Speed: {m['total_rate_hr']:,.0f}/hr"
                    )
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
                g = res["gold"]
                e = res["elixir"]
                self.loot_tracker.update_resources(g, e, increment_run=(iteration > 1 or is_final))
                m = self.loot_tracker.get_metrics()
                self._log(
                    f"📊 Loot Update [Run {iteration}]: Gold={g:,} (+{m['gold_gained']:,}), "
                    f"Elixir={e:,} (+{m['elixir_gained']:,}) | Speed: {m['total_rate_hr']:,.0f}/hr"
                )
        except Exception as ex:
            self._log(f"⚠️ Loot check error: {ex}")

    def _test_read_resources_now(self):
        """Immediately captures and reads resources from BlueStacks screen."""
        self._log("🔍 Scanning screen for Clash of Clans Gold & Elixir...")
        res = self._read_resources_safe()
        if res.get("success"):
            g = res["gold"]
            e = res["elixir"]
            self._log(f"✅ Resource Read Success: 🪙 Gold={g:,} | 🧪 Elixir={e:,}")
            if not self.loot_tracker.is_active:
                if self.loot_tracker.start_gold is None:
                    self.loot_tracker.start_session(initial_gold=g, initial_elixir=e)
                else:
                    self.loot_tracker.update_resources(g, e)
            else:
                self.loot_tracker.update_resources(g, e)
            messagebox.showinfo(
                "Resource Read Success",
                f"✅ Successfully read Clash of Clans resources!\n\n"
                f"🪙 Gold:   {g:,}\n"
                f"🧪 Elixir: {e:,}"
            )
        else:
            err = res.get("error", "Could not detect numbers in resource bars.")
            raw_g = res.get("raw_gold", "")
            raw_e = res.get("raw_elixir", "")
            self._log(f"⚠️ Read warning: {err} (Raw Gold: '{raw_g}', Raw Elixir: '{raw_e}')")
            messagebox.showwarning(
                "Resource Read Notice",
                f"⚠️ Could not detect complete resource numbers.\n\n"
                f"Reason: {err}\n"
                f"Raw detected: Gold='{raw_g}', Elixir='{raw_e}'\n\n"
                f"Tip: Make sure BlueStacks is showing the Home Village where Gold and Elixir bars are visible at top right, or click 'Calibrate Area'."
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
            text="Verify that the preview below clearly captures both the Gold and Elixir bars.",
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
                if res.get("success"):
                    result_label.config(
                        text=f"✅ Detection Success: 🪙 Gold={g:,} | 🧪 Elixir={e:,}",
                        foreground="#28a745"
                    )
                else:
                    result_label.config(
                        text=f"⚠️ Partial / Unread: Gold='{res.get('raw_gold')}', Elixir='{res.get('raw_elixir')}'",
                        foreground="#d9534f"
                    )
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
        self.human_mode = self.human_mode_var.get()
        try:
            self.movement_speed = float(self.speed_var.get())
        except ValueError:
            self.movement_speed = 1.0
        try:
            self.overshoot_chance = int(self.overshoot_var.get()) / 100.0
        except ValueError:
            self.overshoot_chance = 0.3
        self.timing_sigma = 0.2
        try:
            self.start_countdown_sec = int(self.countdown_var.get())
        except ValueError:
            self.start_countdown_sec = 3
        self.beep_enabled = self.beep_var.get()

    def _build_checks_config(self, action):
        """Construct full checks config including compound multi-pixel settings."""
        return {
            "check_focus": action.check_focus,
            "check_bounds": action.check_bounds,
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

        if action.on_failure == FAIL_PAUSE_BEEP:
            if self.beep_enabled:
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
            if self.beep_enabled:
                beep_async(beep_warning, count=1, freq=800, duration_ms=300)
            return "continue"

        elif action.on_failure == FAIL_WAIT_RETRY:
            if self.beep_enabled:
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

                now = time.time()
                # Check dynamic timeout
                if timeout > 0 and (now - start_wait) >= timeout:
                    self._log(f"⏱ Timeout ({int(timeout)}s) reached waiting for [{check_result.check_name}]. Continuing.")
                    return "skip"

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

        # Potential Stage 2 troop step (scan forward for first step with check_pixel & reference_color that is not return-home / restart)
        stage2_step = None
        stage2_idx = None
        for i in range(action_index + 1, len(self.click_actions)):
            cand = self.click_actions[i]
            if cand.check_pixel and cand.reference_color and cand.on_success != "restart":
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
                    last_idx = len(self.click_actions) - 1
                    self._log(f"↪ Jumping to final Step #{last_idx + 1} ({self.click_actions[last_idx].description}) to execute Return Home!")
                    return ("jump", last_idx)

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
        self._highlight_step(action_index)

        # ── Battle Watcher Mode (Dynamic 0-55s multi-signal watcher) ──
        if getattr(action, "pixel_logic", "") == "WATCH" and action.check_pixel:
            return self._perform_watch_mode(action, action_index)

        # ── Step 16 / Return Home Sync: Dynamically inherit from final Return Home step ──
        if "return home" in (action.description or "").lower() and action_index < len(self.click_actions) - 1:
            last_step = self.click_actions[-1]
            if "return home" in (last_step.description or "").lower():
                action.x = last_step.x
                action.y = last_step.y
                action.reference_color = last_step.reference_color
                action.pixel_tolerance = getattr(last_step, "pixel_tolerance", 30)
                action.pixel_radius = getattr(last_step, "pixel_radius", 5)
                action.pixel_mode = getattr(last_step, "pixel_mode", "rgb_hue")
                action.jump_target = len(self.click_actions)

        # ── Stage 2 Win Priority Override (Ignore Return Home on green grass false positive) ──
        if "return home" in (action.description or "").lower() and action_index + 1 < len(self.click_actions):
            next_action = self.click_actions[action_index + 1]
            if next_action.check_pixel and next_action.reference_color:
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

        # ── Zoom Out Action (Ctrl + Minus) ──
        if action.click_type == "zoom_out":
            if action.check_focus and not check_bluestacks_focus():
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
                target = max(1, getattr(action, "jump_target", 1))
                return ("jump", target - 1)
            elif succ == SUCCESS_RESTART:
                return ("restart", 0)
            elif succ == SUCCESS_STOP:
                return ("stop", None)
            return ("next", action_index + 1)

        # ── Read / Track Loot Action (pure scan, no click) ──
        if action.click_type in ("read_loot", "track_loot"):
            desc = action.description or "Read / Track Loot"
            self._log(f"📊 [{action_index+1}] {desc} — Scanning resources...")
            self._wait_and_update_loot(iteration=self.loot_tracker.runs_completed + 1, max_wait_sec=10.0)
            delay = max(0.1, action.delay_to_next)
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
                target = max(1, getattr(action, "jump_target", 1))
                return ("jump", target - 1)
            elif succ == SUCCESS_RESTART:
                return ("restart", 0)
            elif succ == SUCCESS_STOP:
                return ("stop", None)
            return ("next", action_index + 1)

        # ── Camera Drag / Pan Action ──
        if action.click_type == "drag":
            if action.check_focus and not check_bluestacks_focus():
                self._log("⚠️ BlueStacks not focused for drag — waiting briefly...")
                time.sleep(0.3)
            dx_end = getattr(action, "drag_to_x", action.x)
            dy_end = getattr(action, "drag_to_y", action.y + 500)
            desc = action.description or "Camera Drag"
            self._log(f"↔ [{action_index+1}] {desc}: Dragging from ({action.x},{action.y}) to ({dx_end},{dy_end})")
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
                target = max(1, getattr(action, "jump_target", 1))
                return ("jump", target - 1)
            elif succ == SUCCESS_RESTART:
                return ("restart", 0)
            elif succ == SUCCESS_STOP:
                return ("stop", None)
            return ("next", action_index + 1)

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
                if self.beep_enabled:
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
                if not self.pause_event.is_set():
                    # Paused — don't count this time
                    time.sleep(0.1)
                    continue
                chunk = min(0.05, delay - elapsed)
                time.sleep(chunk)
                elapsed += chunk

        # ── Check Cart Collection / Mid-loop Resource Changes ──
        if hasattr(self, "auto_track_loot_var") and self.auto_track_loot_var.get() and hasattr(self, "loot_tracker") and self.loot_tracker.is_active:
            desc_lower = (action.description or "").lower()
            if any(k in desc_lower for k in ("collect", "cancel", "cart", "attack")):
                try:
                    res = self._read_resources_safe()
                    if res.get("success"):
                        g, e = res["gold"], res["elixir"]
                        cg = self.loot_tracker.current_gold or 0
                        ce = self.loot_tracker.current_elixir or 0
                        if (g is not None and g > cg) or (e is not None and e > ce):
                            self.loot_tracker.update_resources(g, e, increment_run=False)
                            m = self.loot_tracker.get_metrics()
                            self._log(
                                f"🛒 Cart Loot Updated: 🪙 Gold={g:,} (+{m['gold_gained']:,}), "
                                f"🧪 Elixir={e:,} (+{m['elixir_gained']:,}) | ⚡ Speed: {m['total_rate_hr']:,.0f}/hr"
                            )
                except Exception:
                    pass

        # ── Workflow routing on successful click ──
        succ = getattr(action, "on_success", SUCCESS_NEXT)
        if succ == SUCCESS_JUMP:
            target = max(1, getattr(action, "jump_target", 1))
            self._log(f"↪ Condition met & clicked — Jumping to Step #{target}")
            return ("jump", target - 1)
        elif succ == SUCCESS_RESTART:
            self._log("🔄 Condition met & clicked — Restarting loop from Step 1")
            return ("restart", 0)
        elif succ == SUCCESS_STOP:
            self._log("⏹ Condition met & clicked — Stopping sequence")
            return ("stop", None)

        return ("next", action_index + 1)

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
                if iteration > 1 and hasattr(self, "auto_track_loot_var") and self.auto_track_loot_var.get():
                    self._wait_and_update_loot(iteration=iteration, max_wait_sec=12.0)

                idx = 0
                n_actions = len(self.click_actions)
                while idx < n_actions:
                    if self.stop_event.is_set():
                        break
                    # Check duration mid-loop
                    if loop_mode == "duration" and (time.time() - start_time) >= duration_sec:
                        break

                    action = self.click_actions[idx]
                    outcome, next_target = self._perform_click(action, idx)

                    if outcome == "stop" or self.stop_event.is_set():
                        break
                    elif outcome == "restart":
                        # Match ended & Return Home clicked: wait for clouds to clear & update loot
                        if hasattr(self, "auto_track_loot_var") and self.auto_track_loot_var.get():
                            self._wait_and_update_loot(iteration=iteration + 1, max_wait_sec=12.0)
                        iteration += 1
                        idx = 0
                    elif outcome == "jump":
                        # If jumping back to step 1 (home village), also wait for clouds & update loot
                        if next_target == 0 and hasattr(self, "auto_track_loot_var") and self.auto_track_loot_var.get():
                            self._wait_and_update_loot(iteration=iteration + 1, max_wait_sec=12.0)
                            iteration += 1
                        idx = max(0, min(next_target, n_actions - 1))
                    else:  # "next"
                        idx += 1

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
                    self._log(
                        f"🏁 Farm Session Complete: Time: {m['elapsed_str']} | "
                        f"🪙 +{m['gold_gained']:,} Gold ({m['gold_rate_hr']:,.0f}/hr) | "
                        f"🧪 +{m['elixir_gained']:,} Elixir ({m['elixir_rate_hr']:,.0f}/hr) | "
                        f"⚡ Speed: {m['total_rate_hr']:,.0f} Loot/hr | 🔁 {m['runs_completed']} Runs"
                    )
                except Exception:
                    pass
            self.root.after(0, self._set_stopped)
            self._log("⏹ Stopped.")
            if self.beep_enabled:
                beep_async(beep_info)

    # ═══════════════════════════════════════════════════════════════════
    #  START / PAUSE / STOP
    # ═══════════════════════════════════════════════════════════════════

    def _start_clicker(self):
        if not self.click_actions:
            messagebox.showinfo("Empty", "Add at least one operation first.")
            return
        if self.is_running:
            return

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

        self.is_running = True
        self.is_paused = False
        self.stop_event.clear()
        self.pause_event.set()

        self.start_btn.config(state="disabled", bg="#999")
        self.pause_btn.config(state="normal")
        self.stop_btn.config(state="normal")
        self.status_label.config(text="▶️ RUNNING", foreground="green")

        # Start loot analytics session & record starting baseline
        if hasattr(self, "auto_track_loot_var") and self.auto_track_loot_var.get():
            self.loot_tracker.start_session()
            init_res = self._read_resources_safe()
            if init_res.get("success"):
                g = init_res["gold"]
                e = init_res["elixir"]
                self.loot_tracker.update_resources(g, e)
                self._log(f"📊 Starting Loot Baseline: 🪙 Gold={g:,} | 🧪 Elixir={e:,}")

        # Countdown
        countdown = self.start_countdown_sec
        if countdown > 0:
            self._log(f"Starting in {countdown} seconds...")
            self.status_label.config(text=f"Starting in {countdown}...")

            def countdown_tick(remaining):
                if remaining <= 0 or self.stop_event.is_set():
                    if not self.stop_event.is_set():
                        self.status_label.config(text="▶️ RUNNING", foreground="green")
                        self._log("🚀 Go!")
                        if self.beep_enabled:
                            beep_async(beep_success)
                        self.clicker_thread = threading.Thread(
                            target=self._clicker_loop, daemon=True
                        )
                        self.clicker_thread.start()
                    return
                self.status_label.config(text=f"Starting in {remaining}...")
                self._log(f"  {remaining}...")
                if self.beep_enabled:
                    beep_async(beep_info, freq=600, duration_ms=150)
                self.root.after(1000, countdown_tick, remaining - 1)

            countdown_tick(countdown)
        else:
            if self.beep_enabled:
                beep_async(beep_success)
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

    def _stop_clicker(self):
        if not self.is_running:
            return
        self.stop_event.set()
        self.pause_event.set()  # Unblock if paused
        self._log("⏹ Stopping...")
        try:
            from input_sender import mouse_up, get_cursor_pos
            cx, cy = get_cursor_pos()
            mouse_up(cx, cy)
        except Exception:
            pass
        if hasattr(self, "clicker_thread") and (not self.clicker_thread.is_alive()):
            self._set_stopped()

    def _set_stopped(self):
        self.is_running = False
        self.is_paused = False
        if hasattr(self, "loot_tracker"):
            self.loot_tracker.stop_session()
        self.current_step_index = -1
        self.status_label.config(text="⏹ Stopped", foreground="black")
        self.start_btn.config(state="normal", bg="#28a745")
        self.pause_btn.config(state="disabled", text="⏸️  PAUSE")
        self.stop_btn.config(state="disabled")
        self.step_label.config(text="")
        self._refresh_tree()

    # ═══════════════════════════════════════════════════════════════════
    #  LIFECYCLE
    # ═══════════════════════════════════════════════════════════════════

    def _on_close(self):
        self.stop_event.set()
        self.pause_event.set()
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
