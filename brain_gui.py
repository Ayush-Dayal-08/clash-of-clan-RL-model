"""
brain_gui.py — Dedicated GUI Window for the Autonomous Village Brain
====================================================================
Provides a 24/7 Cognitive Command Center for Clash of Clans automation:
  - Real-time Multi-Account Status Cards (Slots 1-5: TH, Builders, Walls, Potions)
  - Universal Clock & Persistent Timer Dashboard (Live Countdown, Potion Math, Breaks)
  - Active Cognitive Decision & Sandwich Verification Monitor (Pre-RD ➔ Motor ➔ Post-RD)
  - Thread-Safe Start/Pause/Stop Runtime Controls
  - 1-Click Operations: 5-Account Recon Sweep, Manual RD, Telegram Mouth Test
  - Live Rolling Color-Coded Log Console
"""

import os
import sys
import time
import json
import queue
import logging
import threading
from datetime import datetime
from typing import Optional, Dict, Any, List

import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext

from main_brain import (
    VillageBrainOrchestrator,
    ABILITY_READ_RAW_DATA,
    ABILITY_ERROR_RELOAD,
    ABILITY_SWITCH_ACCOUNT
)
from brain.clock import UniversalClock
from brain.priority_manager import PriorityManager
from priority_ui import PriorityManagerUI

# ═══════════════════════════════════════════════════════════════════
#  THREAD-SAFE LOGGING HANDLER FOR TKINTER CONSOLE
# ═══════════════════════════════════════════════════════════════════

class QueueLogHandler(logging.Handler):
    """Receives log records from any thread and places them in a thread-safe Queue."""
    def __init__(self, log_queue: queue.Queue):
        super().__init__()
        self.log_queue = log_queue

    def emit(self, record: logging.LogRecord):
        try:
            msg = self.format(record)
            self.log_queue.put((record.levelno, msg, record.name))
        except Exception:
            self.handleError(record)


# ═══════════════════════════════════════════════════════════════════
#  AUTONOMOUS BRAIN GUI APPLICATION
# ═══════════════════════════════════════════════════════════════════

