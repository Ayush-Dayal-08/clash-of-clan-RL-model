"""
dashboard.py — Clash of Clans Live Farm Analytics & Multi-Day Dashboard
=======================================================================
A standalone, professional analytics dashboard application for Clash of Clans bot farming:
- Live Real-Time Graphs: Loot vs Time, Loot vs Attacks, Hourly Speed vs Time
- Multi-Day Historical Comparison: Compares Run 1 (Today) vs Run 2 (Day after tomorrow) vs Run 3
- Loop vs Attack Cycle Efficiency Analysis
- Target Milestone & Storage Capacity ETA Calculator
- Builder Base Wall Upgrade Equivalents Counter
- Native Desktop GUI (Tkinter + Matplotlib) + Embedded Local Web Dashboard (Flask + Chart.js)
"""

import os
import sys
import time
import json
import threading
import webbrowser
from datetime import datetime
from typing import Dict, Any, List, Optional

import tkinter as tk
from tkinter import ttk, messagebox

# Matplotlib embedded canvas
import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker

# Local telemetry engine
from analytics_manager import AnalyticsManager

# Flask for local web dashboard
try:
    from flask import Flask, jsonify, render_template_string
    FLASK_AVAILABLE = True
except ImportError:
    FLASK_AVAILABLE = False


# ─────────────────────────────────────────────────────────────────────────────
#  THEME & COLOR PALETTE (Modern Deep Slate Gaming UI)
# ─────────────────────────────────────────────────────────────────────────────
THEME = {
    "bg_main": "#0d1117",        # Dark obsidian background
    "bg_card": "#161b22",        # Card panel surface
    "bg_card_hover": "#21262d",  # Card hover / active
    "bg_header": "#090d13",      # Header bar
    "fg_title": "#f0f6fc",       # Bright crisp white text
    "fg_text": "#c9d1d9",        # Light gray text
    "fg_muted": "#8b949e",       # Dim gray muted label
    "gold": "#ffc107",           # Radiant Gold accent
    "gold_glow": "#ffe082",
    "elixir": "#e040fb",         # Vibrant Elixir magenta
    "elixir_glow": "#f48fb1",
    "total": "#00e5ff",          # Cyan combined total
    "speed": "#00e676",          # Bright green speed
    "orange": "#ff9100",         # Warning / Loop accent
    "border": "#30363d",         # Subtle card border
}


def format_num_compact(num: Optional[float]) -> str:
    """Format large numbers cleanly: 1250000 -> 1.25M, 45000 -> 45.0k"""
    if num is None:
        return "0"
    abs_num = abs(num)
    sign = "-" if num < 0 else ""
    if abs_num >= 1_000_000:
        return f"{sign}{abs_num / 1_000_000:.2f}M"
    elif abs_num >= 1_000:
        return f"{sign}{abs_num / 1_000:.1f}k"
    return f"{sign}{int(abs_num)}"


