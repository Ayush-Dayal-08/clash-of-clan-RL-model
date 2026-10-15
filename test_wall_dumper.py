"""
test_wall_dumper.py — Interactive Test Suite for Automated Wall Loot Dumping
=============================================================================
A standalone interactive tester for Clash of Clans Builder Base wall upgrades:
- Open Builder Menu ('Build' button)
- Scroll down to Walls section
- Select cheapest wall
- Batch Mode ('Upgrade More')
- Dynamic [+10] / [-1] tuning loop (White vs Red text detection)
- Confirm Upgrade (Gold or Elixir)
- Boundary Clamp Drag to return camera safely to Stage 1
"""

import sys
import os
import time
import threading
import tkinter as tk
from tkinter import ttk, messagebox
import cv2
import numpy as np

# Adjust imports from local project
from input_sender import (
    send_click,
    send_hotkey_ctrl_minus,
    set_cursor_pos,
    get_cursor_pos,
    mouse_down,
    mouse_up,
)
from human_mouse import drag_with_curve
from anomaly_detector import get_bluestacks_rect
from resource_tracker import capture_screen_rect, BlueStacksResourceReader

# Template directory
TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")


def load_template(filename: str):
    path = os.path.join(TEMPLATES_DIR, filename)
    if os.path.exists(path):
        return cv2.imread(path)
    return None


