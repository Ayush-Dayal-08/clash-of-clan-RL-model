"""
test_wall_dumper.py — Interactive Test Suite for Automated Wall Loot Dumping
=============================================================================
Interactive GUI test suite powered by WallDumperEngine:
- Step-by-step isolated tests for each phase of wall dumping
- Real-time logging of template matching scores, button positions, and price states
- Support for Gold Only, Elixir Only (>= 400k), and Automatic Dual Dump ("Both")
- Dry-Run mode & Multi-Pass dump options
- Clean Game Restart & Camera Centering routine
"""

import time
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from wall_dumper import WallDumperEngine


class WallDumperTester:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("🧱 Clash of Clans — Wall Dumper Test Suite")
        self.root.geometry("620x780")
        self.root.minsize(580, 700)
        self.root.configure(bg="#14171f")

        self.is_running = False
        self.engine = WallDumperEngine(logger=self._log)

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
            text="Smart Elixir wall tier probing (>=400k), Gold least cost, jitter-proof tuning & Clean Game Restart",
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
        tk.Label(row1, text="Dump Strategy:", font=("Segoe UI", 9, "bold"), fg="#e6edf3", bg="#1c212d").pack(side="left")
        self.res_type_var = tk.StringVar(value="Both")
        ttk.Radiobutton(row1, text="🔄 Both (Gold then Elixir)", variable=self.res_type_var, value="Both").pack(side="left", padx=6)
        ttk.Radiobutton(row1, text="🪙 Gold Only", variable=self.res_type_var, value="Gold").pack(side="left", padx=6)
        ttk.Radiobutton(row1, text="🧪 Elixir Only (>= 400k)", variable=self.res_type_var, value="Elixir").pack(side="left", padx=6)

        row2 = tk.Frame(cfg_frame, bg="#1c212d")
        row2.pack(fill="x", pady=4)
        self.dry_run_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            row2, text="🛡️ Dry-Run Mode (Detects & tunes [+10/-1], but does NOT click final Upgrade)",
            variable=self.dry_run_var
        ).pack(side="left")

        row3 = tk.Frame(cfg_frame, bg="#1c212d")
        row3.pack(fill="x", pady=2)
        self.multi_pass_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            row3, text="🔁 Multi-Pass Dump (Repeat up to 3 passes if cheaper wall tier runs out)",
            variable=self.multi_pass_var
        ).pack(side="left")

        # Step Buttons Frame
        btn_frame = tk.LabelFrame(
            main, text="🧪 Step-by-Step Individual Tests", font=("Segoe UI", 9, "bold"),
            fg="#00e5ff", bg="#1c212d", padx=10, pady=8
        )
        btn_frame.pack(fill="x", pady=(0, 10))

        grid = tk.Frame(btn_frame, bg="#1c212d")
        grid.pack(fill="x")

        self.step_buttons = []

        b1 = tk.Button(
            grid, text="1. 📋 Open Builder Menu", font=("Segoe UI", 8, "bold"),
            bg="#238636", fg="#fff", activebackground="#2ea043", width=26,
            command=lambda: self._run_async(self.engine.open_builder_menu)
        )
        b1.grid(row=0, column=0, padx=4, pady=4)
        self.step_buttons.append(b1)

        b2 = tk.Button(
            grid, text="2. 📜 Scan Full Menu to Walls", font=("Segoe UI", 8, "bold"),
            bg="#1f6feb", fg="#fff", activebackground="#388bfd", width=26,
            command=lambda: self._run_async(self.engine.scroll_to_walls)
        )
        b2.grid(row=0, column=1, padx=4, pady=4)
        self.step_buttons.append(b2)

        b3a = tk.Button(
            grid, text="3a. 🪙 Cheapest Wall (Gold)", font=("Segoe UI", 8, "bold"),
            bg="#b08800", fg="#fff", activebackground="#d29922", width=26,
            command=lambda: self._run_async(lambda: self.engine.find_cheapest_wall_gold(select=True))
        )
        b3a.grid(row=1, column=0, padx=4, pady=4)
        self.step_buttons.append(b3a)

        b3b = tk.Button(
            grid, text="3b. 🧪 Cheapest Wall >=400k (Elixir)", font=("Segoe UI", 8, "bold"),
            bg="#8957e5", fg="#fff", activebackground="#a371f7", width=26,
            command=lambda: self._run_async(lambda: self.engine.find_cheapest_wall_elixir(min_cost=400000, select=True))
        )
        b3b.grid(row=1, column=1, padx=4, pady=4)
        self.step_buttons.append(b3b)

        b4 = tk.Button(
            grid, text="4. ➕ Open Batch ('Upgrade More')", font=("Segoe UI", 8, "bold"),
            bg="#1f6feb", fg="#fff", activebackground="#388bfd", width=26,
            command=lambda: self._run_async(self.engine.open_batch_mode)
        )
        b4.grid(row=2, column=0, padx=4, pady=4)
        self.step_buttons.append(b4)

        b5 = tk.Button(
            grid, text="5. ⚖️ Tune [+10] / [-1] Loop", font=("Segoe UI", 8, "bold"),
            bg="#1f6feb", fg="#fff", activebackground="#388bfd", width=26,
            command=lambda: self._run_async(
                lambda: self.engine.tune_batch_amount(
                    res_override="Gold" if self.res_type_var.get() == "Both" else self.res_type_var.get(),
                    dry_run=self.dry_run_var.get()
                )
            )
        )
        b5.grid(row=2, column=1, padx=4, pady=4)
        self.step_buttons.append(b5)

        b5b = tk.Button(
            grid, text="5b. ✅ Click 'Okay' Dialog", font=("Segoe UI", 8, "bold"),
            bg="#238636", fg="#fff", activebackground="#2ea043", width=26,
            command=lambda: self._run_async(lambda: self.engine.confirm_upgrade_dialog(timeout=4.0))
        )
        b5b.grid(row=3, column=0, padx=4, pady=4)
        self.step_buttons.append(b5b)

        b6 = tk.Button(
            grid, text="6. 🔄 Clean Game Restart", font=("Segoe UI", 8, "bold"),
            bg="#d29922", fg="#000", activebackground="#e3b341", width=26,
            command=lambda: self._run_async(self.engine.clean_game_restart)
        )
        b6.grid(row=3, column=1, padx=4, pady=4)
        self.step_buttons.append(b6)

        # End-to-End Action Bar
        action_bar = tk.Frame(main, bg="#14171f")
        action_bar.pack(fill="x", pady=(0, 8))

        self.btn_full_run = tk.Button(
            action_bar, text="🚀 Run Full Wall Dump Routine", font=("Segoe UI", 10, "bold"),
            bg="#238636", fg="#ffffff", activebackground="#2ea043", height=2,
            command=lambda: self._run_async(self._execute_full_run)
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

        self._log("👋 Welcome to the Upgraded Wall Dumper Test Suite!")
        self._log("ℹ️ Ensure BlueStacks is running with Clash of Clans on the Builder Base.")

    def _log(self, msg: str):
        def _append():
            ts = time.strftime("%H:%M:%S")
            self.log_text.insert("end", f"[{ts}] {msg}\n")
            self.log_text.see("end")
        self.root.after(0, _append)
        try:
            print(f"[{time.strftime('%H:%M:%S')}] {msg}")
        except UnicodeEncodeError:
            print(f"[{time.strftime('%H:%M:%S')}] {msg.encode('ascii', 'replace').decode('ascii')}")

    def _run_async(self, target_func):
        if self.is_running:
            return
        self.is_running = True
        self.engine.reset_stop()
        self.btn_full_run.config(state="disabled")
        for b in self.step_buttons:
            b.config(state="disabled")
        self.btn_stop.config(state="normal", text="⏹ Stop")

        def _worker():
            try:
                target_func()
            except Exception as e:
                self._log(f"❌ Error: {e}")
            finally:
                self.is_running = False
                self.root.after(0, self._on_worker_finished)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_worker_finished(self):
        self.btn_full_run.config(state="normal")
        for b in self.step_buttons:
            b.config(state="normal")
        self.btn_stop.config(state="disabled", text="⏹ Stop")

    def _execute_full_run(self):
        mode = self.res_type_var.get()
        dry_run = self.dry_run_var.get()
        max_p = 3 if (self.multi_pass_var.get() and not dry_run) else 1
        self.engine.run_full_wall_dump(mode=mode, dry_run=dry_run, max_passes=max_p)

    def stop_test(self):
        self.engine.request_stop()
        self.btn_stop.config(text="⏹ Stopping...", state="disabled")
        self._log("⏹ Stop requested by user. Halting active test...")


if __name__ == "__main__":
    app_root = tk.Tk()
    tester = WallDumperTester(app_root)
    app_root.mainloop()