def format_duration_sec(duration_sec: float) -> str:
    """Format seconds into HH:MM:SS"""
    hours = int(duration_sec // 3600)
    minutes = int((duration_sec % 3600) // 60)
    seconds = int(duration_sec % 60)
    if hours > 0:
        return f"{hours:02d}h {minutes:02d}m {seconds:02d}s"
    return f"{minutes:02d}m {seconds:02d}s"


# ─────────────────────────────────────────────────────────────────────────────
#  DESKTOP ANALYTICS DASHBOARD (Tkinter + Matplotlib)
# ─────────────────────────────────────────────────────────────────────────────

class AnalyticsDashboardApp:
    """Primary Desktop Analytics Dashboard application with real-time live graphs."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("📊 Clash of Clans Farm Analytics & Multi-Day Dashboard")
        self.root.geometry("1120x780")
        self.root.minsize(920, 640)
        self.root.configure(bg=THEME["bg_main"])

        self.manager = AnalyticsManager()
        self.selected_session_id: Optional[str] = None
        self.auto_refresh_enabled = tk.BooleanVar(value=True)
        self.show_ist_time = tk.BooleanVar(value=True)
        self.refresh_interval_ms = 1500  # 1.5 second live refresh
        self.web_server_thread: Optional[threading.Thread] = None
        self.web_port = 5050

        # Apply dark ttk styling
        self._setup_styles()

        # Build UI layout
        self._build_header()
        self._build_stat_cards()
        self._build_tabs()

        # Initial data load
        self.refresh_data(initial=True)

        # Start live poll loop
        self.root.after(self.refresh_interval_ms, self._live_poll_tick)

    def _setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")

        style.configure(
            "Dark.TNotebook",
            background=THEME["bg_main"],
            borderwidth=0,
            tabmargins=[2, 5, 2, 0],
        )
        style.configure(
            "Dark.TNotebook.Tab",
            background=THEME["bg_card"],
            foreground=THEME["fg_text"],
            font=("Segoe UI", 10, "bold"),
            padding=[16, 8],
            borderwidth=0,
        )
        style.map(
            "Dark.TNotebook.Tab",
            background=[("selected", THEME["bg_card_hover"]), ("active", THEME["bg_card_hover"])],
            foreground=[("selected", THEME["gold"]), ("active", THEME["fg_title"])],
        )

        style.configure(
            "TCombobox",
            fieldbackground=THEME["bg_card"],
            background=THEME["bg_card_hover"],
            foreground=THEME["fg_title"],
            arrowcolor=THEME["gold"],
            font=("Segoe UI", 9),
            borderwidth=1,
        )

    # ─────────────────────────────────────────────────────────────────────────
    #  UI BUILDERS
    # ─────────────────────────────────────────────────────────────────────────

    def _build_header(self):
        header_frame = tk.Frame(self.root, bg=THEME["bg_header"], height=60, padx=16, pady=10)
        header_frame.pack(fill="x", side="top")

        # Title & Icon
        title_box = tk.Frame(header_frame, bg=THEME["bg_header"])
        title_box.pack(side="left")

        title_lbl = tk.Label(
            title_box,
            text="⚡ COC FARM TELEMETRY DASHBOARD",
            font=("Segoe UI", 13, "bold"),
            fg=THEME["fg_title"],
            bg=THEME["bg_header"],
        )
        title_lbl.pack(side="top", anchor="w")

        sub_lbl = tk.Label(
            title_box,
            text="Real-Time Attack Analytics & Multi-Day Comparative Progress",
            font=("Segoe UI", 8),
            fg=THEME["fg_muted"],
            bg=THEME["bg_header"],
        )
        sub_lbl.pack(side="top", anchor="w")

        # Controls on right
        ctrl_box = tk.Frame(header_frame, bg=THEME["bg_header"])
        ctrl_box.pack(side="right")

        # Live status pill
        self.status_pill = tk.Label(
            ctrl_box,
            text="⚪ BOT IDLE",
            font=("Segoe UI", 9, "bold"),
            fg="#888888",
            bg="#20252e",
            padx=10,
            pady=4,
            relief="flat",
        )
        self.status_pill.pack(side="left", padx=8)

        # Session selector combobox
        session_lbl = tk.Label(
            ctrl_box,
            text="Session:",
            font=("Segoe UI", 9),
            fg=THEME["fg_muted"],
            bg=THEME["bg_header"],
        )
        session_lbl.pack(side="left", padx=(6, 4))

        self.session_combo = ttk.Combobox(ctrl_box, width=32, state="readonly", style="TCombobox")
        self.session_combo.pack(side="left", padx=4)
        self.session_combo.bind("<<ComboboxSelected>>", self._on_session_selected)

        # Auto-refresh check
        chk = tk.Checkbutton(
            ctrl_box,
            text="Auto-Live (1.5s)",
            variable=self.auto_refresh_enabled,
            font=("Segoe UI", 8),
            fg=THEME["fg_text"],
            bg=THEME["bg_header"],
            selectcolor=THEME["bg_card"],
            activebackground=THEME["bg_header"],
            activeforeground=THEME["fg_title"],
        )
        chk.pack(side="left", padx=4)

        # IST Time Toggle check
        chk_ist = tk.Checkbutton(
            ctrl_box,
            text="⏰ IST Time",
            variable=self.show_ist_time,
            command=self.refresh_data,
            font=("Segoe UI", 8),
            fg=THEME["fg_text"],
            bg=THEME["bg_header"],
            selectcolor=THEME["bg_card"],
            activebackground=THEME["bg_header"],
            activeforeground=THEME["fg_title"],
        )
        chk_ist.pack(side="left", padx=4)

        # Manual refresh button
        ref_btn = tk.Button(
            ctrl_box,
            text="🔄 Refresh",
            font=("Segoe UI", 8, "bold"),
            bg="#238636",
            fg="white",
            activebackground="#2ea043",
            activeforeground="white",
            relief="flat",
            padx=8,
            pady=2,
            cursor="hand2",
            command=self.refresh_data,
        )
        ref_btn.pack(side="left", padx=4)

        # Web Dashboard Button
        web_btn = tk.Button(
            ctrl_box,
            text="🌐 Web View",
            font=("Segoe UI", 8, "bold"),
            bg="#1f6feb",
            fg="white",
            activebackground="#388bfd",
            activeforeground="white",
            relief="flat",
            padx=8,
            pady=2,
            cursor="hand2",
            command=self.open_web_dashboard,
        )
        web_btn.pack(side="left", padx=4)

    def _build_stat_cards(self):
        cards_frame = tk.Frame(self.root, bg=THEME["bg_main"], padx=14, pady=8)
        cards_frame.pack(fill="x", side="top")

        # 6 Stat Cards: Gold, Elixir, Total Speed, Session Duration, Attacks/Runs, Walls Funded
        self.cards = {}
        card_configs = [
            ("gold", "🪙 GOLD FARMED", "+0", "+0/hr", THEME["gold"]),
            ("elixir", "🧪 ELIXIR FARMED", "+0", "+0/hr", THEME["elixir"]),
            ("speed", "⚡ CURRENT SPEED", "0 / hr", "Peak: 0/hr", THEME["speed"]),
            ("time", "⏱️ RUN DURATION", "00m 00s", "Session Active", THEME["total"]),
            ("runs", "⚔️ ATTACKS COMPLETED", "0 Runs", "Avg: 0 / run", THEME["orange"]),
            ("walls", "🧱 WALLS FUNDED", "0 Walls", "Level 7/8 Base", "#a371f7"),
        ]

        for idx, (cid, title, val, sub, accent) in enumerate(card_configs):
            card = tk.Frame(
                cards_frame,
                bg=THEME["bg_card"],
                highlightbackground=THEME["border"],
                highlightthickness=1,
                padx=10,
                pady=6,
            )
            card.pack(side="left", fill="both", expand=True, padx=4)

            # Left accent bar
            bar = tk.Frame(card, bg=accent, width=4)
            bar.pack(side="left", fill="y", padx=(0, 8))

            content = tk.Frame(card, bg=THEME["bg_card"])
            content.pack(side="left", fill="both", expand=True)

            t_lbl = tk.Label(content, text=title, font=("Segoe UI", 8, "bold"), fg=THEME["fg_muted"], bg=THEME["bg_card"], anchor="w")
            t_lbl.pack(fill="x")

            v_lbl = tk.Label(content, text=val, font=("Segoe UI", 13, "bold"), fg=accent, bg=THEME["bg_card"], anchor="w")
            v_lbl.pack(fill="x")

            s_lbl = tk.Label(content, text=sub, font=("Segoe UI", 8), fg=THEME["fg_muted"], bg=THEME["bg_card"], anchor="w")
            s_lbl.pack(fill="x")

            self.cards[cid] = {"val": v_lbl, "sub": s_lbl}

    def _build_tabs(self):
        self.notebook = ttk.Notebook(self.root, style="Dark.TNotebook")
        self.notebook.pack(fill="both", expand=True, padx=14, pady=(4, 10))

        # Tab 1: Live Telemetry (Loot vs Time & Speed)
        self.tab_live = tk.Frame(self.notebook, bg=THEME["bg_main"])
        self.notebook.add(self.tab_live, text="  📈 Live Loot vs Time  ")
        self._build_live_tab()

        # Tab 2: Loot vs Attacks & Loop Efficiency
        self.tab_attacks = tk.Frame(self.notebook, bg=THEME["bg_main"])
        self.notebook.add(self.tab_attacks, text="  ⚔️ Loot vs Attacks & Loops  ")
        self._build_attacks_tab()

        # Tab 3: Multi-Day Run Comparison ("Runs Across Days")
        self.tab_multiday = tk.Frame(self.notebook, bg=THEME["bg_main"])
        self.notebook.add(self.tab_multiday, text="  📅 Multi-Day Run Comparison  ")
        self._build_multiday_tab()

        # Tab 4: Target Milestones & Storage ETA
        self.tab_milestones = tk.Frame(self.notebook, bg=THEME["bg_main"])
        self.notebook.add(self.tab_milestones, text="  🎯 Milestones & Storage ETA  ")
        self._build_milestones_tab()

    # ─────────────────────────────────────────────────────────────────────────
    #  TAB 1: LIVE LOOT VS TIME (Matplotlib)
    # ─────────────────────────────────────────────────────────────────────────

    def _build_live_tab(self):
        # Create Matplotlib Figure with 2 Subplots (Top: Cumulative Loot, Bottom: Hourly Rate)
        self.fig_live = Figure(figsize=(9, 5), dpi=95, facecolor=THEME["bg_card"])
        self.fig_live.subplots_adjust(left=0.08, right=0.96, top=0.92, bottom=0.10, hspace=0.35)

        self.ax_loot_time = self.fig_live.add_subplot(2, 1, 1)
        self.ax_speed_time = self.fig_live.add_subplot(2, 1, 2)

        self._style_axis(self.ax_loot_time, "Cumulative Loot Gained vs Time Elapsed (Minutes)", "Minutes", "Loot Collected")
        self._style_axis(self.ax_speed_time, "Farming Speed (Hourly Rate) Over Time", "Minutes", "Loot / Hour")

        self.canvas_live = FigureCanvasTkAgg(self.fig_live, master=self.tab_live)
        self.canvas_live.get_tk_widget().pack(fill="both", expand=True, padx=6, pady=6)

    # ─────────────────────────────────────────────────────────────────────────
    #  TAB 2: LOOT VS ATTACKS & LOOP EFFICIENCY
    # ─────────────────────────────────────────────────────────────────────────

    def _build_attacks_tab(self):
        self.fig_attacks = Figure(figsize=(9, 5), dpi=95, facecolor=THEME["bg_card"])
        self.fig_attacks.subplots_adjust(left=0.08, right=0.96, top=0.92, bottom=0.10, hspace=0.35)

        self.ax_loot_runs = self.fig_attacks.add_subplot(2, 1, 1)
        self.ax_loop_cycle = self.fig_attacks.add_subplot(2, 1, 2)

        self._style_axis(self.ax_loot_runs, "Loot Earned on Every Attack (Per-Attack Breakdown)", "Attack Run #", "Loot Won / Attack")
        self._style_axis(self.ax_loop_cycle, "Cumulative Farm Progression Across Attacks", "Attack Run #", "Cumulative Loot")

        self.canvas_attacks = FigureCanvasTkAgg(self.fig_attacks, master=self.tab_attacks)
        self.canvas_attacks.get_tk_widget().pack(fill="both", expand=True, padx=6, pady=6)


    # ─────────────────────────────────────────────────────────────────────────
    #  TAB 3: MULTI-DAY RUN COMPARISON ("Runs Across Days")
    # ─────────────────────────────────────────────────────────────────────────

    def _build_multiday_tab(self):
        # Multi-day comparison container
        top_bar = tk.Frame(self.tab_multiday, bg=THEME["bg_card"], padx=10, pady=6)
        top_bar.pack(fill="x", side="top", padx=6, pady=(6, 2))

        lifetime_lbl = tk.Label(
            top_bar,
            text="📅 HISTORICAL MULTI-RUN PROGRESSION (TODAY VS PREVIOUS RUNS):",
            font=("Segoe UI", 9, "bold"),
            fg=THEME["gold"],
            bg=THEME["bg_card"],
        )
        lifetime_lbl.pack(side="left")

        self.lifetime_summary_lbl = tk.Label(
            top_bar,
            text="Total Lifetime Loot: 0 | Total Runtime: 0h",
            font=("Segoe UI", 9),
            fg=THEME["fg_text"],
            bg=THEME["bg_card"],
        )
        self.lifetime_summary_lbl.pack(side="right")

        # Demo data generator button if empty
        demo_btn = tk.Button(
            top_bar,
            text="✨ Add Demo Multi-Day Run",
            font=("Segoe UI", 8),
            bg=THEME["bg_card_hover"],
            fg=THEME["fg_title"],
            relief="flat",
            padx=8,
            pady=1,
            cursor="hand2",
            command=self._generate_demo_run,
        )
        demo_btn.pack(side="right", padx=10)

        # Multi-day Matplotlib Figure (Top: Bar chart comparison of each run, Bottom: Cumulative growth curve)
        self.fig_multiday = Figure(figsize=(9, 5), dpi=95, facecolor=THEME["bg_card"])
        self.fig_multiday.subplots_adjust(left=0.08, right=0.96, top=0.92, bottom=0.12, hspace=0.38)

        self.ax_compare_bars = self.fig_multiday.add_subplot(2, 1, 1)
        self.ax_growth_curve = self.fig_multiday.add_subplot(2, 1, 2)

        self._style_axis(self.ax_compare_bars, "Run-by-Run Loot & Efficiency Comparison (Session vs Session)", "Farming Session", "Total Loot Gained")
        self._style_axis(self.ax_growth_curve, "Cumulative Multi-Day Total Farm Progression Curve", "Farming Session", "Cumulative Lifetime Loot")

        self.canvas_multiday = FigureCanvasTkAgg(self.fig_multiday, master=self.tab_multiday)
        self.canvas_multiday.get_tk_widget().pack(fill="both", expand=True, padx=6, pady=4)

    # ─────────────────────────────────────────────────────────────────────────
    #  TAB 4: MILESTONES & STORAGE ETA
    # ─────────────────────────────────────────────────────────────────────────

    def _build_milestones_tab(self):
        container = tk.Frame(self.tab_milestones, bg=THEME["bg_main"], padx=14, pady=10)
        container.pack(fill="both", expand=True)

        # Left Column: Target Goal & ETA Calculator
        left_col = tk.Frame(container, bg=THEME["bg_card"], highlightbackground=THEME["border"], highlightthickness=1, padx=16, pady=14)
        left_col.pack(side="left", fill="both", expand=True, padx=(0, 8))

        tk.Label(left_col, text="🎯 TARGET GOAL & ETA CALCULATOR", font=("Segoe UI", 11, "bold"), fg=THEME["gold"], bg=THEME["bg_card"]).pack(anchor="w", pady=(0, 10))

        # Target Selector
        tk.Label(left_col, text="Enter Target Resource Amount (Gold or Elixir):", font=("Segoe UI", 9), fg=THEME["fg_text"], bg=THEME["bg_card"]).pack(anchor="w", pady=(4, 2))
        self.target_entry_var = tk.StringVar(value="5,000,000")
        entry = tk.Entry(left_col, textvariable=self.target_entry_var, font=("Segoe UI", 11), bg=THEME["bg_main"], fg=THEME["fg_title"], insertbackground="white", width=20)
        entry.pack(anchor="w", pady=(0, 10))
        entry.bind("<KeyRelease>", lambda e: self._calculate_milestone_eta())

        # ETA Results Card
        self.eta_card = tk.Frame(left_col, bg=THEME["bg_header"], padx=12, pady=12, highlightbackground=THEME["border"], highlightthickness=1)
        self.eta_card.pack(fill="x", pady=6)

        self.eta_lbl_gold = tk.Label(self.eta_card, text="🪙 Gold Target: Calculating...", font=("Segoe UI", 10, "bold"), fg=THEME["gold"], bg=THEME["bg_header"], anchor="w")
        self.eta_lbl_gold.pack(fill="x", pady=2)

        self.eta_lbl_elixir = tk.Label(self.eta_card, text="🧪 Elixir Target: Calculating...", font=("Segoe UI", 10, "bold"), fg=THEME["elixir"], bg=THEME["bg_header"], anchor="w")
        self.eta_lbl_elixir.pack(fill="x", pady=2)

        # Storage capacity gauge
        tk.Label(left_col, text="Builder Base Maximum Storage Reference:", font=("Segoe UI", 9), fg=THEME["fg_muted"], bg=THEME["bg_card"]).pack(anchor="w", pady=(14, 2))
        self.storage_progress = ttk.Progressbar(left_col, orient="horizontal", mode="determinate", length=300)
        self.storage_progress.pack(fill="x", pady=4)
        self.storage_progress_lbl = tk.Label(left_col, text="Current Fill: 0 / 6,000,000 (0%)", font=("Segoe UI", 9), fg=THEME["fg_muted"], bg=THEME["bg_card"])
        self.storage_progress_lbl.pack(anchor="w")

        # Right Column: Builder Base Wall Upgrade Equivalents
        right_col = tk.Frame(container, bg=THEME["bg_card"], highlightbackground=THEME["border"], highlightthickness=1, padx=16, pady=14)
        right_col.pack(side="left", fill="both", expand=True, padx=(8, 0))

        tk.Label(right_col, text="🧱 WALL UPGRADES FUNDED BY THIS LOOT", font=("Segoe UI", 11, "bold"), fg="#a371f7", bg=THEME["bg_card"]).pack(anchor="w", pady=(0, 10))
        tk.Label(right_col, text="See how much defensive wall progression your farming sessions earned:", font=("Segoe UI", 8), fg=THEME["fg_muted"], bg=THEME["bg_card"]).pack(anchor="w", pady=(0, 8))

        self.wall_labels = {}
        wall_tiers = [
            ("lvl6", "🧱 Level 6 Wall (240k Gold)", 240_000, "#a371f7"),
            ("lvl7", "🧱 Level 7 Wall (400k Gold/Elixir)", 400_000, THEME["gold"]),
            ("lvl8", "🧱 Level 8 Wall (1.2M Gold/Elixir)", 1_200_000, THEME["elixir"]),
            ("lvl9", "🧱 Level 9 Wall (2.0M Gold/Elixir)", 2_000_000, THEME["total"]),
            ("lvl10", "🧱 Level 10 Wall (3.0M Gold/Elixir)", 3_000_000, THEME["speed"]),
        ]

        for wid, wname, cost, color in wall_tiers:
            w_frame = tk.Frame(right_col, bg=THEME["bg_header"], padx=10, pady=8, highlightbackground=THEME["border"], highlightthickness=1)
            w_frame.pack(fill="x", pady=4)

            w_title = tk.Label(w_frame, text=wname, font=("Segoe UI", 9, "bold"), fg=color, bg=THEME["bg_header"])
            w_title.pack(side="left")

            w_count = tk.Label(w_frame, text="0 upgraded", font=("Segoe UI", 10, "bold"), fg="white", bg=THEME["bg_header"])
            w_count.pack(side="right")
            self.wall_labels[wid] = (w_count, cost)

    def _style_axis(self, ax, title, xlabel, ylabel):
        ax.set_facecolor(THEME["bg_card"])
        ax.set_title(title, color=THEME["fg_title"], fontsize=10, fontweight="bold", pad=8)
        ax.set_xlabel(xlabel, color=THEME["fg_muted"], fontsize=8)
        ax.set_ylabel(ylabel, color=THEME["fg_muted"], fontsize=8)
        ax.tick_params(colors=THEME["fg_muted"], labelsize=8)
        for spine in ax.spines.values():
            spine.set_color(THEME["border"])
        ax.grid(True, linestyle="--", alpha=0.18, color=THEME["fg_muted"])

    # ─────────────────────────────────────────────────────────────────────────
    #  LIVE DATA REFRESH & GRAPH DRAWING
    # ─────────────────────────────────────────────────────────────────────────

    def _live_poll_tick(self):
        """Periodic 1.5s timer tick for live dynamic graphs."""
        try:
            if self.auto_refresh_enabled.get():
                self.refresh_data(initial=False)
        except Exception:
            pass
        finally:
            self.root.after(self.refresh_interval_ms, self._live_poll_tick)

    def _on_session_selected(self, event=None):
        selection = self.session_combo.get()
        if "LIVE ACTIVE RUN" in selection:
            self.selected_session_id = None
        else:
            # Extract session ID from selection string
            all_sessions = self.manager.get_all_sessions()
            for s in all_sessions:
                label = f"{s.get('session_id')}: {s.get('date_label')}"
                if label in selection or s.get("session_id") in selection:
                    self.selected_session_id = s.get("session_id")
                    break
        self.refresh_data()

    def refresh_data(self, initial: bool = False):
        """Fetches latest telemetry from AnalyticsManager and redraws all graphs."""
        all_sessions = self.manager.get_all_sessions()
        active_session = self.manager.get_active_session()

        # Update Session Dropdown Combobox values
        combo_vals = []
        if active_session:
            combo_vals.append("🔴 LIVE ACTIVE RUN (Now)")
        for idx, s in enumerate(reversed(all_sessions)):
            sid = s.get("session_id", f"Run #{idx+1}")
            lbl = s.get("date_label", sid)
            loot_str = format_num_compact(s.get("total_loot_gained", 0))
            combo_vals.append(f"{sid} | {lbl} ({loot_str})")

        if not combo_vals:
            combo_vals = ["No Sessions Recorded Yet"]

        curr_sel = self.session_combo.get()
        self.session_combo["values"] = combo_vals
        if initial or not curr_sel or curr_sel not in combo_vals:
            self.session_combo.current(0)

        # Determine target session to render (active or selected)
        target_session = None
        if self.selected_session_id:
            target_session = self.manager.get_session_by_id(self.selected_session_id)
        if target_session is None:
            target_session = active_session if active_session else (all_sessions[-1] if all_sessions else None)

        # Update Live Status Pill
        if active_session and active_session.get("is_active"):
            self.status_pill.config(text="🟢 LIVE BOT RUNNING", fg="#00e676", bg="#0f331b")
        else:
            self.status_pill.config(text="⚪ BOT IDLE (History Mode)", fg="#8b949e", bg="#1f242c")

        # Update Stat Cards
        self._update_cards(target_session, active_session)

        # Redraw Graphs
        self._draw_live_graphs(target_session)
        self._draw_attack_graphs(target_session)
        self._draw_multiday_graphs()

        # Update Milestone ETA
        self._calculate_milestone_eta(target_session)

    def _update_cards(self, session: Optional[Dict[str, Any]], active_session: Optional[Dict[str, Any]]):
        if not session:
            for cid in self.cards:
                self.cards[cid]["val"].config(text="0")
                self.cards[cid]["sub"].config(text="No data")
            return

        g = session.get("total_gold_gained", 0)
        e = session.get("total_elixir_gained", 0)
        dur = session.get("duration_sec", 0.0)
        runs = session.get("runs_completed", 0)
        spd = session.get("avg_rate_hr", 0.0)
        peak = session.get("peak_rate_hr", 0.0)

        g_rate = (g / dur * 3600.0) if dur > 10 else 0.0
        e_rate = (e / dur * 3600.0) if dur > 10 else 0.0
        avg_loot_run = (g + e) / runs if runs > 0 else 0

        self.cards["gold"]["val"].config(text=f"+{g:,}")
        self.cards["gold"]["sub"].config(text=f"+{format_num_compact(g_rate)}/hr")

        self.cards["elixir"]["val"].config(text=f"+{e:,}")
        self.cards["elixir"]["sub"].config(text=f"+{format_num_compact(e_rate)}/hr")

        self.cards["speed"]["val"].config(text=f"{format_num_compact(spd)}/hr")
        self.cards["speed"]["sub"].config(text=f"Peak: {format_num_compact(peak)}/hr")

        self.cards["time"]["val"].config(text=format_duration_sec(dur))
        self.cards["time"]["sub"].config(text="Live Active" if session.get("is_active") else "Session Finished")

        self.cards["runs"]["val"].config(text=f"{runs} Attacks")
        self.cards["runs"]["sub"].config(text=f"Avg: {format_num_compact(avg_loot_run)}/attack")

        # Wall upgrades: count based on total loot / cost
        tot_loot = g + e
        lvl8_walls = tot_loot // 1_200_000
        self.cards["walls"]["val"].config(text=f"{lvl8_walls} Walls")
        self.cards["walls"]["sub"].config(text="Equivalent Lvl 8 Walls")

    # ─────────────────────────────────────────────────────────────────────────
    #  GRAPH 1: LOOT VS TIME & HOURLY SPEED
    # ─────────────────────────────────────────────────────────────────────────

    def _draw_live_graphs(self, session: Optional[Dict[str, Any]]):
        self.ax_loot_time.clear()
        self.ax_speed_time.clear()

        use_ist = getattr(self, "show_ist_time", None) is not None and self.show_ist_time.get()
        x_label = "IST Clock Time (UTC+5:30)" if use_ist else "Time Elapsed (Minutes)"
        self._style_axis(self.ax_loot_time, f"Cumulative Loot Gained vs {x_label}", x_label, "Loot Collected")
        self._style_axis(self.ax_speed_time, f"Farming Speed (Hourly Rate) Over {x_label}", x_label, "Loot / Hour")

        if not session or not session.get("history"):
            self.ax_loot_time.text(0.5, 0.5, "No telemetry points recorded yet.\nRun the autoclicker to start live tracking!",
                                   color=THEME["fg_muted"], ha="center", va="center", transform=self.ax_loot_time.transAxes)
            self.canvas_live.draw()
            return

        from datetime import timezone, timedelta
        IST = timezone(timedelta(hours=5, minutes=30))

        history = session["history"]
        base_start = session.get("start_time", 0)
        gold_gains = [pt.get("g_gain", 0) for pt in history]
        elixir_gains = [pt.get("e_gain", 0) for pt in history]
        speeds = [pt.get("speed", 0) for pt in history]

        if use_ist:
            x_vals = [pt.get("t") or (base_start + pt.get("elapsed", 0)) for pt in history]
            formatter = ticker.FuncFormatter(lambda val, _: datetime.fromtimestamp(val, tz=IST).strftime("%I:%M %p"))
        else:
            x_vals = [pt.get("elapsed", 0) / 60.0 for pt in history]
            formatter = ticker.FuncFormatter(lambda y, _: f"{y:.1f}m")

        # Top Plot: Gold & Elixir Cumulative Loot vs Time
        self.ax_loot_time.plot(x_vals, gold_gains, color=THEME["gold"], label="🪙 Gold Gained", linewidth=2.2)
        self.ax_loot_time.fill_between(x_vals, gold_gains, color=THEME["gold"], alpha=0.12)

        self.ax_loot_time.plot(x_vals, elixir_gains, color=THEME["elixir"], label="🧪 Elixir Gained", linewidth=2.2)
        self.ax_loot_time.fill_between(x_vals, elixir_gains, color=THEME["elixir"], alpha=0.12)

        self.ax_loot_time.xaxis.set_major_formatter(formatter)
        self.ax_loot_time.xaxis.set_major_locator(ticker.MaxNLocator(nbins=7))
        self.ax_loot_time.yaxis.set_major_formatter(ticker.FuncFormatter(lambda y, _: format_num_compact(y)))
        self.ax_loot_time.legend(facecolor=THEME["bg_card"], edgecolor=THEME["border"], labelcolor=THEME["fg_title"], loc="upper left", fontsize=8)

        # Bottom Plot: Farming Speed (Loot/hr) vs Time
        self.ax_speed_time.plot(x_vals, speeds, color=THEME["speed"], label="⚡ Hourly Speed (Loot/hr)", linewidth=1.8)
        self.ax_speed_time.fill_between(x_vals, speeds, color=THEME["speed"], alpha=0.15)
        self.ax_speed_time.xaxis.set_major_formatter(formatter)
        self.ax_speed_time.xaxis.set_major_locator(ticker.MaxNLocator(nbins=7))
        self.ax_speed_time.yaxis.set_major_formatter(ticker.FuncFormatter(lambda y, _: format_num_compact(y)))
        self.ax_speed_time.legend(facecolor=THEME["bg_card"], edgecolor=THEME["border"], labelcolor=THEME["fg_title"], loc="upper left", fontsize=8)

        self.canvas_live.draw()

    # ─────────────────────────────────────────────────────────────────────────
    #  GRAPH 2: LOOT VS ATTACKS & LOOP EFFICIENCY
    # ─────────────────────────────────────────────────────────────────────────

    def _draw_attack_graphs(self, session: Optional[Dict[str, Any]]):
        self.ax_loot_runs.clear()
        self.ax_loop_cycle.clear()
        self._style_axis(self.ax_loot_runs, "Loot Earned on Every Attack (Per-Attack Breakdown)", "Attack Run #", "Loot Won / Attack")
        self._style_axis(self.ax_loop_cycle, "Cumulative Farm Progression Across Attacks", "Attack Run #", "Cumulative Loot")

        breakdown = self.manager.get_attack_breakdown(session)
        if breakdown["count"] == 0:
            self.ax_loot_runs.text(0.5, 0.5, "Waiting for first attack run to complete...\nEvery attack's Gold & Elixir loot will be recorded here!",
                                   color=THEME["fg_muted"], ha="center", va="center", transform=self.ax_loot_runs.transAxes)
            self.canvas_attacks.draw()
            return

        run_nums = breakdown["attack_nums"]
        g_per_run = breakdown["gold"]
        e_per_run = breakdown["elixir"]
        tot_per_run = breakdown["total"]

        # Top: Grouped bar chart of Loot won per Attack
        bar_width = 0.35
        x_indices = list(range(len(run_nums)))
        self.ax_loot_runs.bar([x - bar_width/2 for x in x_indices], g_per_run, width=bar_width, color=THEME["gold"], label="🪙 Gold / Attack", alpha=0.9)
        self.ax_loot_runs.bar([x + bar_width/2 for x in x_indices], e_per_run, width=bar_width, color=THEME["elixir"], label="🧪 Elixir / Attack", alpha=0.9)
        self.ax_loot_runs.set_xticks(x_indices)
        self.ax_loot_runs.set_xticklabels([f"Atk #{r}" for r in run_nums])
        self.ax_loot_runs.yaxis.set_major_formatter(ticker.FuncFormatter(lambda y, _: format_num_compact(y)))
        self.ax_loot_runs.legend(facecolor=THEME["bg_card"], edgecolor=THEME["border"], labelcolor=THEME["fg_title"], loc="upper left", fontsize=8)

        # Bottom: Cumulative progression curve across attacks
        cumulative_loot = []
        c_sum = 0
        for tot in tot_per_run:
            c_sum += tot
            cumulative_loot.append(c_sum)

        self.ax_loop_cycle.plot(x_indices, cumulative_loot, color=THEME["total"], marker="o", linewidth=2.0, label="Cumulative Loot Across Attacks")
        self.ax_loop_cycle.fill_between(x_indices, cumulative_loot, color=THEME["total"], alpha=0.15)
        self.ax_loop_cycle.set_xticks(x_indices)
        self.ax_loop_cycle.set_xticklabels([f"Atk #{r}" for r in run_nums])
        self.ax_loop_cycle.yaxis.set_major_formatter(ticker.FuncFormatter(lambda y, _: format_num_compact(y)))
        self.ax_loop_cycle.legend(facecolor=THEME["bg_card"], edgecolor=THEME["border"], labelcolor=THEME["fg_title"], loc="upper left", fontsize=8)

        self.canvas_attacks.draw()

    # ─────────────────────────────────────────────────────────────────────────
    #  GRAPH 3: MULTI-DAY RUN COMPARISON ("Runs Across Days")
    # ─────────────────────────────────────────────────────────────────────────

    def _draw_multiday_graphs(self):
        self.ax_compare_bars.clear()
        self.ax_growth_curve.clear()
        self._style_axis(self.ax_compare_bars, "Run-by-Run Loot Comparison (Today vs Past Sessions)", "Farming Session", "Total Loot Gained")
        self._style_axis(self.ax_growth_curve, "Cumulative Multi-Day Total Farm Progression Curve", "Farming Session", "Cumulative Lifetime Loot")

        comparison = self.manager.get_multi_run_comparison()
        lifetime = self.manager.get_lifetime_stats()

        # Update Top Lifetime Summary Text
        self.lifetime_summary_lbl.config(
            text=f"⭐ Lifetime Loot: {format_num_compact(lifetime['total_loot'])} (🪙 {format_num_compact(lifetime['total_gold'])} | 🧪 {format_num_compact(lifetime['total_elixir'])}) | "
                 f"⏱️ Total Farm Time: {lifetime['total_hours']:.1f}h | ⚔️ Attacks: {lifetime['total_runs']} | ⚡ Overall Speed: {format_num_compact(lifetime['overall_speed'])}/hr"
        )

        if comparison["count"] == 0:
            self.ax_compare_bars.text(0.5, 0.5, "No multi-day runs recorded yet.\nClick '✨ Add Demo Multi-Day Run' to visualize comparison!",
                                      color=THEME["fg_muted"], ha="center", va="center", transform=self.ax_compare_bars.transAxes)
            self.canvas_multiday.draw()
            return

        labels = comparison["short_labels"]
        gold_gains = comparison["gold_gains"]
        elixir_gains = comparison["elixir_gains"]
        cumulative = comparison["cumulative_loot"]

        x_indices = list(range(len(labels)))
        bar_width = 0.38

        # Top Subplot: Run-by-run bar comparison
        self.ax_compare_bars.bar([x - bar_width/2 for x in x_indices], gold_gains, width=bar_width, color=THEME["gold"], label="🪙 Gold Gained", alpha=0.9)
        self.ax_compare_bars.bar([x + bar_width/2 for x in x_indices], elixir_gains, width=bar_width, color=THEME["elixir"], label="🧪 Elixir Gained", alpha=0.9)
        self.ax_compare_bars.set_xticks(x_indices)
        self.ax_compare_bars.set_xticklabels(labels)
        self.ax_compare_bars.yaxis.set_major_formatter(ticker.FuncFormatter(lambda y, _: format_num_compact(y)))
        self.ax_compare_bars.legend(facecolor=THEME["bg_card"], edgecolor=THEME["border"], labelcolor=THEME["fg_title"], loc="upper left", fontsize=8)

        # Bottom Subplot: Multi-day cumulative progression curve
        self.ax_growth_curve.plot(x_indices, cumulative, color=THEME["total"], marker="s", linewidth=2.4, label="Lifetime Cumulative Loot Curve")
        self.ax_growth_curve.fill_between(x_indices, cumulative, color=THEME["total"], alpha=0.15)
        self.ax_growth_curve.set_xticks(x_indices)
        self.ax_growth_curve.set_xticklabels(labels)
        self.ax_growth_curve.yaxis.set_major_formatter(ticker.FuncFormatter(lambda y, _: format_num_compact(y)))
        self.ax_growth_curve.legend(facecolor=THEME["bg_card"], edgecolor=THEME["border"], labelcolor=THEME["fg_title"], loc="upper left", fontsize=8)

        self.canvas_multiday.draw()

    # ─────────────────────────────────────────────────────────────────────────
    #  TAB 4: MILESTONE & ETA CALCULATOR
    # ─────────────────────────────────────────────────────────────────────────

    def _calculate_milestone_eta(self, session: Optional[Dict[str, Any]] = None):
        if session is None:
            active_session = self.manager.get_active_session()
            all_sessions = self.manager.get_all_sessions()
            session = active_session if active_session else (all_sessions[-1] if all_sessions else None)

        if not session:
            return

        # Parse target value
        raw_val = self.target_entry_var.get().replace(",", "").replace(" ", "").upper()
        target = 5_000_000
        try:
            if "M" in raw_val:
                target = int(float(raw_val.replace("M", "")) * 1_000_000)
            elif "K" in raw_val:
                target = int(float(raw_val.replace("K", "")) * 1_000)
            else:
                target = int(raw_val)
        except Exception:
            target = 5_000_000

        curr_gold = session.get("final_gold", 0) or 0
        curr_elixir = session.get("final_elixir", 0) or 0
        dur = session.get("duration_sec", 0.0)
        g_gain = session.get("total_gold_gained", 0)
        e_gain = session.get("total_elixir_gained", 0)

        g_rate = (g_gain / dur * 3600.0) if dur > 10 else 1.0
        e_rate = (e_gain / dur * 3600.0) if dur > 10 else 1.0

        # Gold ETA
        gold_needed = max(0, target - curr_gold)
        gold_eta_sec = (gold_needed / g_rate) * 3600.0 if g_rate > 1000 else 0
        if gold_needed == 0:
            self.eta_lbl_gold.config(text=f"🪙 Gold Target ({target:,}): REACHED! Capacity full.")
        elif g_rate > 1000:
            self.eta_lbl_gold.config(text=f"🪙 Gold Target ({target:,}): {gold_needed:,} remaining (~{format_duration_sec(gold_eta_sec)} left @ {format_num_compact(g_rate)}/hr)")
        else:
            self.eta_lbl_gold.config(text=f"🪙 Gold Target ({target:,}): {gold_needed:,} remaining (Calculating speed...)")

        # Elixir ETA
        elixir_needed = max(0, target - curr_elixir)
        elixir_eta_sec = (elixir_needed / e_rate) * 3600.0 if e_rate > 1000 else 0
        if elixir_needed == 0:
            self.eta_lbl_elixir.config(text=f"🧪 Elixir Target ({target:,}): REACHED! Capacity full.")
        elif e_rate > 1000:
            self.eta_lbl_elixir.config(text=f"🧪 Elixir Target ({target:,}): {elixir_needed:,} remaining (~{format_duration_sec(elixir_eta_sec)} left @ {format_num_compact(e_rate)}/hr)")
        else:
            self.eta_lbl_elixir.config(text=f"🧪 Elixir Target ({target:,}): {elixir_needed:,} remaining (Calculating speed...)")

        # Storage capacity gauge (Builder Base ceiling 6,000,000)
        MAX_STORAGE = 6_000_000
        pct = min(100.0, (curr_gold / MAX_STORAGE) * 100.0) if MAX_STORAGE > 0 else 0.0
        self.storage_progress["value"] = pct
        self.storage_progress_lbl.config(text=f"Current Gold: {curr_gold:,} / {MAX_STORAGE:,} ({pct:.1f}% Full)")

        # Wall upgrades
        tot_loot = g_gain + e_gain
        for wid, (w_lbl, cost) in self.wall_labels.items():
            count = tot_loot // cost
            w_lbl.config(text=f"{count} fully funded")

    # ─────────────────────────────────────────────────────────────────────────
    #  DEMO RUN GENERATOR (For instant testing of 3-day comparisons)
    # ─────────────────────────────────────────────────────────────────────────

    def _generate_demo_run(self):
        """Generates a sample historical session to demonstrate multi-day graphs."""
        day_offset = len(self.manager.get_all_sessions()) + 1
        now = time.time() - (day_offset * 86400)
        dt = datetime.fromtimestamp(now)

        sid = f"Run_{dt.strftime('%Y-%m-%d_%H-%M-%S')}"
        lbl = dt.strftime("%b %d, %Y (%I:%M %p)")

        # Synthetic 2-3 hour session data
        duration = 7200.0 + (day_offset * 600)
        gold = 2500000 + (day_offset * 400000)
        elixir = 2200000 + (day_offset * 350000)
        tot = gold + elixir
        runs = 16 + (day_offset * 2)

        history = []
        for r in range(1, runs + 1):
            elapsed = (duration / runs) * r
            g_step = int((gold / runs) * r)
            e_step = int((elixir / runs) * r)
            history.append({
                "t": now + elapsed,
                "elapsed": elapsed,
                "gold": 2000000 + g_step,
                "elixir": 2000000 + e_step,
                "g_gain": g_step,
                "e_gain": e_step,
                "tot_gain": g_step + e_step,
                "runs": r,
                "loop": r,
                "speed": round((g_step + e_step) / elapsed * 3600.0, 1),
            })

        demo_session = {
            "session_id": sid,
            "date_label": lbl,
            "start_time": now,
            "end_time": now + duration,
            "is_active": False,
            "start_gold": 2000000,
            "start_elixir": 2000000,
            "final_gold": 2000000 + gold,
            "final_elixir": 2000000 + elixir,
            "total_gold_gained": gold,
            "total_elixir_gained": elixir,
            "total_loot_gained": tot,
            "duration_sec": duration,
            "runs_completed": runs,
            "loops_completed": runs,
            "peak_rate_hr": (tot / duration) * 3600.0 * 1.3,
            "avg_rate_hr": (tot / duration) * 3600.0,
            "history": history,
        }

        self.manager._data.setdefault("sessions", []).append(demo_session)
        self.manager._save_to_disk()
        self.refresh_data()
        messagebox.showinfo("Demo Run Added", f"Added historical run: '{lbl}'\nCheck the '📅 Multi-Day Run Comparison' tab to view side-by-side graphs!")

    # ─────────────────────────────────────────────────────────────────────────
    #  LOCAL WEB DASHBOARD LAUNCHER
    # ─────────────────────────────────────────────────────────────────────────

    def open_web_dashboard(self):
        """Starts local Flask web server (if not running) and opens browser."""
        if not FLASK_AVAILABLE:
            messagebox.showwarning("Web Server", "Flask is not available. Please use the Desktop Dashboard.")
            return

        if self.web_server_thread is None or not self.web_server_thread.is_alive():
            self.web_server_thread = threading.Thread(target=start_flask_server, args=(self.web_port,), daemon=True)
            self.web_server_thread.start()
            time.sleep(0.5)

        url = f"http://127.0.0.1:{self.web_port}"
        webbrowser.open(url)


# ─────────────────────────────────────────────────────────────────────────────
#  EMBEDDED FLASK WEB DASHBOARD (HTML5 + Chart.js)
# ─────────────────────────────────────────────────────────────────────────────

def create_flask_app():
    app = Flask(__name__)
    am = AnalyticsManager()

    WEB_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Clash of Clans Live Farm Analytics</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        :root {
            --bg: #0d1117;
            --card: #161b22;
            --border: #30363d;
            --text: #f0f6fc;
            --muted: #8b949e;
            --gold: #ffc107;
            --elixir: #e040fb;
            --total: #00e5ff;
            --speed: #00e676;
        }
        body {
            margin: 0;
            padding: 20px;
            background: var(--bg);
            color: var(--text);
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        }
        .header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding-bottom: 16px;
            border-bottom: 1px solid var(--border);
            margin-bottom: 20px;
        }
        .title { font-size: 20px; font-weight: bold; color: var(--text); }
        .badge {
            background: #1f242c;
            color: var(--speed);
            padding: 6px 14px;
            border-radius: 20px;
            font-size: 13px;
            font-weight: bold;
            border: 1px solid var(--border);
        }
        .grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
            gap: 12px;
            margin-bottom: 24px;
        }
        .card {
            background: var(--card);
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 14px;
        }
        .card-title { font-size: 12px; font-weight: bold; color: var(--muted); margin-bottom: 6px; }
        .card-val { font-size: 20px; font-weight: bold; }
        .card-sub { font-size: 12px; color: var(--muted); margin-top: 4px; }
        .chart-box {
            background: var(--card);
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 16px;
            margin-bottom: 20px;
        }
        .chart-title { font-size: 15px; font-weight: bold; margin-bottom: 12px; color: var(--text); }
        .toggle-btn {
            background: var(--card);
            border: 1px solid var(--border);
            color: var(--muted);
            padding: 5px 12px;
            border-radius: 6px;
            font-size: 12px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.2s ease;
        }
        .toggle-btn:hover {
            background: #21262d;
            color: var(--text);
        }
        .toggle-btn.active {
            background: rgba(0, 229, 255, 0.15);
            border-color: var(--total);
            color: var(--total);
        }
    </style>
</head>
<body>
    <div class="header">
        <div>
            <div class="title">⚡ CLASH OF CLANS LIVE FARM TELEMETRY</div>
            <div style="font-size: 13px; color: var(--muted);">Real-Time Live Attack Analytics & Multi-Day Comparative Progression</div>
        </div>
        <div style="display: flex; align-items: center; gap: 10px;">
            <div style="display: flex; align-items: center; gap: 6px; background: var(--card); padding: 4px 8px; border-radius: 8px; border: 1px solid var(--border);">
                <span style="font-size: 12px; color: var(--muted);">Time Axis:</span>
                <button id="btnIST" class="toggle-btn active" onclick="setTimeMode('ist')">⏰ Real IST Time</button>
                <button id="btnElapsed" class="toggle-btn" onclick="setTimeMode('elapsed')">⏱️ Elapsed Min</button>
            </div>
            <div id="liveBadge" class="badge">🟢 LIVE POLLING</div>
        </div>
    </div>

    <div class="grid">
        <div class="card">
            <div class="card-title">🪙 GOLD FARMED</div>
            <div id="cardGold" class="card-val" style="color: var(--gold);">+0</div>
            <div id="cardGoldRate" class="card-sub">+0/hr</div>
        </div>
        <div class="card">
            <div class="card-title">🧪 ELIXIR FARMED</div>
            <div id="cardElixir" class="card-val" style="color: var(--elixir);">+0</div>
            <div id="cardElixirRate" class="card-sub">+0/hr</div>
        </div>
        <div class="card">
            <div class="card-title">⚡ CURRENT SPEED</div>
            <div id="cardSpeed" class="card-val" style="color: var(--speed);">0 / hr</div>
            <div id="cardPeak" class="card-sub">Peak: 0/hr</div>
        </div>
        <div class="card">
            <div class="card-title">⏱️ SESSION TIME</div>
            <div id="cardTime" class="card-val" style="color: var(--total);">00m 00s</div>
            <div id="cardStatus" class="card-sub">Tracking Active</div>
        </div>
        <div class="card">
            <div class="card-title">⚔️ ATTACKS COMPLETED</div>
            <div id="cardRuns" class="card-val" style="color: #ff9100;">0 Runs</div>
            <div id="cardAvg" class="card-sub">Avg: 0 / run</div>
        </div>
    </div>

    <div class="chart-box">
        <div id="timeChartTitle" class="chart-title">📈 Live Cumulative Loot Gained vs Real Time (IST Clock Time)</div>
        <canvas id="timeChart" height="90"></canvas>
    </div>

    <div class="chart-box">
        <div class="chart-title">⚔️ Loot Earned on Every Attack (Individual Per-Attack Breakdown)</div>
        <canvas id="attackChart" height="90"></canvas>
    </div>

    <div class="chart-box">
        <div class="chart-title">📅 Multi-Day Run Comparison (Session 1 Today vs Session 2 vs Session 3)</div>
        <canvas id="multiDayChart" height="90"></canvas>
    </div>

    <script>
        let timeChart = null;
        let attackChart = null;
        let multiDayChart = null;
        let timeMode = 'ist'; // 'ist' or 'elapsed'

        function setTimeMode(mode) {
            timeMode = mode;
            document.getElementById('btnIST').className = 'toggle-btn' + (mode === 'ist' ? ' active' : '');
            document.getElementById('btnElapsed').className = 'toggle-btn' + (mode === 'elapsed' ? ' active' : '');
            const titleEl = document.getElementById('timeChartTitle');
            if (titleEl) {
                titleEl.innerText = mode === 'ist' 
                    ? "📈 Live Cumulative Loot Gained vs Real Time (IST Clock Time)" 
                    : "📈 Live Cumulative Loot Gained vs Time Elapsed (Minutes)";
            }
            updateDashboard();
        }

        function formatCompact(num) {
            if (!num) return "0";
            if (num >= 1000000) return (num / 1000000).toFixed(2) + "M";
            if (num >= 1000) return (num / 1000).toFixed(1) + "k";
            return num.toLocaleString();
        }

        async function updateDashboard() {
            try {
                const res = await fetch('/api/data');
                const data = await res.json();
                const session = data.active_session || data.latest_session;

                // Update live connection badge
                const badge = document.getElementById('liveBadge');
                if (data.active_session) {
                    badge.innerText = "🟢 LIVE BOT CONNECTED";
                    badge.style.color = "var(--speed)";
                    badge.style.borderColor = "var(--speed)";
                    document.getElementById('cardStatus').innerText = "🟢 Live Active";
                } else {
                    badge.innerText = "⚪ BOT DISCONNECTED (Restart Bot in Session 2 to Sync)";
                    badge.style.color = "var(--muted)";
                    badge.style.borderColor = "var(--border)";
                    document.getElementById('cardStatus').innerText = "Last Saved Session";
                }

                if (session) {
                    const g = session.total_gold_gained || 0;
                    const e = session.total_elixir_gained || 0;
                    const dur = session.duration_sec || 0;
                    const gRate = dur > 10 ? (g / dur * 3600) : 0;
                    const eRate = dur > 10 ? (e / dur * 3600) : 0;
                    const speed = session.avg_rate_hr || 0;

                    document.getElementById('cardGold').innerText = "+" + g.toLocaleString();
                    document.getElementById('cardGoldRate').innerText = "+" + formatCompact(gRate) + "/hr";
                    document.getElementById('cardElixir').innerText = "+" + e.toLocaleString();
                    document.getElementById('cardElixirRate').innerText = "+" + formatCompact(eRate) + "/hr";
                    document.getElementById('cardSpeed').innerText = formatCompact(speed) + "/hr";
                    document.getElementById('cardPeak').innerText = "Peak: " + formatCompact(session.peak_rate_hr || 0) + "/hr";
                    document.getElementById('cardRuns').innerText = (session.runs_completed || 0) + " Attacks";

                    const mins = Math.floor(dur / 60);
                    const secs = Math.floor(dur % 60);
                    document.getElementById('cardTime').innerText = mins + "m " + secs + "s";

                    // Update Live Chart
                    if (session.history && session.history.length > 0) {
                        const baseStart = session.start_time || 0;
                        const labels = session.history.map(h => {
                            if (timeMode === 'ist') {
                                const ts = h.t ? (h.t * 1000) : ((baseStart + h.elapsed) * 1000);
                                const d = new Date(ts);
                                return d.toLocaleTimeString('en-IN', {
                                    timeZone: 'Asia/Kolkata',
                                    hour: 'numeric',
                                    minute: '2-digit',
                                    hour12: true
                                });
                            } else {
                                return (h.elapsed / 60).toFixed(1) + "m";
                            }
                        });
                        const goldData = session.history.map(h => h.g_gain);
                        const elixirData = session.history.map(h => h.e_gain);

                        if (!timeChart) {
                            const ctx = document.getElementById('timeChart').getContext('2d');
                            timeChart = new Chart(ctx, {
                                type: 'line',
                                data: {
                                    labels: labels,
                                    datasets: [
                                        { label: 'Gold Gained', data: goldData, borderColor: '#ffc107', backgroundColor: 'rgba(255, 193, 7, 0.1)', fill: true, tension: 0.2 },
                                        { label: 'Elixir Gained', data: elixirData, borderColor: '#e040fb', backgroundColor: 'rgba(224, 64, 251, 0.1)', fill: true, tension: 0.2 }
                                    ]
                                },
                                options: {
                                    responsive: true,
                                    plugins: {
                                        tooltip: {
                                            callbacks: {
                                                title: function(items) {
                                                    if (!items.length) return '';
                                                    const idx = items[0].dataIndex;
                                                    const h = session.history[idx];
                                                    if (!h) return items[0].label;
                                                    const ts = h.t ? (h.t * 1000) : ((baseStart + h.elapsed) * 1000);
                                                    const d = new Date(ts);
                                                    const istStr = d.toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true });
                                                    const elapsedMins = (h.elapsed / 60).toFixed(1) + "m (" + Math.floor(h.elapsed) + "s)";
                                                    return '⏰ ' + istStr + ' IST  |  ⏱️ +' + elapsedMins;
                                                },
                                                label: function(context) {
                                                    const label = context.dataset.label || '';
                                                    const val = context.parsed.y || 0;
                                                    return label + ': +' + val.toLocaleString() + ' (' + formatCompact(val) + ')';
                                                }
                                            }
                                        }
                                    },
                                    scales: {
                                        y: { ticks: { callback: v => formatCompact(v), color: '#8b949e' }, grid: { color: '#30363d' } },
                                        x: {
                                            ticks: {
                                                autoSkip: true,
                                                maxTicksLimit: 12,
                                                maxRotation: 0,
                                                minRotation: 0,
                                                color: '#8b949e'
                                            },
                                            grid: { color: '#30363d' }
                                        }
                                    }
                                }
                            });
                        } else {
                            timeChart.data.labels = labels;
                            timeChart.data.datasets[0].data = goldData;
                            timeChart.data.datasets[1].data = elixirData;
                            timeChart.update('none');
                        }
                    }
                }

                // Update Per-Attack Loot Breakdown Chart
                if (data.attacks && data.attacks.count > 0) {
                    const atkLabels = data.attacks.labels;
                    const atkGold = data.attacks.gold;
                    const atkElixir = data.attacks.elixir;

                    if (!attackChart) {
                        const actx = document.getElementById('attackChart').getContext('2d');
                        attackChart = new Chart(actx, {
                            type: 'bar',
                            data: {
                                labels: atkLabels,
                                datasets: [
                                    { label: 'Gold Won', data: atkGold, backgroundColor: '#ffc107', borderRadius: 4 },
                                    { label: 'Elixir Won', data: atkElixir, backgroundColor: '#e040fb', borderRadius: 4 }
                                ]
                            },
                            options: {
                                responsive: true,
                                plugins: {
                                    tooltip: {
                                        callbacks: {
                                            title: function(items) {
                                                if (!items.length) return '';
                                                const idx = items[0].dataIndex;
                                                const atkNum = data.attacks.attack_nums ? data.attacks.attack_nums[idx] : (idx + 1);
                                                const istTime = (data.attacks.times_ist && data.attacks.times_ist[idx]) ? (' @ ' + data.attacks.times_ist[idx] + ' IST') : '';
                                                return '⚔️ Attack #' + atkNum + istTime;
                                            },
                                            label: function(context) {
                                                const label = context.dataset.label || '';
                                                const val = context.parsed.y || 0;
                                                return label + ': +' + val.toLocaleString() + ' (' + formatCompact(val) + ')';
                                            },
                                            afterBody: function(items) {
                                                if (!items.length) return '';
                                                const idx = items[0].dataIndex;
                                                const tot = data.attacks.total ? data.attacks.total[idx] : 0;
                                                return 'Total Won: +' + tot.toLocaleString() + ' (' + formatCompact(tot) + ')';
                                            }
                                        }
                                    }
                                },
                                scales: {
                                    y: { ticks: { callback: v => formatCompact(v), color: '#8b949e' }, grid: { color: '#30363d' } },
                                    x: {
                                        ticks: {
                                            autoSkip: true,
                                            maxTicksLimit: 16,
                                            maxRotation: 0,
                                            minRotation: 0,
                                            color: '#8b949e'
                                        },
                                        grid: { color: '#30363d' }
                                    }
                                }
                            }
                        });
                    } else {
                        attackChart.data.labels = atkLabels;
                        attackChart.data.datasets[0].data = atkGold;
                        attackChart.data.datasets[1].data = atkElixir;
                        attackChart.update('none');
                    }
                }

                // Update Multi-Day Comparison Chart
                if (data.multi_run && data.multi_run.count > 0) {
                    const multiLabels = data.multi_run.short_labels;
                    const multiGold = data.multi_run.gold_gains;
                    const multiElixir = data.multi_run.elixir_gains;

                    if (!multiDayChart) {
                        const mctx = document.getElementById('multiDayChart').getContext('2d');
                        multiDayChart = new Chart(mctx, {
                            type: 'bar',
                            data: {
                                labels: multiLabels,
                                datasets: [
                                    { label: 'Gold Gained', data: multiGold, backgroundColor: '#ffc107' },
                                    { label: 'Elixir Gained', data: multiElixir, backgroundColor: '#e040fb' }
                                ]
                            },
                            options: {
                                responsive: true,
                                scales: {
                                    y: { ticks: { callback: v => formatCompact(v), color: '#8b949e' }, grid: { color: '#30363d' } },
                                    x: { ticks: { color: '#8b949e' }, grid: { color: '#30363d' } }
                                }
                            }
                        });
                    } else {
                        multiDayChart.data.labels = multiLabels;
                        multiDayChart.data.datasets[0].data = multiGold;
                        multiDayChart.data.datasets[1].data = multiElixir;
                        multiDayChart.update('none');
                    }
                }
            } catch (err) {
                console.error("Polling error:", err);
            }
        }

        setInterval(updateDashboard, 2000);
        updateDashboard();
    </script>
</body>
</html>
    """

    @app.route("/")
    def index():
        return render_template_string(WEB_HTML)

    @app.route("/api/data")
    def api_data():
        all_s = am.get_all_sessions()
        active_s = am.get_active_session()
        multi = am.get_multi_run_comparison()
        lifetime = am.get_lifetime_stats()
        latest = active_s if active_s else (all_s[-1] if all_s else None)
        attacks = am.get_attack_breakdown(latest)
        return jsonify({
            "active_session": active_s,
            "latest_session": latest,
            "multi_run": multi,
            "lifetime": lifetime,
            "attacks": attacks,
        })

    return app


def start_flask_server(port: int = 5050):
    try:
        app = create_flask_app()
        import logging
        log = logging.getLogger("werkzeug")
        log.setLevel(logging.ERROR)
        app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)
    except Exception as ex:
        print(f"Flask server exception: {ex}")


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN ENTRYPOINT
# ─────────────────────────────────────────────────────────────────────────────

def main():
    if "--web" in sys.argv:
        print("Starting Clash of Clans Analytics Web Dashboard at http://127.0.0.1:5050 ...")
        start_flask_server(5050)
        return

    root = tk.Tk()
    app = AnalyticsDashboardApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