class AutonomousBrainGUI:
    def __init__(self, master: Optional[tk.Tk] = None, live_mode: bool = True):
        self.live_mode = live_mode
        self.log_queue = queue.Queue()
        self.worker_thread: Optional[threading.Thread] = None

        # Root Window Setup
        if master is None:
            self.root = tk.Tk()
            self.is_toplevel = False
        else:
            self.root = tk.Toplevel(master)
            self.is_toplevel = True

        self.root.title("🧠 Autonomous Village Brain 2.0 — Cognitive Command Center")
        self.root.geometry("1180x880")
        self.root.minsize(1020, 760)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # Brain Orchestrator Setup
        self.orchestrator = VillageBrainOrchestrator(live_mode=self.live_mode)
        self.clock = self.orchestrator.clock
        self.memory = self.orchestrator.memory
        self.priority_mgr = self.orchestrator.priority_mgr

        # Wire Logger to Queue
        self._setup_logging()

        # Styles & Theme Setup
        self._setup_styles()

        # Construct GUI Widgets
        self._build_ui()

        # Start periodic UI refresh ticker (2 Hz)
        self._schedule_tick()

    def _setup_logging(self):
        """Attaches QueueLogHandler to Root and Subsystem Loggers."""
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", datefmt="%H:%M:%S")
        self.queue_handler = QueueLogHandler(self.log_queue)
        self.queue_handler.setFormatter(formatter)

        for log_name in ["MainBrain", "Hand.SequenceRunner", "Hand.VillageExtractor", "Hand.AccountSwitcher", "Brain.UniversalClock", "Brain.PriorityManager"]:
            lg = logging.getLogger(log_name)
            lg.addHandler(self.queue_handler)

    def _setup_styles(self):
        style = ttk.Style(self.root)
        self.bg_root = "#12131a"
        self.bg_panel = "#1a1b26"
        self.bg_card = "#24283b"
        self.bg_card_active = "#2b3352"
        self.fg_main = "#c0caf5"
        self.fg_dim = "#7aa2f7"
        self.accent_blue = "#3d59a1"
        self.accent_cyan = "#7dcfff"
        self.accent_green = "#9ece6a"
        self.accent_orange = "#ff9e64"
        self.accent_red = "#f7768e"

        self.root.configure(bg=self.bg_root)
        style.configure("Brain.Dark.TFrame", background=self.bg_root)
        style.configure("Brain.Panel.TFrame", background=self.bg_panel)
        style.configure("Brain.Card.TFrame", background=self.bg_card, relief="ridge", borderwidth=1)
        style.configure("Brain.CardActive.TFrame", background=self.bg_card_active, relief="solid", borderwidth=2)

        style.configure("Brain.Title.TLabel", background=self.bg_panel, foreground="#ffffff", font=("Segoe UI", 13, "bold"))
        style.configure("Brain.Clock.TLabel", background=self.bg_panel, foreground=self.accent_cyan, font=("Consolas", 10, "bold"))
        style.configure("Brain.Status.TLabel", background=self.bg_panel, foreground=self.accent_green, font=("Segoe UI", 10, "bold"))

        style.configure("Brain.Treeview",
                        background=self.bg_card,
                        foreground=self.fg_main,
                        fieldbackground=self.bg_card,
                        rowheight=24,
                        font=("Segoe UI", 9))
        style.configure("Brain.Treeview.Heading",
                        background=self.bg_panel,
                        foreground="#ffffff",
                        font=("Segoe UI", 9, "bold"))
        style.map("Brain.Treeview",
                  background=[("selected", self.accent_blue)],
                  foreground=[("selected", "#ffffff")])

    def _build_ui(self):
        # Master container
        self.master_frame = ttk.Frame(self.root, style="Brain.Dark.TFrame", padding="8 8 8 8")
        self.master_frame.pack(fill=tk.BOTH, expand=True)

        # 1. Header Toolbar
        self._build_header(self.master_frame)

        # 2. 5-Account Cards Panel
        self._build_account_cards_panel(self.master_frame)

        # 3. Middle Paned Layout: Decision & Verification Monitor + Universal Clock Timers
        middle_paned = tk.PanedWindow(self.master_frame, orient=tk.HORIZONTAL, bg=self.bg_root, sashwidth=4)
        middle_paned.pack(fill=tk.BOTH, expand=False, pady=6)

        # Left: Cognitive State & Sandwich Verification
        dec_frame = ttk.Frame(middle_paned, style="Brain.Panel.TFrame", padding="10 10 10 10")
        self._build_decision_monitor(dec_frame)
        middle_paned.add(dec_frame, width=540)

        # Right: Universal Clock Timers & Potion Controls
        clk_frame = ttk.Frame(middle_paned, style="Brain.Panel.TFrame", padding="10 10 10 10")
        self._build_clock_dashboard(clk_frame)
        middle_paned.add(clk_frame, width=620)

        # 4. Action Controls Toolbar
        self._build_action_toolbar(self.master_frame)

        # 5. Live Console Log Terminal
        self._build_console_terminal(self.master_frame)

    # ── HEADER TOOLBAR ───────────────────────────────────────────────

    def _build_header(self, parent):
        header_frame = ttk.Frame(parent, style="Brain.Panel.TFrame", padding="10 8 10 8")
        header_frame.pack(fill=tk.X, pady=(0, 6))

        # Title & Logo
        title_box = tk.Frame(header_frame, bg=self.bg_panel)
        title_box.pack(side=tk.LEFT, fill=tk.Y)
        lbl_title = ttk.Label(title_box, text="🧠 AUTONOMOUS VILLAGE BRAIN 2.0", style="Brain.Title.TLabel")
        lbl_title.pack(side=tk.TOP, anchor="w")
        self.lbl_subtitle = tk.Label(title_box, text="Universal Clock • Verified Motors • Sandwich Verification",
                                     bg=self.bg_panel, fg="#888899", font=("Segoe UI", 8))
        self.lbl_subtitle.pack(side=tk.TOP, anchor="w")

        # Right Side: Status Badge, Clock & Live Checkbox
        right_box = tk.Frame(header_frame, bg=self.bg_panel)
        right_box.pack(side=tk.RIGHT)

        # Status Badge Pill
        self.lbl_status_pill = tk.Label(right_box, text="⚪ IDLE (STOPPED)", bg="#333344", fg="#ffffff",
                                        font=("Segoe UI", 9, "bold"), padx=10, pady=3, relief="groove")
        self.lbl_status_pill.pack(side=tk.RIGHT, padx=8)

        # Clock Info
        clock_box = tk.Frame(right_box, bg=self.bg_panel)
        clock_box.pack(side=tk.RIGHT, padx=12)
        self.lbl_wall_clock = tk.Label(clock_box, text="📅 2026-11-05 00:00:00", bg=self.bg_panel,
                                       fg=self.accent_cyan, font=("Consolas", 10, "bold"))
        self.lbl_wall_clock.pack(anchor="e")
        self.lbl_uptime = tk.Label(clock_box, text="⏱ Uptime: 00h 00m 00s | 🔄 Cycles: 0",
                                   bg=self.bg_panel, fg="#aaaabb", font=("Consolas", 8))
        self.lbl_uptime.pack(anchor="e")

        # Live Mode Checkbox
        self.live_mode_var = tk.BooleanVar(value=self.live_mode)
        chk_live = tk.Checkbutton(right_box, text="⚡ Live BlueStacks Mode", variable=self.live_mode_var,
                                  command=self._on_toggle_live_mode, bg=self.bg_panel, fg="#ffffff",
                                  selectcolor="#2a2b3d", activebackground=self.bg_panel,
                                  activeforeground="#ffffff", font=("Segoe UI", 9, "bold"))
        chk_live.pack(side=tk.RIGHT, padx=6)

    # ── 5-ACCOUNT CARDS PANEL ────────────────────────────────────────

    def _build_account_cards_panel(self, parent):
        outer = ttk.Frame(parent, style="Brain.Panel.TFrame", padding="8 8 8 8")
        outer.pack(fill=tk.X, pady=(0, 6))

        sec_title = tk.Label(outer, text="🏰 5-ACCOUNT VILLAGE ROSTER & LIVE SINK RADAR",
                             bg=self.bg_panel, fg="#ffffff", font=("Segoe UI", 9, "bold"))
        sec_title.pack(anchor="w", pady=(0, 6))

        cards_box = tk.Frame(outer, bg=self.bg_panel)
        cards_box.pack(fill=tk.X)

        self.account_cards = {}
        for slot in range(1, 6):
            c_frame = tk.Frame(cards_box, bg=self.bg_card, highlightbackground="#3d4461",
                               highlightthickness=1, padx=8, pady=6)
            c_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=4)

            # Slot Header
            slot_title = f"Slot {slot}" + (" (VIP MAIN 👑)" if slot == 1 else "")
            lbl_slot = tk.Label(c_frame, text=slot_title, bg=self.bg_card,
                                fg="#ffd166" if slot == 1 else self.accent_cyan,
                                font=("Segoe UI", 9, "bold"))
            lbl_slot.pack(anchor="w")

            lbl_name = tk.Label(c_frame, text="Loading...", bg=self.bg_card, fg="#ffffff", font=("Segoe UI", 10, "bold"))
            lbl_name.pack(anchor="w")

            lbl_th = tk.Label(c_frame, text="🏰 TH: --", bg=self.bg_card, fg="#a9b1d6", font=("Segoe UI", 8))
            lbl_th.pack(anchor="w")

            lbl_bldr = tk.Label(c_frame, text="🔨 Builders: --/--", bg=self.bg_card, fg="#9ece6a", font=("Segoe UI", 8))
            lbl_bldr.pack(anchor="w")

            lbl_builder_details = tk.Label(c_frame, text="⏳ Builders: Idle", bg=self.bg_card, fg="#a9b1d6", font=("Segoe UI", 7), wraplength=190, justify=tk.LEFT)
            lbl_builder_details.pack(anchor="w")

            lbl_walls = tk.Label(c_frame, text="🧱 Walls: -- unmaxed", bg=self.bg_card, fg="#ff9e64", font=("Segoe UI", 8))
            lbl_walls.pack(anchor="w")

            lbl_boost = tk.Label(c_frame, text="⚡ Speed: 1.0x", bg=self.bg_card, fg="#bb9af7", font=("Segoe UI", 8))
            lbl_boost.pack(anchor="w")

            lbl_priority = tk.Label(c_frame, text="🎯 Target: None", bg=self.bg_card, fg="#7dcfff",
                                    font=("Segoe UI", 8), wraplength=190, justify=tk.LEFT)
            lbl_priority.pack(anchor="w", pady=(2, 0))

            self.account_cards[slot] = {
                "frame": c_frame,
                "lbl_name": lbl_name,
                "lbl_th": lbl_th,
                "lbl_bldr": lbl_bldr,
                "lbl_builder_details": lbl_builder_details,
                "lbl_walls": lbl_walls,
                "lbl_boost": lbl_boost,
                "lbl_priority": lbl_priority
            }

    # ── COGNITIVE DECISION & SANDWICH MONITOR ────────────────────────

    def _build_decision_monitor(self, parent):
        lbl_head = tk.Label(parent, text="🧠 ACTIVE COGNITIVE EVALUATION & SANDWICH RADAR",
                            bg=self.bg_panel, fg="#ffffff", font=("Segoe UI", 10, "bold"))
        lbl_head.pack(anchor="w", pady=(0, 6))

        content = tk.Frame(parent, bg=self.bg_card, padx=10, pady=8)
        content.pack(fill=tk.BOTH, expand=True)

        self.lbl_eval_cycle = tk.Label(content, text="Cycle: #0 (Waiting for Brain Start)", bg=self.bg_card,
                                       fg=self.accent_cyan, font=("Segoe UI", 9, "bold"))
        self.lbl_eval_cycle.pack(anchor="w", pady=2)

        self.lbl_eval_target = tk.Label(content, text="Active Target: None", bg=self.bg_card,
                                        fg="#ffffff", font=("Segoe UI", 9))
        self.lbl_eval_target.pack(anchor="w", pady=2)

        self.lbl_eval_action = tk.Label(content, text="Decision: Standby", bg=self.bg_card,
                                        fg="#9ece6a", font=("Segoe UI", 9, "bold"))
        self.lbl_eval_action.pack(anchor="w", pady=2)

        self.lbl_eval_ability = tk.Label(content, text="Dispatched Ability: None", bg=self.bg_card,
                                         fg="#e0af68", font=("Consolas", 8), wraplength=500, justify=tk.LEFT)
        self.lbl_eval_ability.pack(anchor="w", pady=2)

        # Sandwich Steps Box
        sand_box = tk.LabelFrame(content, text=" Sandwich Verification Progress ", bg=self.bg_card,
                                 fg=self.accent_cyan, font=("Segoe UI", 8, "bold"), padx=6, pady=6)
        sand_box.pack(fill=tk.X, pady=(6, 0))

        self.lbl_sand_pre = tk.Label(sand_box, text="👁️ [Pre-Action RD] Ground Truth Verification: IDLE",
                                     bg=self.bg_card, fg="#888899", font=("Segoe UI", 8))
        self.lbl_sand_pre.pack(anchor="w")

        self.lbl_sand_exec = tk.Label(sand_box, text="▶️ [Motor Ability] Execution: IDLE",
                                      bg=self.bg_card, fg="#888899", font=("Segoe UI", 8))
        self.lbl_sand_exec.pack(anchor="w")

        self.lbl_sand_post = tk.Label(sand_box, text="👁️ [Post-Action RD] Completion Verification & Timer: IDLE",
                                      bg=self.bg_card, fg="#888899", font=("Segoe UI", 8))
        self.lbl_sand_post.pack(anchor="w")

    # ── UNIVERSAL CLOCK TIMERS & REMINDERS DASHBOARD ─────────────────

    def _build_clock_dashboard(self, parent):
        top_bar = tk.Frame(parent, bg=self.bg_panel)
        top_bar.pack(fill=tk.X, pady=(0, 4))

        lbl_head = tk.Label(top_bar, text="⏰ UNIVERSAL CLOCK TIMERS & REMINDERS",
                            bg=self.bg_panel, fg="#ffffff", font=("Segoe UI", 10, "bold"))
        lbl_head.pack(side=tk.LEFT)

        btn_potion = tk.Button(top_bar, text="⚡ Apply 10x Potion", bg="#8a3ffc", fg="#ffffff",
                               font=("Segoe UI", 8, "bold"), relief="flat", padx=6, pady=2,
                               command=self._dialog_apply_potion)
        btn_potion.pack(side=tk.RIGHT, padx=4)

        btn_break = tk.Button(top_bar, text="⏳ Schedule Break", bg="#3d59a1", fg="#ffffff",
                              font=("Segoe UI", 8, "bold"), relief="flat", padx=6, pady=2,
                              command=self._dialog_schedule_break)
        btn_break.pack(side=tk.RIGHT, padx=4)

        # Timers Table
        cols = ("Label", "Category", "Completion (Real ISO)", "Remaining", "Status")
        self.tree_timers = ttk.Treeview(parent, columns=cols, show="headings",
                                        style="Brain.Treeview", height=6)
        self.tree_timers.heading("Label", text="Timer / Unit")
        self.tree_timers.heading("Category", text="Type")
        self.tree_timers.heading("Completion (Real ISO)", text="Completion ISO")
        self.tree_timers.heading("Remaining", text="Remaining")
        self.tree_timers.heading("Status", text="Status")

        self.tree_timers.column("Label", width=190, anchor="w")
        self.tree_timers.column("Category", width=80, anchor="center")
        self.tree_timers.column("Completion (Real ISO)", width=150, anchor="center")
        self.tree_timers.column("Remaining", width=95, anchor="center")
        self.tree_timers.column("Status", width=70, anchor="center")

        tree_scroll = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=self.tree_timers.yview)
        self.tree_timers.configure(yscrollcommand=tree_scroll.set)

        self.tree_timers.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)

    # ── ACTION CONTROLS TOOLBAR ──────────────────────────────────────

    def _build_action_toolbar(self, parent):
        bar = ttk.Frame(parent, style="Brain.Panel.TFrame", padding="8 6 8 6")
        bar.pack(fill=tk.X, pady=(0, 6))

        # Runtime Controls
        self.btn_start = tk.Button(bar, text="▶ START BRAIN", bg="#2e7d32", fg="#ffffff",
                                   font=("Segoe UI", 10, "bold"), relief="flat", padx=12, pady=5,
                                   command=self._start_brain)
        self.btn_start.pack(side=tk.LEFT, padx=4)

        self.btn_pause = tk.Button(bar, text="❚❚ PAUSE", bg="#f57f17", fg="#ffffff",
                                   font=("Segoe UI", 10, "bold"), relief="flat", padx=12, pady=5,
                                   state=tk.DISABLED, command=self._toggle_pause_brain)
        self.btn_pause.pack(side=tk.LEFT, padx=4)

        self.btn_stop = tk.Button(bar, text="⏹ STOP", bg="#c62828", fg="#ffffff",
                                  font=("Segoe UI", 10, "bold"), relief="flat", padx=12, pady=5,
                                  state=tk.DISABLED, command=self._stop_brain)
        self.btn_stop.pack(side=tk.LEFT, padx=4)

        # Separator
        sep = tk.Frame(bar, width=2, bg="#333344", height=28)
        sep.pack(side=tk.LEFT, padx=8)

        # 1-Click Operations
        btn_recon = tk.Button(bar, text="🔄 5-Account Recon", bg="#1565c0", fg="#ffffff",
                              font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=5,
                              command=self._run_recon_sweep_async)
        btn_recon.pack(side=tk.LEFT, padx=4)

        btn_rd = tk.Button(bar, text="👁 Read Raw Data (RD)", bg="#00838f", fg="#ffffff",
                           font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=5,
                           command=self._read_raw_data_async)
        btn_rd.pack(side=tk.LEFT, padx=4)

        btn_priority = tk.Button(bar, text="🎯 Priority Manager", bg="#6a1b9a", fg="#ffffff",
                                 font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=5,
                                 command=self._open_priority_manager)
        btn_priority.pack(side=tk.LEFT, padx=4)

        btn_telegram = tk.Button(bar, text="📱 Test Telegram", bg="#0277bd", fg="#ffffff",
                                 font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=5,
                                 command=self._test_telegram_ping)
        btn_telegram.pack(side=tk.RIGHT, padx=4)

    # ── LIVE CONSOLE LOG TERMINAL ────────────────────────────────────

    def _build_console_terminal(self, parent):
        outer = ttk.Frame(parent, style="Brain.Panel.TFrame", padding="8 6 8 6")
        outer.pack(fill=tk.BOTH, expand=True)

        top_line = tk.Frame(outer, bg=self.bg_panel)
        top_line.pack(fill=tk.X, pady=(0, 4))

        lbl_head = tk.Label(top_line, text="📜 LIVE COGNITIVE ACTIVITY & SUBSYSTEM LOGS",
                            bg=self.bg_panel, fg="#ffffff", font=("Segoe UI", 9, "bold"))
        lbl_head.pack(side=tk.LEFT)

        self.auto_scroll_var = tk.BooleanVar(value=True)
        chk_scroll = tk.Checkbutton(top_line, text="Auto-Scroll", variable=self.auto_scroll_var,
                                    bg=self.bg_panel, fg="#aaaabb", selectcolor="#2a2b3d",
                                    activebackground=self.bg_panel, activeforeground="#ffffff",
                                    font=("Segoe UI", 8))
        chk_scroll.pack(side=tk.RIGHT, padx=4)

        btn_clear = tk.Button(top_line, text="Clear Logs", bg="#333344", fg="#ffffff",
                              font=("Segoe UI", 8), relief="flat", padx=6, pady=1,
                              command=self._clear_logs)
        btn_clear.pack(side=tk.RIGHT, padx=4)

        self.txt_console = scrolledtext.ScrolledText(outer, bg="#0d0e15", fg="#c0caf5",
                                                     insertbackground="#ffffff",
                                                     font=("Consolas", 9), relief="flat", height=9)
        self.txt_console.pack(fill=tk.BOTH, expand=True)

        # Configure color tags
        self.txt_console.tag_config("INFO", foreground="#c0caf5")
        self.txt_console.tag_config("WARNING", foreground="#e0af68")
        self.txt_console.tag_config("ERROR", foreground="#f7768e")
        self.txt_console.tag_config("EYES", foreground="#7dcfff")
        self.txt_console.tag_config("CLOCK", foreground="#bb9af7")
        self.txt_console.tag_config("SUCCESS", foreground="#9ece6a")

    # ═══════════════════════════════════════════════════════════════════
    #  PERIODIC UI REFRESH TICKER (Runs on Tkinter Thread every 500ms)
    # ═══════════════════════════════════════════════════════════════════

    def _schedule_tick(self):
        self._tick_ui()
        self.root.after(500, self._schedule_tick)

    def _tick_ui(self):
        """Refreshes wall clock, timers, account cards, and flushes log queue."""
        # 1. Update Real Wall Clock & Session Uptime
        now_iso = self.clock.get_real_time_iso()
        uptime_str = self.clock._format_duration(self.clock.get_uptime_sec())
        cycles = getattr(self.orchestrator, "_cycle_counter", 0)

        self.lbl_wall_clock.config(text=f"📅 {now_iso}")
        self.lbl_uptime.config(text=f"⏱ Uptime: {uptime_str} | 🔄 Cycles: {cycles}")

        # 2. Update Status Pill
        if self.orchestrator.is_running():
            if self.orchestrator.is_paused():
                self.lbl_status_pill.config(text="🟡 PAUSED", bg="#b26a00")
            else:
                self.lbl_status_pill.config(text="🟢 ACTIVE (RUNNING)", bg="#1b5e20")
        else:
            self.lbl_status_pill.config(text="⚪ IDLE (STOPPED)", bg="#333344")

        # 3. Update 5-Account Cards
        active_acc = self.orchestrator.current_account
        active_slot = active_acc.slot_index if active_acc else 1

        for slot in range(1, 6):
            acc = self.memory.get_account_by_slot(slot)
            card = self.account_cards.get(slot)
            if not card or not acc:
                continue

            card["lbl_name"].config(text=acc.name)
            card["lbl_th"].config(text=f"🏰 TH: Level {acc.th_level}")
            b_color = "#9ece6a" if acc.free_builders > 0 else "#f7768e"
            card["lbl_bldr"].config(text=f"🔨 Builders: {acc.free_builders}/{acc.builder_count} Free", fg=b_color)

            # Live Builder Status Details
            busy_items = []
            for u in acc.busy_upgrades[:2]:
                u_name = u.get("name", "Upgrade")
                r_sec = float(u.get("remaining_sec", 0.0) or 0.0)
                if r_sec > 0:
                    hrs = int(r_sec // 3600)
                    mins = int((r_sec % 3600) // 60)
                    time_str = f"{hrs}h" if hrs >= 24 else (f"{hrs}h {mins}m" if hrs > 0 else f"{mins}m")
                    busy_items.append(f"{u_name} ({time_str})")
                else:
                    busy_items.append(f"{u_name}")

            if busy_items:
                details_str = "⏳ " + ", ".join(busy_items)
            elif acc.free_builders == acc.builder_count:
                details_str = "⏳ All Builders Idle"
            elif slot == 1 and acc.free_builders > 0 and acc.unmaxed_walls_count > 0:
                details_str = "🔨 Wall Preserved (Free)"
            else:
                details_str = f"⏳ {acc.free_builders} Builders Idle"

            if acc.earliest_free_sec > 0 and busy_items:
                e_hrs = int(acc.earliest_free_sec // 3600)
                e_mins = int((acc.earliest_free_sec % 3600) // 60)
                e_str = f"{e_hrs}h" if e_hrs >= 24 else (f"{e_hrs}h {e_mins}m" if e_hrs > 0 else f"{e_mins}m")
                details_str += f" | Free in: {e_str}"

            if "lbl_builder_details" in card:
                card["lbl_builder_details"].config(text=details_str)

            card["lbl_walls"].config(text=f"🧱 Walls: {acc.unmaxed_walls_count} unmaxed")
            boost_txt = f"⚡ Speed: {getattr(acc, 'potion_speed', 1.0):.1f}x"
            if getattr(acc, 'potion_speed', 1.0) > 1.0:
                boost_txt += " (BOOST ACTIVE)"
            card["lbl_boost"].config(text=boost_txt, fg="#ffd166" if getattr(acc, 'potion_speed', 1.0) > 1.0 else "#bb9af7")

            # Active priority (skip completed items)
            q = [
                item for item in self.priority_mgr.get_account_queue(str(slot), "buildings")
                if not item.get("completed") and item.get("status") != "completed"
            ]
            top_p = q[0] if q else None
            card["lbl_priority"].config(text=f"🎯 Target: {top_p['name']} ➔ Lvl {top_p['target_level']}" if top_p else "🎯 Target: None")

            # Active account highlight
            if acc.slot_index == active_slot and self.orchestrator.is_running():
                card["frame"].config(bg=self.bg_card_active, highlightbackground=self.accent_cyan, highlightthickness=2)
            else:
                card["frame"].config(bg=self.bg_card, highlightbackground="#3d4461", highlightthickness=1)

        # 4. Update Timers Table
        self._refresh_timers_table()

        # 5. Flush Queued Log Records into Console
        self._flush_logs()

    def _refresh_timers_table(self):
        """Refreshes the Treeview showing all active and recent Universal Clock timers."""
        selected_iid = self.tree_timers.selection()
        now = time.time()

        # Clear existing rows
        for item in self.tree_timers.get_children():
            self.tree_timers.delete(item)

        timers = self.clock.get_active_timers()
        for t in timers:
            tid = t.get("id", "")
            lbl = t.get("label", "Timer")
            cat = t.get("category", t.get("type", "timer")).title()
            target_iso = t.get("target_iso", "")
            rem_sec = max(0.0, t.get("target_epoch", 0.0) - now)
            rem_str = self.clock._format_duration(rem_sec)
            status = t.get("status", "active").upper()

            self.tree_timers.insert("", tk.END, iid=tid, values=(lbl, cat, target_iso, rem_str, status))

        if selected_iid and self.tree_timers.exists(selected_iid[0]):
            self.tree_timers.selection_set(selected_iid[0])

    def _flush_logs(self):
        """Pulls all pending log records from the queue and renders in console."""
        appended = False
        while not self.log_queue.empty():
            try:
                levelno, msg, logger_name = self.log_queue.get_nowait()
                tag = "INFO"
                if levelno >= logging.ERROR:
                    tag = "ERROR"
                elif levelno >= logging.WARNING:
                    tag = "WARNING"
                elif "Eyes" in msg or "Ground truth" in msg:
                    tag = "EYES"
                elif "UniversalClock" in msg:
                    tag = "CLOCK"
                elif "successfully" in msg or "Complete" in msg:
                    tag = "SUCCESS"

                self.txt_console.insert(tk.END, msg + "\n", tag)
                appended = True
            except queue.Empty:
                break

        if appended and self.auto_scroll_var.get():
            self.txt_console.see(tk.END)

    def _clear_logs(self):
        self.txt_console.delete("1.0", tk.END)

    # ═══════════════════════════════════════════════════════════════════
    #  INTERACTIVE DIALOGS (10x Potion, Breaks, Priorities)
    # ═══════════════════════════════════════════════════════════════════

    def _dialog_apply_potion(self):
        """Displays dialog to apply 10x Builder Potion math to active timers."""
        dlg = tk.Toplevel(self.root)
        dlg.title("⚡ Apply 10x Builder Potion")
        dlg.geometry("380x240")
        dlg.resizable(False, False)
        dlg.configure(bg=self.bg_panel)
        dlg.transient(self.root)

        tk.Label(dlg, text="⚡ APPLY BUILDER POTION (10x SPEED)", bg=self.bg_panel,
                 fg="#ffffff", font=("Segoe UI", 10, "bold")).pack(pady=10)

        tk.Label(dlg, text="Each Builder Potion accelerates building upgrades by 10x\nfor 1 hour (shaving exactly 9 hours off timers).",
                 bg=self.bg_panel, fg="#a9b1d6", font=("Segoe UI", 8), justify=tk.CENTER).pack(pady=4)

        f_inputs = tk.Frame(dlg, bg=self.bg_panel)
        f_inputs.pack(pady=10)

        tk.Label(f_inputs, text="Target Account:", bg=self.bg_panel, fg="#ffffff").grid(row=0, column=0, sticky="w", padx=6, pady=4)
        slot_var = tk.StringVar(value="All Slots (Global)")
        slot_cb = ttk.Combobox(f_inputs, textvariable=slot_var, values=["All Slots (Global)", "Slot 1 (Main)", "Slot 2", "Slot 3", "Slot 4", "Slot 5"], state="readonly", width=18)
        slot_cb.grid(row=0, column=1, padx=6, pady=4)

        def on_confirm():
            chosen = slot_var.get()
            target_slot = None
            if "Slot 1" in chosen: target_slot = 1
            elif "Slot 2" in chosen: target_slot = 2
            elif "Slot 3" in chosen: target_slot = 3
            elif "Slot 4" in chosen: target_slot = 4
            elif "Slot 5" in chosen: target_slot = 5

            boosted = self.clock.apply_potion_boost("builder", multiplier=10.0, slot=target_slot)
            msg = f"Applied 10x Builder Potion to {len(boosted)} active upgrade timer(s)!"
            messagebox.showinfo("Potion Applied", msg, parent=dlg)
            self.orchestrator.mouth_ping(f"⚡ <b>[Potion Boost]</b> {msg}")
            dlg.destroy()

        btn_apply = tk.Button(dlg, text="Apply Potion Now", bg="#8a3ffc", fg="#ffffff",
                              font=("Segoe UI", 9, "bold"), relief="flat", padx=12, pady=4,
                              command=on_confirm)
        btn_apply.pack(pady=8)

    def _dialog_schedule_break(self):
        """Displays dialog to schedule a break for X hours."""
        dlg = tk.Toplevel(self.root)
        dlg.title("⏳ Schedule Brain Break")
        dlg.geometry("360x220")
        dlg.resizable(False, False)
        dlg.configure(bg=self.bg_panel)
        dlg.transient(self.root)

        tk.Label(dlg, text="⏳ SCHEDULE PERSONAL / SLEEP BREAK", bg=self.bg_panel,
                 fg="#ffffff", font=("Segoe UI", 10, "bold")).pack(pady=10)

        f_inputs = tk.Frame(dlg, bg=self.bg_panel)
        f_inputs.pack(pady=6)

        tk.Label(f_inputs, text="Duration (Hours):", bg=self.bg_panel, fg="#ffffff").grid(row=0, column=0, sticky="w", padx=6, pady=4)
        hr_entry = ttk.Entry(f_inputs, width=12)
        hr_entry.insert(0, "6.0")
        hr_entry.grid(row=0, column=1, padx=6, pady=4)

        tk.Label(f_inputs, text="Reason:", bg=self.bg_panel, fg="#ffffff").grid(row=1, column=0, sticky="w", padx=6, pady=4)
        reason_entry = ttk.Entry(f_inputs, width=18)
        reason_entry.insert(0, "Personal Sleep")
        reason_entry.grid(row=1, column=1, padx=6, pady=4)

        def on_confirm():
            try:
                hrs = float(hr_entry.get().strip())
                reason = reason_entry.get().strip() or "Break"
                timer_obj = self.clock.schedule_break(hours=hrs, reason=reason)
                msg = f"Break scheduled until {timer_obj['target_iso']} ({hrs:.1f}h)!"
                messagebox.showinfo("Break Scheduled", msg, parent=dlg)
                self.orchestrator.mouth_ping(f"⏳ <b>[Break Scheduled]</b> {msg}")
                dlg.destroy()
            except ValueError:
                messagebox.showerror("Error", "Please enter a valid numeric duration.", parent=dlg)

        btn_save = tk.Button(dlg, text="Schedule Break", bg="#3d59a1", fg="#ffffff",
                             font=("Segoe UI", 9, "bold"), relief="flat", padx=12, pady=4,
                             command=on_confirm)
        btn_save.pack(pady=10)

    def _open_priority_manager(self):
        """Opens dedicated Upgrade Priority Manager UI."""
        PriorityManagerUI(master=self.root, priority_manager=self.priority_mgr)

    def _test_telegram_ping(self):
        """Sends an instant test ping via Telegram Mouth."""
        now_str = self.clock.get_real_time_iso()
        success = self.orchestrator.mouth_ping(f"📱 <b>[Brain Test Ping]</b> Telegram Mouth is online and responding at {now_str}!")
        if success:
            messagebox.showinfo("Telegram Mouth", "Telegram alert delivered successfully!", parent=self.root)
        else:
            messagebox.showwarning("Telegram Mouth", "Could not send Telegram alert. Check bot token in config.", parent=self.root)

    def _on_toggle_live_mode(self):
        self.live_mode = self.live_mode_var.get()
        self.orchestrator.live_mode = self.live_mode
        self.orchestrator.seq_runner.live_mode = self.live_mode
        self.orchestrator.switcher.live_mode = self.live_mode
        self.orchestrator.extractor.live_mode = self.live_mode
        mode_str = "LIVE BLUESTACKS EXECUTION" if self.live_mode else "DRY-RUN SIMULATION"
        logging.getLogger("MainBrain").info(f"Switched Brain Execution Mode to: {mode_str}")

    # ═══════════════════════════════════════════════════════════════════
    #  RUNTIME EXECUTION THREAD (Start / Pause / Stop)
    # ═══════════════════════════════════════════════════════════════════

    def _start_brain(self):
        """Starts the autonomous brain loop on a background thread."""
        if self.orchestrator.is_running():
            return

        self.btn_start.config(state=tk.DISABLED)
        self.btn_pause.config(state=tk.NORMAL, text="❚❚ PAUSE")
        self.btn_stop.config(state=tk.NORMAL)

        def worker():
            logging.getLogger("MainBrain").info("Starting Brain Background Runtime Loop...")
            try:
                self.orchestrator.run_loop(interval_sec=60.0, skip_recon=True)
            except Exception as e:
                logging.getLogger("MainBrain").error(f"Brain runtime encountered unexpected error: {e}", exc_info=True)
            finally:
                self.root.after(0, self._on_brain_stopped)

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()

    def _toggle_pause_brain(self):
        if not self.orchestrator.is_running():
            return

        if self.orchestrator.is_paused():
            self.orchestrator.resume()
            self.btn_pause.config(text="❚❚ PAUSE", bg="#f57f17")
        else:
            self.orchestrator.pause()
            self.btn_pause.config(text="▶ RESUME", bg="#2e7d32")

    def _stop_brain(self):
        if not self.orchestrator.is_running():
            return
        logging.getLogger("MainBrain").info("Stop requested by user via GUI...")
        self.orchestrator.stop()
        self.btn_stop.config(state=tk.DISABLED)

    def _on_brain_stopped(self):
        self.btn_start.config(state=tk.NORMAL)
        self.btn_pause.config(state=tk.DISABLED, text="❚❚ PAUSE", bg="#f57f17")
        self.btn_stop.config(state=tk.DISABLED)
        logging.getLogger("MainBrain").info("Brain Runtime Loop stopped cleanly.")

    def _run_recon_sweep_async(self):
        """Runs the 5-account ground truth recon sweep in a background thread."""
        def recon_worker():
            logging.getLogger("MainBrain").info("Initiating 5-Account Ground Truth Recon Sweep...")
            try:
                self.orchestrator.run_initial_recon_sweep()
            except Exception as e:
                logging.getLogger("MainBrain").error(f"Recon sweep error: {e}")

        t = threading.Thread(target=recon_worker, daemon=True)
        t.start()

    def _read_raw_data_async(self):
        """Runs single-account Raw Data extraction (The Eyes) in background."""
        def rd_worker():
            logging.getLogger("MainBrain").info("👁️ [The Eyes] Triggering manual village raw data extraction...")
            try:
                raw_data = self.orchestrator.see_village_rd()
                if raw_data:
                    logging.getLogger("MainBrain").info(f"✅ Manual RD success: {raw_data.get('name')} (TH{raw_data.get('th_level')})")
            except Exception as e:
                logging.getLogger("MainBrain").error(f"Manual RD error: {e}")

        t = threading.Thread(target=rd_worker, daemon=True)
        t.start()

    def _on_close(self):
        if self.orchestrator.is_running():
            if messagebox.askyesno("Exit Confirmation", "Brain is actively running. Stop and exit?", parent=self.root):
                self.orchestrator.stop()
                self.root.destroy()
        else:
            self.root.destroy()


# ═══════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ═══════════════════════════════════════════════════════════════════

def main():
    live = "--dry-run" not in sys.argv
    app = AutonomousBrainGUI(live_mode=live)
    app.root.mainloop()

if __name__ == "__main__":
    main()