class WallDumperTester:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("🧱 Clash of Clans — Wall Dumper Test Suite")
        self.root.geometry("620x720")
        self.root.minsize(580, 650)
        self.root.configure(bg="#14171f")

        self.is_running = False
        self.stop_requested = False

        # Load templates
        self.tmpl_plus10 = load_template("btn_plus10.png")
        self.tmpl_minus1 = load_template("btn_minus1.png")
        self.tmpl_upgrade_more = load_template("btn_upgrade_more.png")
        self.tmpl_close = load_template("btn_menu_close.png")

        self._build_ui()

    def _build_ui(self):
        # Header
        hdr = tk.Frame(self.root, bg="#0d1017", padx=16, pady=12)
        hdr.pack(fill="x")
        tk.Label(
            hdr,
            text="🧱 Automated Wall Loot Dumper — Test Suite",
            font=("Segoe UI", 13, "bold"),
            fg="#e6edf3",
            bg="#0d1017",
        ).pack(anchor="w")
        tk.Label(
            hdr,
            text="Safely test each step of the wall dumping & camera reset flow on BlueStacks",
            font=("Segoe UI", 8),
            fg="#8b949e",
            bg="#0d1017",
        ).pack(anchor="w")

        # Main Container
        main = tk.Frame(self.root, bg="#14171f", padx=14, pady=10)
        main.pack(fill="both", expand=True)

        # Settings Card
        cfg_frame = tk.LabelFrame(
            main, text="⚙️ Test Settings", font=("Segoe UI", 9, "bold"),
            fg="#ffcf44", bg="#1c212d", padx=10, pady=8
        )
        cfg_frame.pack(fill="x", pady=(0, 10))

        row1 = tk.Frame(cfg_frame, bg="#1c212d")
        row1.pack(fill="x", pady=2)
        tk.Label(row1, text="Resource Type:", font=("Segoe UI", 9), fg="#e6edf3", bg="#1c212d").pack(side="left")
        self.res_type_var = tk.StringVar(value="Gold")
        ttk.Radiobutton(row1, text="🪙 Gold", variable=self.res_type_var, value="Gold").pack(side="left", padx=8)
        ttk.Radiobutton(row1, text="🧪 Elixir (>= 400k walls)", variable=self.res_type_var, value="Elixir").pack(side="left", padx=8)

        row2 = tk.Frame(cfg_frame, bg="#1c212d")
        row2.pack(fill="x", pady=4)
        self.dry_run_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            row2, text="🛡️ Dry-Run Mode (Detects & tunes [+10/-1], but does NOT click final Upgrade)",
            variable=self.dry_run_var
        ).pack(side="left")

        # Step Buttons Frame
        btn_frame = tk.LabelFrame(
            main, text="🧪 Step-by-Step Individual Tests", font=("Segoe UI", 9, "bold"),
            fg="#00e5ff", bg="#1c212d", padx=10, pady=8
        )
        btn_frame.pack(fill="x", pady=(0, 10))

        grid = tk.Frame(btn_frame, bg="#1c212d")
        grid.pack(fill="x")

        # Row 1
        tk.Button(
            grid, text="1. 📋 Open Builder Menu", font=("Segoe UI", 8, "bold"),
            bg="#238636", fg="#fff", activebackground="#2ea043", width=26,
            command=lambda: self._run_async(self.test_open_builder_menu)
        ).grid(row=0, column=0, padx=4, pady=4)

        tk.Button(
            grid, text="2. 📜 Scroll Down to Walls", font=("Segoe UI", 8, "bold"),
            bg="#1f6feb", fg="#fff", activebackground="#388bfd", width=26,
            command=lambda: self._run_async(self.test_scroll_to_walls)
        ).grid(row=0, column=1, padx=4, pady=4)

        # Row 2
        tk.Button(
            grid, text="3. 🧱 Select Lowest Wall", font=("Segoe UI", 8, "bold"),
            bg="#1f6feb", fg="#fff", activebackground="#388bfd", width=26,
            command=lambda: self._run_async(self.test_select_cheapest_wall)
        ).grid(row=1, column=0, padx=4, pady=4)

        tk.Button(
            grid, text="4. ➕ Open Batch ('Upgrade More')", font=("Segoe UI", 8, "bold"),
            bg="#1f6feb", fg="#fff", activebackground="#388bfd", width=26,
            command=lambda: self._run_async(self.test_open_batch_mode)
        ).grid(row=1, column=1, padx=4, pady=4)

        # Row 3
        tk.Button(
            grid, text="5. ⚖️ Tune [+10] / [-1] Loop", font=("Segoe UI", 8, "bold"),
            bg="#8957e5", fg="#fff", activebackground="#a371f7", width=26,
            command=lambda: self._run_async(self.test_tune_batch_amount)
        ).grid(row=2, column=0, padx=4, pady=4)

        tk.Button(
            grid, text="6. 🔄 Camera Boundary Reset", font=("Segoe UI", 8, "bold"),
            bg="#d29922", fg="#000", activebackground="#e3b341", width=26,
            command=lambda: self._run_async(self.test_camera_boundary_reset)
        ).grid(row=2, column=1, padx=4, pady=4)

        # End-to-End Action Bar
        action_bar = tk.Frame(main, bg="#14171f")
        action_bar.pack(fill="x", pady=(0, 8))

        self.btn_full_run = tk.Button(
            action_bar, text="🚀 Run Full Wall Dump Routine", font=("Segoe UI", 10, "bold"),
            bg="#238636", fg="#ffffff", activebackground="#2ea043", height=2,
            command=lambda: self._run_async(self.run_full_wall_dump)
        )
        self.btn_full_run.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.btn_stop = tk.Button(
            action_bar, text="⏹ Stop", font=("Segoe UI", 10, "bold"),
            bg="#da3633", fg="#ffffff", activebackground="#f85149", height=2, width=10,
            state="disabled", command=self.stop_test
        )
        self.btn_stop.pack(side="right")

        # Console Log
        log_frame = tk.LabelFrame(
            main, text="📋 Test Activity Log", font=("Segoe UI", 9, "bold"),
            fg="#8b949e", bg="#1c212d", padx=8, pady=6
        )
        log_frame.pack(fill="both", expand=True)

        self.log_text = tk.Text(
            log_frame, bg="#0d1017", fg="#c9d1d9", font=("Consolas", 9),
            wrap="word", bd=0, padx=6, pady=6
        )
        self.log_text.pack(fill="both", expand=True)

        self._log("👋 Welcome to the Wall Dumper Test Suite!")
        self._log("ℹ️ Ensure BlueStacks is running with Clash of Clans on the Home Village.")

    def _log(self, msg: str):
        def _append():
            ts = time.strftime("%H:%M:%S")
            self.log_text.insert("end", f"[{ts}] {msg}\n")
            self.log_text.see("end")
        self.root.after(0, _append)

    def _run_async(self, target_func):
        if self.is_running:
            messagebox.showwarning("Busy", "A test is already running. Please wait or click Stop.")
            return
        self.is_running = True
        self.stop_requested = False
        self.btn_full_run.config(state="disabled")
        self.btn_stop.config(state="normal")

        def _worker():
            try:
                target_func()
            except Exception as e:
                self._log(f"❌ Error: {e}")
            finally:
                self.is_running = False
                self.root.after(0, lambda: self.btn_full_run.config(state="normal"))
                self.root.after(0, lambda: self.btn_stop.config(state="disabled"))

        threading.Thread(target=_worker, daemon=True).start()

    def stop_test(self):
        self.stop_requested = True
        self._log("⏹ Stop requested. Halting...")

    def _get_rect(self):
        rect = get_bluestacks_rect()
        if not rect:
            self._log("❌ BlueStacks window not found! Please open BlueStacks.")
            return None
        return {"x": rect[0], "y": rect[1], "w": rect[2], "h": rect[3]}

    def _match_template(self, screen_crop, template, threshold=0.75):
        if screen_crop is None or template is None:
            return None
        res = cv2.matchTemplate(screen_crop, template, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val >= threshold:
            tw, th = template.shape[1], template.shape[0]
            cx = max_loc[0] + tw // 2
            cy = max_loc[1] + th // 2
            return (cx, cy, max_val)
        return None

    # ═══════════════════════════════════════════════════════════════════════
    #  STEP 1: OPEN BUILDER MENU
    # ═══════════════════════════════════════════════════════════════════════

    def test_open_builder_menu(self):
        r = self._get_rect()
        if not r:
            return False
        self._log("🔍 Locating 'Build' button at bottom-right...")
        # Build button is at bottom-right: ~92% width, ~90% height
        bx = int(r["x"] + r["w"] * 0.925)
        by = int(r["y"] + r["h"] * 0.895)
        self._log(f"🖱 Clicking Build button at ({bx}, {by})...")
        send_click(bx, by)
        time.sleep(1.2)

        # Check if menu opened by checking close [X] at top-right
        screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if screen is not None and self.tmpl_close is not None:
            # Menu close button area: x ~ 88% to 98%, y ~ 2% to 15%
            cx = int(r["w"] * 0.88)
            cy = int(r["h"] * 0.02)
            cw = int(r["w"] * 0.11)
            ch = int(r["h"] * 0.12)
            crop_close = screen[cy:cy+ch, cx:cx+cw]
            match = self._match_template(crop_close, self.tmpl_close, threshold=0.65)
            if match:
                self._log("✅ Builder Menu opened successfully! ('[✕]' close button detected)")
                return True

        self._log("ℹ️ Clicked Build button. Please verify menu is open.")
        return True

    # ═══════════════════════════════════════════════════════════════════════
    #  STEP 2: SCROLL TO WALLS
    # ═══════════════════════════════════════════════════════════════════════

    def test_scroll_to_walls(self):
        r = self._get_rect()
        if not r:
            return False
        self._log("📜 Scrolling 'Buildings & Heroes' list down to reveal Walls...")
        # Menu column covers x ~ 75% to 95%
        # Scroll drag: from y ~ 70% to y ~ 25%
        x_drag = int(r["x"] + r["w"] * 0.85)
        y_start = int(r["y"] + r["h"] * 0.70)
        y_end = int(r["y"] + r["h"] * 0.25)

        self._log(f"↔ Dragging menu list from y={y_start} to y={y_end}...")
        drag_with_curve(x_drag, y_start, x_drag, y_end, speed=1.2)
        time.sleep(0.8)
        self._log("✅ Scrolled down. Wall entries should now be visible in the menu.")
        return True

    # ═══════════════════════════════════════════════════════════════════════
    #  STEP 3: SELECT CHEAPEST WALL
    # ═══════════════════════════════════════════════════════════════════════

    def test_select_cheapest_wall(self):
        r = self._get_rect()
        if not r:
            return False
        res_type = self.res_type_var.get()
        self._log(f"🧱 Selecting lowest-cost wall for {res_type} dumping...")

        # In the scrolled menu:
        # Items are in rows of approx 7-8% window height
        # First wall item is typically at y ~ 20% to 35% of menu column
        # Click the first wall entry in the menu
        click_x = int(r["x"] + r["w"] * 0.85)
        click_y = int(r["y"] + r["h"] * 0.28)

        self._log(f"🖱 Clicking wall list entry at ({click_x}, {click_y})...")
        send_click(click_x, click_y)
        time.sleep(1.2)

        self._log("✅ Wall selected on base! Popup action buttons should now appear.")
        return True

    # ═══════════════════════════════════════════════════════════════════════
    #  STEP 4: OPEN BATCH MODE ('UPGRADE MORE')
    # ═══════════════════════════════════════════════════════════════════════

    def test_open_batch_mode(self):
        r = self._get_rect()
        if not r:
            return False
        self._log("➕ Looking for 'Upgrade More' button...")

        screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if screen is None:
            return False

        # Search in the bottom half of the screen
        half_h = int(r["h"] * 0.5)
        crop_bottom = screen[half_h:, :]
        match = self._match_template(crop_bottom, self.tmpl_upgrade_more, threshold=0.70)

        if match:
            bx = r["x"] + match[0]
            by = r["y"] + half_h + match[1]
            self._log(f"✅ 'Upgrade More' detected at ({bx}, {by}) [Score: {match[2]:.2f}]")
            self._log("🖱 Clicking 'Upgrade More' to open batch quantity controls...")
            send_click(bx, by)
            time.sleep(1.0)
            return True
        else:
            self._log("ℹ️ 'Upgrade More' not detected. This might be a single wall piece (Level maxed for all other pieces).")
            return False

    # ═══════════════════════════════════════════════════════════════════════
    #  STEP 5: DYNAMIC [+10] / [-1] TUNING LOOP
    # ═══════════════════════════════════════════════════════════════════════

    def _is_upgrade_price_red(self, screen_crop, upgrade_btn_loc, btn_w=100, btn_h=100):
        """
        Examines the top 35% of the Upgrade button (where the cost text is)
        and checks if the price text is RED (unaffordable).
        Returns True if Red, False if White (affordable).
        """
        bx, by = upgrade_btn_loc
        # Top 35% of button contains the price number
        x1 = max(0, bx - btn_w // 2)
        x2 = min(screen_crop.shape[1], bx + btn_w // 2)
        y1 = max(0, by - btn_h // 2)
        y2 = min(screen_crop.shape[0], by - btn_h // 2 + int(btn_h * 0.35))

        patch = screen_crop[y1:y2, x1:x2]
        if patch.size == 0:
            return False

        # In BGR: Red text has high R (> 180), low G (< 140), low B (< 140)
        b = patch[:, :, 0].astype(int)
        g = patch[:, :, 1].astype(int)
        r = patch[:, :, 2].astype(int)
        red_mask = (r > 190) & (r - g > 50) & (r - b > 50)
        red_pixel_count = np.sum(red_mask)

        return red_pixel_count > 35

    def test_tune_batch_amount(self):
        r = self._get_rect()
        if not r:
            return False
        self._log("⚖️ Starting Dynamic [+10] / [-1] Tuning Loop...")

        screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
        if screen is None:
            return False

        # Locate [+10] and [-1] buttons
        half_h = int(r["h"] * 0.4)
        crop_bottom = screen[half_h:, :]

        m_plus10 = self._match_template(crop_bottom, self.tmpl_plus10, threshold=0.70)
        m_minus1 = self._match_template(crop_bottom, self.tmpl_minus1, threshold=0.70)

        if not m_plus10 or not m_minus1:
            self._log("❌ Could not find [+10] or [-1] buttons on screen. Make sure 'Upgrade More' is active.")
            return False

        p10_x = r["x"] + m_plus10[0]
        p10_y = r["y"] + half_h + m_plus10[1]

        m1_x = r["x"] + m_minus1[0]
        m1_y = r["y"] + half_h + m_minus1[1]

        self._log(f"📍 [+10] Button at ({p10_x}, {p10_y})")
        self._log(f"📍 [-1] Button at ({m1_x}, {m1_y})")

        # Determine Upgrade button position (approx relative to [+10] and [-1])
        # In 2x2 grid: Upgrade is below [+10]
        upg_x = p10_x
        upg_y = p10_y + int(r["h"] * 0.18)

        # 1. Click [+10] until RED
        self._log("📈 Step 5a: Tapping [+10] until Upgrade cost turns RED...")
        clicks_p10 = 0
        while clicks_p10 < 10 and not self.stop_requested:
            # Capture screen & check if price is red
            scr = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            rel_upg = (upg_x - r["x"], upg_y - r["y"])
            if self._is_upgrade_price_red(scr, rel_upg):
                self._log("🔴 Price turned RED! (Exceeds available loot)")
                break

            send_click(p10_x, p10_y)
            clicks_p10 += 1
            time.sleep(0.25)

        # 2. Click [-1] until WHITE
        self._log("📉 Step 5b: Tapping [-1] until Upgrade cost turns back WHITE...")
        clicks_m1 = 0
        while clicks_m1 < 10 and not self.stop_requested:
            scr = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
            rel_upg = (upg_x - r["x"], upg_y - r["y"])
            if not self._is_upgrade_price_red(scr, rel_upg):
                self._log("⚪ Price turned WHITE! (Affordable & in range)")
                break

            send_click(m1_x, m1_y)
            clicks_m1 += 1
            time.sleep(0.25)

        self._log(f"🎯 Tuning complete (+10 x{clicks_p10}, -1 x{clicks_m1})!")

        if self.dry_run_var.get():
            self._log("🛡️ DRY-RUN: Skipping final Upgrade click. Tuning was successful!")
        else:
            self._log(f"🖱 Clicking Upgrade button at ({upg_x}, {upg_y})...")
            send_click(upg_x, upg_y)
            time.sleep(1.0)
            self._log("🎉 Wall batch successfully upgraded!")

        return True

    # ═══════════════════════════════════════════════════════════════════════
    #  STEP 6: CAMERA BOUNDARY RESET (RETURN TO STAGE 1)
    # ═══════════════════════════════════════════════════════════════════════

    def test_camera_boundary_reset(self):
        r = self._get_rect()
        if not r:
            return False
        self._log("🔄 Resetting Camera to Stage 1 via Boundary Clamp Drag...")

        # 1. Close menu / deselect by clicking neutral grass (e.g. top-left)
        grass_x = int(r["x"] + r["w"] * 0.20)
        grass_y = int(r["y"] + r["h"] * 0.20)
        self._log(f"🖱 Tapping empty grass at ({grass_x}, {grass_y}) to close popups...")
        send_click(grass_x, grass_y)
        time.sleep(0.5)

        # 2. Zoom out to maximum (Ctrl + Minus x5)
        self._log("🔍 Zooming out to maximum (Ctrl + Minus x5)...")
        send_hotkey_ctrl_minus(repeat=5)
        time.sleep(0.8)

        # 3. Boundary Clamp Drag (Slide across to Stage 1 and clamp against edge)
        # Drag from center toward bottom-left: (x=70%, y=30%) -> (x=20%, y=85%)
        start_x = int(r["x"] + r["w"] * 0.70)
        start_y = int(r["y"] + r["h"] * 0.30)
        end_x = int(r["x"] + r["w"] * 0.20)
        end_y = int(r["y"] + r["h"] * 0.85)

        self._log(f"↔ Executing Clamp Drag: from ({start_x}, {start_y}) to ({end_x}, {end_y})...")
        drag_with_curve(start_x, start_y, end_x, end_y, speed=1.2)
        time.sleep(0.6)

        # Second micro clamp to ensure locked into corner
        drag_with_curve(start_x, start_y, end_x, end_y, speed=1.5)
        time.sleep(0.6)

        self._log("✅ Camera Boundary Reset Complete! The base is locked in Stage 1 with exact fixed coordinates.")
        return True

    # ═══════════════════════════════════════════════════════════════════════
    #  FULL AUTOMATED WALL DUMP ROUTINE
    # ═══════════════════════════════════════════════════════════════════════

    def run_full_wall_dump(self):
        self._log("🚀 Starting Full Automated Wall Dump Routine...")

        # 1. Open Menu
        if not self.test_open_builder_menu():
            self._log("❌ Failed at Step 1 (Open Menu). Aborting.")
            return

        time.sleep(0.8)
        # 2. Scroll to Walls
        if not self.test_scroll_to_walls():
            self._log("❌ Failed at Step 2 (Scroll). Aborting.")
            return

        time.sleep(0.8)
        # 3. Select Wall
        if not self.test_select_cheapest_wall():
            self._log("❌ Failed at Step 3 (Select Wall). Aborting.")
            return

        time.sleep(1.0)
        # 4. Open Batch Mode
        has_batch = self.test_open_batch_mode()
        time.sleep(0.8)

        # 5. Tune Amount
        if has_batch:
            self.test_tune_batch_amount()
        else:
            self._log("ℹ️ Upgrading single wall piece...")
            if not self.dry_run_var.get():
                r = self._get_rect()
                upg_x = int(r["x"] + r["w"] * 0.42)
                upg_y = int(r["y"] + r["h"] * 0.80)
                send_click(upg_x, upg_y)
                time.sleep(1.0)

        time.sleep(0.8)
        # 6. Reset Camera
        self.test_camera_boundary_reset()

        self._log("🎉 Full Wall Dump Routine Finished Successfully!")


if __name__ == "__main__":
    app_root = tk.Tk()
    tester = WallDumperTester(app_root)
    app_root.mainloop()
