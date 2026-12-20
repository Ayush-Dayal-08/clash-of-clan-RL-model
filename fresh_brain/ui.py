"""
fresh_brain/ui.py — Fresh Brain 24/7 Single-Account Control Center (Tkinter UI)
===============================================================================
Dark-themed command center for the brand-new Fresh Brain:
- Live Computer OS Clock header (ticks every 1s directly from OS datetime.now())
- Builder Status & Keep-1-Free-Builder Toggle (ON = 1 idle, OFF = all 24/7)
- Always-Full-Resources (No Dumping) policy toggle & On-Demand buttons
- Dumping Farming: On-Demand button + Continuous Toggle + OS Clock Scheduler
- Raw Village Data Inspector (Upgrading buildings, Troops, Spells, Heroes, Pets, Walls)
- Visual Abilities Flow Map (highlights active node live) & Activity Log
"""

import os
import json
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
import logging
from typing import Dict, Any, Optional, List

from fresh_brain.config import ALL_WEEKDAYS
from fresh_brain.engine import FreshBrainEngine
from fresh_brain.flow_map import FlowState
from fresh_brain.brain_sequencer import (
    AVAILABLE_VARIABLES,
    AVAILABLE_OPERATORS,
    AVAILABLE_STEP_TYPES,
    BrainStep,
    validate_python_syntax,
    PythonSandboxExecutor,
)

try:
    from autoclicker import PositionPicker, DragPicker
except Exception:
    PositionPicker = None
    DragPicker = None

# Autocomplete list for Custom Python Script Editor
AUTOCOMPLETE_WORDS = sorted(list(set(
    list(AVAILABLE_VARIABLES.keys()) +
    [
        # Control Flow & Engine
        "jump(", "delay(", "wait_os_clock()", "stop_engine()",
        "run_ability(", "run_sequence(",
        # Mouse & Touch
        "click(", "double_click(", "right_click(", "long_press(",
        "drag(", "pinch_zoom(", "pinch_reset_map()", "hotkey(",
        # Vision & Screen
        "find_and_click(", "click_template(", "click_text(",
        "wait_for_pixel(", "wait_for_pixel_disappear(",
        "screenshot(", "dismiss_modals()",
        # Village Routines
        "dump_walls_batch(", "boost_apprentice(", "boost_apprentice_builder(",
        "clear_obstacles()", "collect_loot_cart()", "collect_loot_cart_and_treasury()",
        "clock_tower_boost()", "activate_clock_tower_boost()",
        # Lifecycle & Window
        "switch_account(", "reload_game()", "focus_bluestacks()", "clipboard_paste(",
        # Alerts & Logging
        "beep(", "telegram(", "telegram_alert(", "telegram_notify(",
        "telegram_snapshot(", "telegram_send_snapshot(", "log(",
        # State & Memory
        "set_var(", "get_var(",
        # Triggers & Condition Query Functions
        "pixel_matches(", "pixel_disappeared(", "template_on_screen(",
        "screen_is_frozen(", "window_is_focused()", "window_is_focused(",
        "cost_is_affordable()", "cost_is_affordable(",
        "text_on_screen(", "raid_loot_available(",
        "is_dead_base()", "is_dead_base(",
        "village_under_shield()", "village_under_shield(",
        # Builtins & Safe Math
        "range(", "len(", "int(", "float(", "bool(", "str(", "min(", "max(", "abs(", "round(", "sum(",
    ] +
    ["if", "elif", "else", "and", "or", "not", "True", "False", "None", "in", "is", "return", "for", "while", "break", "continue", "pass", "def"]
)))

logger = logging.getLogger("FreshBrain.UI")

# Dark theme palette
BG_DARK = "#12151c"
BG_CARD = "#1b202b"
BG_INPUT = "#242b38"
FG_TEXT = "#e6edf3"
FG_MUTED = "#8b949e"
ACCENT_CYAN = "#38bdf8"
ACCENT_GREEN = "#22c55e"
ACCENT_AMBER = "#f59e0b"
ACCENT_RED = "#ef4444"
ACCENT_PURPLE = "#a855f7"


class FreshBrainUI:
    """Tkinter Dashboard & Control Center for FreshBrainEngine."""

    def __init__(self, engine: Optional[FreshBrainEngine] = None):
        self.engine = engine or FreshBrainEngine()
        self.root = tk.Tk()
        self.root.title("Fresh Brain — 24/7 Single-Account Autonomous Village Manager")
        self.root.geometry("1180x780")
        self.root.minsize(1020, 680)
        self.root.configure(bg=BG_DARK)

        self._configure_styles()
        self._build_header()
        self._editing_step_id: Optional[int] = None
        self._build_tabs()

        # Subscribe to engine logs & sequencer step events
        self.engine.add_log_listener(self._on_engine_log)
        if hasattr(self.engine, "brain_sequencer"):
            self.engine.brain_sequencer.add_step_listener(self._on_sequencer_step_event)
        self._load_initial_logs()

        # Sync UI every 1000ms directly with OS Clock & Engine status
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._refresh_ui()

    def _configure_styles(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure(".", background=BG_DARK, foreground=FG_TEXT, font=("Segoe UI", 9))
        style.configure("TFrame", background=BG_DARK)
        style.configure("Card.TFrame", background=BG_CARD)
        style.configure("TLabel", background=BG_DARK, foreground=FG_TEXT)
        style.configure("Card.TLabel", background=BG_CARD, foreground=FG_TEXT)
        style.configure("Muted.TLabel", background=BG_CARD, foreground=FG_MUTED, font=("Segoe UI", 8))
        style.configure("TLabelframe", background=BG_CARD, foreground=ACCENT_CYAN, bordercolor="#2d3545")
        style.configure("TLabelframe.Label", background=BG_CARD, foreground=ACCENT_CYAN, font=("Segoe UI", 9, "bold"))
        style.configure("TCheckbutton", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 9))
        style.map("TCheckbutton", background=[("active", BG_CARD)])
        style.configure("TNotebook", background=BG_DARK, borderwidth=0)
        style.configure("TNotebook.Tab", background=BG_CARD, foreground=FG_MUTED, padding=[14, 7], font=("Segoe UI", 9, "bold"))
        style.map("TNotebook.Tab", background=[("selected", "#273043")], foreground=[("selected", ACCENT_CYAN)])
        style.configure("Treeview", background="#151922", foreground=FG_TEXT, fieldbackground="#151922", rowheight=24)
        style.configure("Treeview.Heading", background="#222938", foreground=ACCENT_CYAN, font=("Segoe UI", 9, "bold"))
        style.map("Treeview", background=[("selected", "#2a3b55")])

        # Crisp High-Contrast Combobox Configuration
        style.configure(
            "TCombobox",
            background=BG_INPUT,
            foreground="#ffffff",
            fieldbackground=BG_INPUT,
            darkcolor=BG_INPUT,
            lightcolor=BG_INPUT,
            arrowcolor=ACCENT_CYAN,
            bordercolor="#3b465c",
            insertcolor="#ffffff",
            padding=3,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_INPUT), ("focus", "#1e293b"), ("!disabled", BG_INPUT)],
            foreground=[("readonly", "#ffffff"), ("focus", "#ffffff"), ("!disabled", "#ffffff")],
            background=[("readonly", BG_CARD), ("!disabled", BG_CARD)],
            selectbackground=[("readonly", "#0284c7"), ("!disabled", "#0284c7")],
            selectforeground=[("readonly", "#ffffff"), ("!disabled", "#ffffff")],
            bordercolor=[("focus", ACCENT_CYAN), ("!disabled", "#3b465c")],
        )

        # Drop-down Listbox popup theme
        self.root.option_add("*TCombobox*Listbox.background", BG_CARD)
        self.root.option_add("*TCombobox*Listbox.foreground", "#ffffff")
        self.root.option_add("*TCombobox*Listbox.selectBackground", "#0284c7")
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        self.root.option_add("*TCombobox*Listbox.font", ("Segoe UI", 9))

    # ── Top Header Bar ─────────────────────────────────────────────────

    def _build_header(self):
        hdr = tk.Frame(self.root, bg="#0d1016", padx=14, pady=10)
        hdr.pack(fill="x")

        left = tk.Frame(hdr, bg="#0d1016")
        left.pack(side="left", fill="y")
        tk.Label(
            left, text="🧠 FRESH BRAIN — 24/7 SINGLE ACCOUNT",
            bg="#0d1016", fg=ACCENT_CYAN, font=("Segoe UI", 13, "bold")
        ).pack(anchor="w")
        self.lbl_status_line = tk.Label(
            left, text="Status: Ready", bg="#0d1016", fg=FG_MUTED, font=("Segoe UI", 9)
        )
        self.lbl_status_line.pack(anchor="w")

        # Center: Independent OS Real-Time Clock Display
        mid = tk.Frame(hdr, bg="#161b26", padx=14, pady=6, highlightbackground="#2c3547", highlightthickness=1)
        mid.pack(side="left", padx=24)
        tk.Label(
            mid, text="INDEPENDENT COMPUTER OS CLOCK (REAL TIME)",
            bg="#161b26", fg=FG_MUTED, font=("Segoe UI", 7, "bold")
        ).pack()
        self.lbl_os_clock = tk.Label(
            mid, text="---- -- -- --:--:--",
            bg="#161b26", fg=ACCENT_GREEN, font=("Consolas", 13, "bold")
        )
        self.lbl_os_clock.pack()

        # Right: Start / Pause / Stop / Live Mode Controls
        right = tk.Frame(hdr, bg="#0d1016")
        right.pack(side="right")

        self.var_live_mode = tk.BooleanVar(value=self.engine.config.live_mode)
        self.chk_live = tk.Checkbutton(
            right, text="LIVE BlueStacks", variable=self.var_live_mode,
            command=self._on_toggle_live,
            bg="#0d1016", fg=ACCENT_AMBER, selectcolor="#1f2937",
            activebackground="#0d1016", activeforeground=ACCENT_AMBER,
            font=("Segoe UI", 9, "bold")
        )
        self.chk_live.pack(side="left", padx=(0, 10))

        self.btn_start = tk.Button(
            right, text="▶ Start 24/7", command=self._on_start,
            bg="#16a34a", fg="white", font=("Segoe UI", 9, "bold"),
            relief="flat", padx=12, pady=5, cursor="hand2"
        )
        self.btn_start.pack(side="left", padx=3)

        self.btn_pause = tk.Button(
            right, text="⏸ Pause", command=self._on_pause_resume,
            bg="#d97706", fg="white", font=("Segoe UI", 9, "bold"),
            relief="flat", padx=10, pady=5, cursor="hand2"
        )
        self.btn_pause.pack(side="left", padx=3)

        self.btn_stop = tk.Button(
            right, text="⏹ Stop", command=self._on_stop,
            bg="#dc2626", fg="white", font=("Segoe UI", 9, "bold"),
            relief="flat", padx=10, pady=5, cursor="hand2"
        )
        self.btn_stop.pack(side="left", padx=3)

    # ── Main Notebook Tabs ─────────────────────────────────────────────

    def _build_tabs(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=(4, 10))

        self.tab_overview = ttk.Frame(self.notebook)
        self.tab_priority = ttk.Frame(self.notebook)
        self.tab_schedule = ttk.Frame(self.notebook)
        self.tab_raw = ttk.Frame(self.notebook)
        self.tab_flow = ttk.Frame(self.notebook)
        self.tab_abilities_config = ttk.Frame(self.notebook)
        self.tab_brain_builder = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_overview, text="⚡ Control Center & OS Timers")
        self.notebook.add(self.tab_priority, text="🎯 Upgrade Priority List")
        self.notebook.add(self.tab_schedule, text="⏰ Dumping Schedule (OS Clock)")
        self.notebook.add(self.tab_raw, text="📊 Village Raw Data Inspector")
        self.notebook.add(self.tab_flow, text="🗺️ Abilities Flow Map & Logs")
        self.notebook.add(self.tab_abilities_config, text="⚙️ Choose Ability Sequences")
        self.notebook.add(self.tab_brain_builder, text="🧠 Brain Sequencer & Builder")

        self._build_overview_tab()
        self._build_priority_tab()
        self._build_schedule_tab()
        self._build_raw_data_tab()
        self._build_flow_map_tab()
        self._build_abilities_config_tab()
        self._build_brain_builder_tab()

    # ── TAB 1: Overview, Toggles & Live OS Clock Timers ────────────────

    def _build_overview_tab(self):
        # Row 1: Metric Cards
        cards_row = tk.Frame(self.tab_overview, bg=BG_DARK)
        cards_row.pack(fill="x", padx=8, pady=(8, 6))

        def make_card(parent, title, accent):
            f = tk.Frame(parent, bg=BG_CARD, padx=12, pady=8, highlightbackground="#2d3545", highlightthickness=1)
            f.pack(side="left", fill="both", expand=True, padx=4)
            tk.Label(f, text=title, bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
            val_lbl = tk.Label(f, text="--", bg=BG_CARD, fg=accent, font=("Segoe UI", 14, "bold"))
            val_lbl.pack(anchor="w", pady=(2, 0))
            sub_lbl = tk.Label(f, text="", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8))
            sub_lbl.pack(anchor="w")
            return val_lbl, sub_lbl

        self.card_state_val, self.card_state_sub = make_card(cards_row, "FLOW MAP STATE", ACCENT_CYAN)
        self.card_builders_val, self.card_builders_sub = make_card(cards_row, "HOME BUILDERS", ACCENT_GREEN)
        self.card_lab_val, self.card_lab_sub = make_card(cards_row, "LAB & PET HOUSE", ACCENT_PURPLE)
        self.card_storage_val, self.card_storage_sub = make_card(cards_row, "STORAGE FULL GUARD", ACCENT_AMBER)
        self.card_next_val, self.card_next_sub = make_card(cards_row, "NEXT OS CLOCK PING", ACCENT_CYAN)

        # Row 2: Two Columns (Left = Live Toggles, Right = On-Demand Abilities)
        mid_row = tk.Frame(self.tab_overview, bg=BG_DARK)
        mid_row.pack(fill="x", padx=8, pady=4)

        # Left Panel: Smart Toggles
        toggles_lf = ttk.LabelFrame(mid_row, text="🎛️ 24/7 Management Toggles (Single Account)", padding=10)
        toggles_lf.pack(side="left", fill="both", expand=True, padx=(4, 6))

        self.var_keep_free = tk.BooleanVar(value=self.engine.config.keep_free_builder)
        ttk.Checkbutton(
            toggles_lf,
            text="🛡️ Keep 1 Free Builder (ON = leave 1 builder idle/not working | OFF = all builders work 24/7)",
            variable=self.var_keep_free,
            command=lambda: self.engine.set_keep_free_builder(self.var_keep_free.get()),
        ).pack(anchor="w", pady=3)

        self.var_dump_toggle = tk.BooleanVar(value=self.engine.config.dumping_farming_toggle)
        ttk.Checkbutton(
            toggles_lf,
            text="🧱 Continuous Dumping Farming Toggle (ON = run dumping farming when idle | OFF = scheduled / on-demand only)",
            variable=self.var_dump_toggle,
            command=lambda: self.engine.set_dumping_farming_toggle(self.var_dump_toggle.get()),
        ).pack(anchor="w", pady=3)

        self.var_always_refill = tk.BooleanVar(value=self.engine.config.always_refill_before_idle)
        ttk.Checkbutton(
            toggles_lf,
            text="💰 Always Full Resources Guarantee (Run no-dump full-capacity farming after every upgrade & before idle)",
            variable=self.var_always_refill,
            command=lambda: self.engine.set_always_refill(self.var_always_refill.get()),
        ).pack(anchor="w", pady=3)

        sub_tog = tk.Frame(toggles_lf, bg=BG_CARD)
        sub_tog.pack(fill="x", pady=(6, 0))
        self.var_up_bldg = tk.BooleanVar(value=self.engine.config.enable_building_upgrades)
        self.var_up_troop = tk.BooleanVar(value=self.engine.config.enable_troop_upgrades)
        self.var_up_pet = tk.BooleanVar(value=self.engine.config.enable_pet_upgrades)

        def _sync_sub_toggles():
            self.engine.config.enable_building_upgrades = self.var_up_bldg.get()
            self.engine.config.enable_troop_upgrades = self.var_up_troop.get()
            self.engine.config.enable_pet_upgrades = self.var_up_pet.get()
            self.engine.save_config()

        ttk.Checkbutton(sub_tog, text="🔨 Auto Buildings", variable=self.var_up_bldg, command=_sync_sub_toggles).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(sub_tog, text="🧪 Auto Lab Troops", variable=self.var_up_troop, command=_sync_sub_toggles).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(sub_tog, text="🐾 Auto Hero Pets", variable=self.var_up_pet, command=_sync_sub_toggles).pack(side="left")

        # Right Panel: On-Demand Ability Triggers
        demand_lf = ttk.LabelFrame(mid_row, text="⚡ On-Demand Ability Controls (Flow Map)", padding=10)
        demand_lf.pack(side="right", fill="both", expand=True, padx=(6, 4))

        r1 = tk.Frame(demand_lf, bg=BG_CARD)
        r1.pack(fill="x", pady=2)
        self._make_action_btn(r1, "👁️ Scan Raw Data", "#0284c7", self.engine.trigger_scan_now)
        self._make_action_btn(r1, "💰 Refill Storages", "#16a34a", self.engine.trigger_refill_resources_now)
        self._make_action_btn(r1, "🧱 Dumping Farming", "#ea580c", self.engine.trigger_dumping_farming_now)

        r2 = tk.Frame(demand_lf, bg=BG_CARD)
        r2.pack(fill="x", pady=2)
        self._make_action_btn(r2, "🔨 Upgrade Building", "#7c3aed", lambda: self.engine.trigger_upgrade_now("building"))
        self._make_action_btn(r2, "🧪 Upgrade Troop", "#6d28d9", lambda: self.engine.trigger_upgrade_now("troop"))
        self._make_action_btn(r2, "🐾 Upgrade Pet", "#5b21b6", lambda: self.engine.trigger_upgrade_now("pet"))

        r3 = tk.Frame(demand_lf, bg=BG_CARD)
        r3.pack(fill="x", pady=2)
        self._make_action_btn(r3, "🧱 Wall Dump Only", "#b45309", self.engine.trigger_wall_dump_only_now)
        self._make_action_btn(r3, "⚒️ BB 2-Star Fill", "#334155", lambda: self.engine.trigger_bb_farm_now("fill"))
        self._make_action_btn(r3, "⚒️ BB Full Match", "#334155", lambda: self.engine.trigger_bb_farm_now("full"))

        r4 = tk.Frame(demand_lf, bg=BG_CARD)
        r4.pack(fill="x", pady=2)
        self._make_action_btn(r4, "🔄 Error Reload Game", "#991b1b", self.engine.trigger_recovery_now)

        # Row 3: Live Independent OS Clock Timers Table
        timers_lf = ttk.LabelFrame(self.tab_overview, text="🕒 Live Independent OS Clock Upgrade Timers (Real Computer Time)", padding=8)
        timers_lf.pack(fill="both", expand=True, padx=12, pady=(4, 8))

        cols = ("category", "name", "levels", "complete_at", "countdown", "status")
        self.tree_timers = ttk.Treeview(timers_lf, columns=cols, show="headings", height=9)
        self.tree_timers.heading("category", text="Slot Type")
        self.tree_timers.heading("name", text="Upgrading Building / Hero / Troop / Pet")
        self.tree_timers.heading("levels", text="Level")
        self.tree_timers.heading("complete_at", text="Exact OS Completion Clock")
        self.tree_timers.heading("countdown", text="Live Countdown (vs OS Now)")
        self.tree_timers.heading("status", text="Status")

        self.tree_timers.column("category", width=100, anchor="center")
        self.tree_timers.column("name", width=260, anchor="w")
        self.tree_timers.column("levels", width=110, anchor="center")
        self.tree_timers.column("complete_at", width=180, anchor="center")
        self.tree_timers.column("countdown", width=160, anchor="center")
        self.tree_timers.column("status", width=130, anchor="center")

        sb = ttk.Scrollbar(timers_lf, orient="vertical", command=self.tree_timers.yview)
        self.tree_timers.configure(yscrollcommand=sb.set)
        self.tree_timers.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def _make_action_btn(self, parent, text, bg, cmd):
        tk.Button(
            parent, text=text, command=cmd,
            bg=bg, fg="white", font=("Segoe UI", 8, "bold"),
            relief="flat", padx=8, pady=5, cursor="hand2"
        ).pack(side="left", fill="x", expand=True, padx=2)

    # ── TAB 2: Upgrade Priority List Editor (config/user_priority.json) ──

    def _load_active_slot_str(self) -> str:
        active_file = os.path.join("config", "active_account.json")
        if os.path.isfile(active_file):
            try:
                with open(active_file, "r", encoding="utf-8") as f:
                    d = json.load(f)
                    slot = int(d.get("slot", d.get("active_slot", d.get("slot_index", 1))))
                    if 1 <= slot <= 5:
                        return str(slot)
            except Exception:
                pass
        return "1"

    def _save_active_slot_str(self, slot_str: str):
        active_file = os.path.join("config", "active_account.json")
        try:
            os.makedirs(os.path.dirname(active_file), exist_ok=True)
            data = {}
            if os.path.isfile(active_file):
                with open(active_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
            s_num = int(slot_str)
            data["slot"] = s_num
            data["active_slot"] = s_num
            data["slot_index"] = s_num
            # Sync name, tag, and TH from user_priority if available
            pm_acc = self.pm.data.get("accounts", {}).get(str(s_num), {})
            if pm_acc:
                data["name"] = pm_acc.get("name", f"Slot {s_num}")
                data["tag"] = pm_acc.get("tag", "")
                data["th"] = pm_acc.get("th", 17)
            with open(active_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception as ex:
            logger.debug(f"Could not save active_account.json: {ex}")

    def _load_coc_catalog_by_category(self) -> Dict[str, List[str]]:
        """Loads sorted CoC item names per priority category from coc_game_data.json."""
        catalog: Dict[str, List[str]] = {"buildings": [], "troops": [], "pets": []}
        if not os.path.isfile("coc_game_data.json"):
            return catalog
        try:
            with open("coc_game_data.json", "r", encoding="utf-8") as f:
                db = json.load(f)
            b_set, t_set, p_set = set(), set(), set()
            for ent in db.get("by_id", {}).values():
                name = str(ent.get("name", "")).strip()
                cat = str(ent.get("category", "")).lower()
                if not name or name.lower() == "wall":
                    continue
                if cat in ("troop", "spell", "siege"):
                    t_set.add(name)
                elif cat == "pet":
                    p_set.add(name)
                elif cat in ("defense", "resource", "army", "trap", "hero", "building", "other"):
                    b_set.add(name)
            catalog["buildings"] = sorted(b_set)
            catalog["troops"] = sorted(t_set)
            catalog["pets"] = sorted(p_set)
        except Exception as ex:
            logger.debug(f"Catalog load notice: {ex}")
        return catalog

    def _build_priority_tab(self):
        from brain.priority_manager import PriorityManager
        self.priority_mgr = PriorityManager()
        self._coc_catalog = self._load_coc_catalog_by_category()

        # Info Banner + Slot & Category Selectors
        top = tk.Frame(self.tab_priority, bg=BG_CARD, padx=12, pady=10, highlightbackground="#2d3545", highlightthickness=1)
        top.pack(fill="x", padx=12, pady=(10, 6))

        tk.Label(
            top,
            text="🎯 Upgrade Priority List Editor (Synced live with config/user_priority.json)",
            bg=BG_CARD, fg=ACCENT_CYAN, font=("Segoe UI", 10, "bold")
        ).pack(anchor="w")
        tk.Label(
            top,
            text="Leave a category empty to let the game/brain upgrade freely without strict priority, OR add items below to enforce exact order.",
            bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)
        ).pack(anchor="w", pady=(2, 6))

        sel_row = tk.Frame(top, bg=BG_CARD)
        sel_row.pack(fill="x")

        tk.Label(sel_row, text="Account Slot:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(side="left")
        self.var_pri_slot = tk.StringVar(value=self._load_active_slot_str())
        slot_cb = ttk.Combobox(sel_row, textvariable=self.var_pri_slot, values=["1", "2", "3", "4", "5"], state="readonly", width=5)
        slot_cb.pack(side="left", padx=(4, 16))
        slot_cb.bind("<<ComboboxSelected>>", lambda e: self._on_priority_slot_changed())

        tk.Label(sel_row, text="Category:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(side="left")
        self.var_pri_cat = tk.StringVar(value="buildings")
        for cat_key, cat_lbl in [("buildings", "🔨 Buildings & Heroes"), ("troops", "🧪 Lab Troops & Spells"), ("pets", "🐾 Hero Pets")]:
            rb = tk.Radiobutton(
                sel_row, text=cat_lbl, variable=self.var_pri_cat, value=cat_key,
                command=self._on_priority_cat_changed,
                bg=BG_CARD, fg=FG_TEXT, selectcolor="#1f2937",
                activebackground=BG_CARD, activeforeground=ACCENT_CYAN,
                font=("Segoe UI", 9, "bold"), cursor="hand2"
            )
            rb.pack(side="left", padx=6)

        tk.Button(
            sel_row, text="🔄 Reload from Disk", command=self._on_reload_priority,
            bg="#334155", fg="white", font=("Segoe UI", 8, "bold"),
            relief="flat", padx=10, pady=4, cursor="hand2"
        ).pack(side="right")

        # Add Item Form
        add_lf = ttk.LabelFrame(self.tab_priority, text="➕ Add Upgrade Target to Priority Queue", padding=10)
        add_lf.pack(fill="x", padx=12, pady=4)

        af = tk.Frame(add_lf, bg=BG_CARD)
        af.pack(fill="x")

        tk.Label(af, text="Item Name:", bg=BG_CARD, fg=FG_TEXT).pack(side="left")
        self.var_pri_item = tk.StringVar()
        self.cb_pri_item = ttk.Combobox(af, textvariable=self.var_pri_item, width=30)
        self.cb_pri_item.pack(side="left", padx=(4, 14))

        tk.Label(af, text="Target Level:", bg=BG_CARD, fg=FG_TEXT).pack(side="left")
        self.ent_pri_lvl = tk.Entry(af, bg=BG_INPUT, fg=FG_TEXT, insertbackground="white", width=7)
        self.ent_pri_lvl.insert(0, "10")
        self.ent_pri_lvl.pack(side="left", padx=(4, 14))

        tk.Button(
            af, text="➕ Add to Queue", command=self._on_add_priority_item,
            bg="#16a34a", fg="white", font=("Segoe UI", 9, "bold"),
            relief="flat", padx=12, pady=4, cursor="hand2"
        ).pack(side="left")

        # Queue TreeView + Order / Edit Controls
        q_lf = ttk.LabelFrame(self.tab_priority, text="📋 Current Priority Queue (Top Item Upgrades First)", padding=8)
        q_lf.pack(fill="both", expand=True, padx=12, pady=(4, 10))

        cols = ("order", "name", "target_lvl", "status")
        self.tree_priority = ttk.Treeview(q_lf, columns=cols, show="headings", height=11)
        self.tree_priority.heading("order", text="#")
        self.tree_priority.heading("name", text="Building / Hero / Troop / Pet")
        self.tree_priority.heading("target_lvl", text="Target Level")
        self.tree_priority.heading("status", text="Status")

        self.tree_priority.column("order", width=55, anchor="center")
        self.tree_priority.column("name", width=320, anchor="w")
        self.tree_priority.column("target_lvl", width=130, anchor="center")
        self.tree_priority.column("status", width=160, anchor="center")

        sb_p = ttk.Scrollbar(q_lf, orient="vertical", command=self.tree_priority.yview)
        self.tree_priority.configure(yscrollcommand=sb_p.set)
        self.tree_priority.pack(side="left", fill="both", expand=True)
        sb_p.pack(side="right", fill="y")

        # Bottom Controls Bar
        ctrl = tk.Frame(self.tab_priority, bg=BG_DARK)
        ctrl.pack(fill="x", padx=12, pady=(0, 10))

        tk.Button(
            ctrl, text="⬆️ Move Up", command=lambda: self._on_move_priority(-1),
            bg="#0284c7", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=5, cursor="hand2"
        ).pack(side="left", padx=3)
        tk.Button(
            ctrl, text="⬇️ Move Down", command=lambda: self._on_move_priority(1),
            bg="#0284c7", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=5, cursor="hand2"
        ).pack(side="left", padx=3)
        tk.Button(
            ctrl, text="✏️ Edit Target Level", command=self._on_edit_priority_level,
            bg="#7c3aed", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=5, cursor="hand2"
        ).pack(side="left", padx=3)
        tk.Button(
            ctrl, text="🗑️ Remove Selected", command=self._on_remove_priority_item,
            bg="#dc2626", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=5, cursor="hand2"
        ).pack(side="left", padx=3)
        tk.Button(
            ctrl, text="🧹 Clear Completed", command=self._on_clear_completed_priority,
            bg="#475569", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=5, cursor="hand2"
        ).pack(side="left", padx=3)
        tk.Button(
            ctrl, text="🧹 Clear All (No Priority)", command=self._on_clear_all_priority,
            bg="#991b1b", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=5, cursor="hand2"
        ).pack(side="right", padx=3)

        self._on_priority_cat_changed()

    def _on_priority_slot_changed(self):
        self._save_active_slot_str(self.var_pri_slot.get())
        self._refresh_priority_tree()

    def _on_priority_cat_changed(self):
        cat = self.var_pri_cat.get()
        names = self._coc_catalog.get(cat, [])
        self.cb_pri_item["values"] = names
        if names and self.var_pri_item.get() not in names:
            self.var_pri_item.set(names[0])
        self._refresh_priority_tree()

    def _on_reload_priority(self):
        self.priority_mgr.load()
        snap = getattr(self.engine, "latest_snapshot", None)
        if snap:
            self.priority_mgr.clean_maxed_priorities(self.var_pri_slot.get(), snap)
        self._refresh_priority_tree()

    def _refresh_priority_tree(self):
        for iid in self.tree_priority.get_children():
            self.tree_priority.delete(iid)
        slot = self.var_pri_slot.get()
        cat = self.var_pri_cat.get()

        snap = getattr(self.engine, "latest_snapshot", None)
        if snap:
            self.priority_mgr.clean_maxed_priorities(slot, snap)

        queue_items = self.priority_mgr.get_account_queue(slot, cat)
        for idx, item in enumerate(queue_items):
            st = str(item.get("status", "pending")).lower()
            st_disp = "✅ Completed" if st == "completed" or item.get("completed") else "⏳ Pending"
            self.tree_priority.insert(
                "", "end", iid=str(idx),
                values=(f"#{idx + 1}", item.get("name", "?"), f"Lvl {item.get('target_level', '?')}", st_disp)
            )

    def _on_add_priority_item(self):
        name = self.var_pri_item.get().strip()
        if not name:
            messagebox.showwarning("Missing Name", "Please select or enter an item name.", parent=self.root)
            return
        try:
            lvl = int(self.ent_pri_lvl.get().strip())
            if lvl < 1:
                raise ValueError("Target level must be >= 1")
        except ValueError as ex:
            messagebox.showerror("Invalid Level", f"Please enter a valid positive number:\n{ex}", parent=self.root)
            return
        slot = self.var_pri_slot.get()
        cat = self.var_pri_cat.get()

        snap = getattr(self.engine, "latest_snapshot", None)
        if snap:
            status = self.priority_mgr.get_item_rd_status(name, cat, snap)
            if status.get("is_maxed"):
                curr = status.get("current_lvl", "?")
                max_lvl = status.get("max_allowed", "?")
                hall_label = "Town Hall" if cat == "buildings" else ("Laboratory" if cat == "troops" else "Pet House")
                messagebox.showinfo(
                    "Already Maxed",
                    f"'{name}' is already at max level (Lvl {curr} / Max {max_lvl}) for your current {hall_label}!\n\n"
                    f"It cannot be upgraded further until your {hall_label} is upgraded.",
                    parent=self.root
                )
                return

        self.priority_mgr.add_item(slot, cat, name, lvl)
        self._save_active_slot_str(slot)
        self.engine._log(f"🎯 Priority Added [Slot {slot} / {cat}]: {name} ➔ Lvl {lvl}")
        self._refresh_priority_tree()

    def _on_move_priority(self, delta: int):
        sel = self.tree_priority.selection()
        if not sel:
            return
        idx = int(sel[0])
        target = idx + delta
        slot = self.var_pri_slot.get()
        cat = self.var_pri_cat.get()
        if self.priority_mgr.move_item(slot, cat, idx, target):
            self._refresh_priority_tree()
            try:
                self.tree_priority.selection_set(str(target))
            except Exception:
                pass

    def _on_edit_priority_level(self):
        sel = self.tree_priority.selection()
        if not sel:
            return
        idx = int(sel[0])
        slot = self.var_pri_slot.get()
        cat = self.var_pri_cat.get()
        q = self.priority_mgr.get_account_queue(slot, cat)
        if not (0 <= idx < len(q)):
            return
        cur = q[idx]
        new_lvl = simpledialog.askinteger(
            "Edit Target Level",
            f"Enter new target level for {cur.get('name', 'Item')}:",
            initialvalue=int(cur.get("target_level", 1)),
            minvalue=1, maxvalue=100,
            parent=self.root
        )
        if new_lvl is not None:
            self.priority_mgr.update_item_target_level(slot, cat, idx, new_lvl)
            self.engine._log(f"✏️ Priority Updated [Slot {slot} / {cat}]: {cur.get('name')} ➔ Lvl {new_lvl}")
            self._refresh_priority_tree()

    def _on_remove_priority_item(self):
        sel = self.tree_priority.selection()
        if not sel:
            return
        idx = int(sel[0])
        slot = self.var_pri_slot.get()
        cat = self.var_pri_cat.get()
        self.priority_mgr.remove_item(slot, cat, idx)
        self._refresh_priority_tree()

    def _on_clear_completed_priority(self):
        slot = self.var_pri_slot.get()
        cat = self.var_pri_cat.get()
        q = self.priority_mgr.get_account_queue(slot, cat)
        for idx in reversed(range(len(q))):
            if str(q[idx].get("status", "")).lower() == "completed" or q[idx].get("completed"):
                self.priority_mgr.remove_item(slot, cat, idx)
        self._refresh_priority_tree()

    def _on_clear_all_priority(self):
        slot = self.var_pri_slot.get()
        cat = self.var_pri_cat.get()
        if not messagebox.askyesno("Clear Priority List", f"Clear all '{cat}' priority items for Slot {slot}?", parent=self.root):
            return
        q = self.priority_mgr.get_account_queue(slot, cat)
        for idx in reversed(range(len(q))):
            self.priority_mgr.remove_item(slot, cat, idx)
        self.engine._log(f"🧹 Cleared all '{cat}' priority items for Slot {slot}.")
        self._refresh_priority_tree()

    # ── Direct Raw Inspector ➔ Priority List Selection ──────────────────

    def _add_raw_item_to_priority(self, tree_source: str, tree: ttk.Treeview, ask_custom_lvl: bool = False):
        """Adds or updates an item in config/user_priority.json directly from the Village Raw Inspector table."""
        sel = tree.selection()
        if not sel:
            messagebox.showwarning("No Selection", "Please click to select an item from the table first.", parent=self.root)
            return
        vals = tree.item(sel[0], "values")
        if not vals or len(vals) < 4:
            return

        if tree_source == "buildings":
            name = str(vals[1]).strip()
            lvl = int(vals[3]) if str(vals[3]).isdigit() else 1
            max_lvl = int(vals[4]) if str(vals[4]).isdigit() else 0
            cat = "buildings"
            hall = "Town Hall"
        elif tree_source == "misc":
            cat_type = str(vals[0]).strip().lower()
            if "trap" not in cat_type:
                messagebox.showinfo(
                    "Not a Home Village Building/Trap",
                    f"'{vals[1]}' is categorized as {vals[0]}.\n\nOnly home village buildings, defenses, heroes, and traps can be added to the builder priority queue.",
                    parent=self.root
                )
                return
            name = str(vals[1]).strip()
            lvl = int(vals[3]) if str(vals[3]).isdigit() else 1
            max_lvl = int(vals[4]) if str(vals[4]).isdigit() else 0
            cat = "buildings"
            hall = "Town Hall"
        elif tree_source == "troops":
            name = str(vals[1]).strip()
            lvl = int(vals[2]) if str(vals[2]).isdigit() else 1
            max_lvl = int(vals[3]) if str(vals[3]).isdigit() else 0
            cat = "troops"
            hall = "Laboratory"
        elif tree_source == "heroes_pets":
            grp = str(vals[0]).strip().lower()
            name = str(vals[1]).strip()
            lvl = int(vals[2]) if str(vals[2]).isdigit() else 1
            max_lvl = int(vals[3]) if str(vals[3]).isdigit() else 0
            if grp == "hero":
                cat = "buildings"
                hall = "Town Hall"
            else:
                cat = "pets"
                hall = "Pet House"
        else:
            return

        if max_lvl > 0 and lvl >= max_lvl:
            messagebox.showinfo(
                "Already Maxed",
                f"'{name}' is already at max level (Lvl {lvl} / Max {max_lvl}) for your current {hall}!\n\n"
                f"It cannot be upgraded further until your {hall} is upgraded.",
                parent=self.root
            )
            return

        if max_lvl <= 0:
            messagebox.showwarning(
                "Unavailable",
                f"'{name}' has no available upgrades recorded at your current {hall} level.",
                parent=self.root
            )
            return

        target_lvl = max_lvl
        if ask_custom_lvl:
            new_val = simpledialog.askinteger(
                "Set Target Level",
                f"Enter target level for '{name}' (Current: Lvl {lvl}, Max for {hall}: Lvl {max_lvl}):",
                initialvalue=max_lvl,
                minvalue=lvl + 1,
                maxvalue=max_lvl,
                parent=self.root
            )
            if new_val is None:
                return
            target_lvl = new_val

        slot = self.var_pri_slot.get() if hasattr(self, "var_pri_slot") else str(getattr(self.engine.config, "active_account_slot", 1) or 1)

        # Check if already in queue
        q = self.priority_mgr.get_account_queue(slot, cat)
        existing_idx = None
        for i, it in enumerate(q):
            if it.get("name", "").strip().lower() == name.lower():
                existing_idx = i
                break

        if existing_idx is not None:
            self.priority_mgr.update_item_target_level(slot, cat, existing_idx, target_lvl)
            msg = f"Updated '{name}' in Slot {slot} [{cat}] priority queue to target Lvl {target_lvl}."
        else:
            self.priority_mgr.add_item(slot, cat, name, target_lvl)
            msg = f"Added '{name}' ➔ target Lvl {target_lvl} (Max for {hall}) to Slot {slot} [{cat}] priority queue."

        self._save_active_slot_str(slot)
        self.engine._log(f"🎯 [Priority Selection] {msg}")
        self._refresh_priority_tree()

        # Switch to the priority tab's category so it is immediately visible
        if hasattr(self, "var_pri_cat"):
            self.var_pri_cat.set(cat)
            self._on_priority_cat_changed()

        messagebox.showinfo(
            "Priority Added",
            f"✅ {msg}\n\n"
            f"• Name: {name}\n"
            f"• Current Level: Lvl {lvl}\n"
            f"• Target Level: Lvl {target_lvl} (Max for {hall})\n"
            f"• Queue: {cat.title()}\n"
            f"• Account: Slot {slot}",
            parent=self.root
        )

    def _on_raw_item_selected(self, tree_source: str, tree: ttk.Treeview):
        """Called when user single-clicks any item in Raw Inspector: auto-populates Priority Tab form!"""
        sel = tree.selection()
        if not sel:
            return
        vals = tree.item(sel[0], "values")
        if not vals or len(vals) < 4:
            return
        if tree_source == "buildings":
            name = str(vals[1]).strip()
            max_lvl = int(vals[4]) if len(vals) > 4 and str(vals[4]).isdigit() else 0
            cat = "buildings"
        elif tree_source == "misc":
            cat_type = str(vals[0]).strip().lower()
            if "trap" not in cat_type:
                return
            name = str(vals[1]).strip()
            max_lvl = int(vals[4]) if len(vals) > 4 and str(vals[4]).isdigit() else 0
            cat = "buildings"
        elif tree_source == "troops":
            name = str(vals[1]).strip()
            max_lvl = int(vals[3]) if len(vals) > 3 and str(vals[3]).isdigit() else 0
            cat = "troops"
        elif tree_source == "heroes_pets":
            grp = str(vals[0]).strip().lower()
            name = str(vals[1]).strip()
            max_lvl = int(vals[3]) if len(vals) > 3 and str(vals[3]).isdigit() else 0
            cat = "buildings" if grp == "hero" else "pets"
        else:
            return

        # Auto-fill the Priority List form
        if hasattr(self, "var_pri_cat"):
            self.var_pri_cat.set(cat)
            self._on_priority_cat_changed()
        if hasattr(self, "var_pri_item"):
            self.var_pri_item.set(name)
        if hasattr(self, "ent_pri_lvl") and max_lvl > 0:
            self.ent_pri_lvl.delete(0, "end")
            self.ent_pri_lvl.insert(0, str(max_lvl))

    def _show_raw_context_menu(self, event, tree_source: str, tree: ttk.Treeview):
        """Displays right-click context menu to quickly add an item to priority list."""
        item = tree.identify_row(event.y)
        if not item:
            return
        tree.selection_set(item)
        vals = tree.item(item, "values")
        if not vals or len(vals) < 4:
            return

        name = vals[1]
        menu = tk.Menu(self.root, tearoff=0, bg="#1e2430", fg="white", activebackground="#0284c7")
        menu.add_command(
            label=f"🎯 Add '{name}' to Priority List (Max Level)",
            command=lambda: self._add_raw_item_to_priority(tree_source, tree, ask_custom_lvl=False)
        )
        menu.add_command(
            label=f"✏️ Add '{name}' with Custom Target Level...",
            command=lambda: self._add_raw_item_to_priority(tree_source, tree, ask_custom_lvl=True)
        )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    # ── TAB 3: Dumping Farming OS Clock Scheduler ──────────────────────

    def _build_schedule_tab(self):
        # Status banner
        banner = tk.Frame(self.tab_schedule, bg=BG_CARD, padx=14, pady=10, highlightbackground="#2d3545", highlightthickness=1)
        banner.pack(fill="x", padx=12, pady=(10, 6))
        self.lbl_sched_status = tk.Label(
            banner, text="⏰ Schedule Status: Checking OS Clock...",
            bg=BG_CARD, fg=ACCENT_CYAN, font=("Segoe UI", 11, "bold")
        )
        self.lbl_sched_status.pack(anchor="w")
        self.lbl_sched_next = tk.Label(
            banner, text="Next Scheduled Window: None",
            bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)
        )
        self.lbl_sched_next.pack(anchor="w", pady=(2, 0))

        # Add Schedule Form
        form_lf = ttk.LabelFrame(self.tab_schedule, text="➕ Add New OS Clock Dumping Farming Schedule (24-Hour Computer Time)", padding=10)
        form_lf.pack(fill="x", padx=12, pady=6)

        f1 = tk.Frame(form_lf, bg=BG_CARD)
        f1.pack(fill="x", pady=3)
        tk.Label(f1, text="Label:", bg=BG_CARD, fg=FG_TEXT).pack(side="left")
        self.ent_sched_label = tk.Entry(f1, bg=BG_INPUT, fg=FG_TEXT, insertbackground="white", width=24)
        self.ent_sched_label.insert(0, "Night Wall Dump")
        self.ent_sched_label.pack(side="left", padx=(4, 14))

        tk.Label(f1, text="Start (HH:MM):", bg=BG_CARD, fg=FG_TEXT).pack(side="left")
        self.ent_sched_start = tk.Entry(f1, bg=BG_INPUT, fg=FG_TEXT, insertbackground="white", width=8)
        self.ent_sched_start.insert(0, "22:00")
        self.ent_sched_start.pack(side="left", padx=(4, 14))

        tk.Label(f1, text="End (HH:MM):", bg=BG_CARD, fg=FG_TEXT).pack(side="left")
        self.ent_sched_end = tk.Entry(f1, bg=BG_INPUT, fg=FG_TEXT, insertbackground="white", width=8)
        self.ent_sched_end.insert(0, "23:30")
        self.ent_sched_end.pack(side="left", padx=(4, 14))

        tk.Button(
            f1, text="➕ Add Schedule", command=self._on_add_schedule,
            bg="#16a34a", fg="white", font=("Segoe UI", 9, "bold"),
            relief="flat", padx=12, pady=4, cursor="hand2"
        ).pack(side="left")

        f2 = tk.Frame(form_lf, bg=BG_CARD)
        f2.pack(fill="x", pady=(4, 2))
        tk.Label(f2, text="Days:", bg=BG_CARD, fg=FG_MUTED).pack(side="left", padx=(0, 8))
        self.sched_day_vars = {}
        for day in ALL_WEEKDAYS:
            v = tk.BooleanVar(value=True)
            self.sched_day_vars[day] = v
            ttk.Checkbutton(f2, text=day, variable=v).pack(side="left", padx=4)

        # Schedule List Table
        list_lf = ttk.LabelFrame(self.tab_schedule, text="📅 Active Dumping Farming Schedules (Powered by Independent OS Clock)", padding=8)
        list_lf.pack(fill="both", expand=True, padx=12, pady=(4, 10))

        cols = ("id", "label", "window", "days", "enabled")
        self.tree_sched = ttk.Treeview(list_lf, columns=cols, show="headings", height=8)
        self.tree_sched.heading("id", text="ID")
        self.tree_sched.heading("label", text="Schedule Name")
        self.tree_sched.heading("window", text="OS Clock Window")
        self.tree_sched.heading("days", text="Active Days")
        self.tree_sched.heading("enabled", text="State")

        self.tree_sched.column("id", width=80, anchor="center")
        self.tree_sched.column("label", width=220, anchor="w")
        self.tree_sched.column("window", width=150, anchor="center")
        self.tree_sched.column("days", width=240, anchor="center")
        self.tree_sched.column("enabled", width=110, anchor="center")
        self.tree_sched.pack(fill="both", expand=True)

        btns = tk.Frame(list_lf, bg=BG_CARD)
        btns.pack(fill="x", pady=(6, 0))
        tk.Button(
            btns, text="🔄 Enable / Disable Selected", command=self._on_toggle_selected_schedule,
            bg="#0284c7", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=4, cursor="hand2"
        ).pack(side="left", padx=3)
        tk.Button(
            btns, text="🗑️ Delete Selected", command=self._on_delete_selected_schedule,
            bg="#dc2626", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=4, cursor="hand2"
        ).pack(side="left", padx=3)

        self._refresh_schedule_tree()

    # ── TAB 3: Raw Village Data Inspector ──────────────────────────────

    def _build_raw_data_tab(self):
        top = tk.Frame(self.tab_raw, bg=BG_CARD, padx=12, pady=8, highlightbackground="#2d3545", highlightthickness=1)
        top.pack(fill="x", padx=12, pady=(10, 6))
        self.lbl_raw_header = tk.Label(
            top, text="No raw village snapshot collected yet — click 'Scan Raw Data' to read live JSON.",
            bg=BG_CARD, fg=ACCENT_CYAN, font=("Segoe UI", 10, "bold")
        )
        self.lbl_raw_header.pack(side="left")
        tk.Button(
            top, text="👁️ Collect Raw Data Now", command=self.engine.trigger_scan_now,
            bg="#0284c7", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=4, cursor="hand2"
        ).pack(side="right")

        sub_nb = ttk.Notebook(self.tab_raw)
        sub_nb.pack(fill="both", expand=True, padx=12, pady=(2, 10))
        self.raw_sub_nb = sub_nb
        self._last_raw_snap: Dict[str, Any] = {}

        # Sub-tab 1: Defenses & Buildings (Defenses, Army, Resources, Core)
        t_bldgs = ttk.Frame(sub_nb)
        sub_nb.add(t_bldgs, text="🏰 Defenses & Buildings")

        bf = tk.Frame(t_bldgs, bg=BG_CARD, padx=8, pady=5)
        bf.pack(fill="x")
        tk.Label(bf, text="Filter:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 6))
        self.var_bldg_filter = tk.StringVar(value="all")
        for fval, flbl in [
            ("all", "All Buildings"),
            ("defense", "🛡️ Defenses Only"),
            ("army_res", "🏭 Army & Resources"),
            ("upgradable", "⬆️ Upgradable Only"),
        ]:
            tk.Radiobutton(
                bf, text=flbl, variable=self.var_bldg_filter, value=fval,
                command=self._refresh_buildings_tree,
                bg=BG_CARD, fg=FG_TEXT, selectcolor="#1f2937",
                activebackground=BG_CARD, activeforeground=ACCENT_CYAN,
                font=("Segoe UI", 8, "bold"), cursor="hand2"
            ).pack(side="left", padx=6)

        tk.Button(
            bf, text="➕ Add to Priority (Max for TH)",
            command=lambda: self._add_raw_item_to_priority("buildings", self.tree_buildings),
            bg="#10b981", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=2, cursor="hand2"
        ).pack(side="right", padx=6)

        b_wrap = ttk.Frame(t_bldgs)
        b_wrap.pack(fill="both", expand=True)
        self.tree_buildings = ttk.Treeview(
            b_wrap, columns=("cat", "name", "qty", "lvl", "max_lvl", "status"), show="headings"
        )
        for cid, txt, w in [
            ("cat", "Category", 100),
            ("name", "Building / Defense Name", 240),
            ("qty", "Qty", 60),
            ("lvl", "Current Lvl", 100),
            ("max_lvl", "Max for TH", 100),
            ("status", "Status", 180),
        ]:
            self.tree_buildings.heading(cid, text=txt)
            self.tree_buildings.column(cid, width=w, anchor="center" if cid != "name" else "w")
        sb_b = ttk.Scrollbar(b_wrap, orient="vertical", command=self.tree_buildings.yview)
        self.tree_buildings.configure(yscrollcommand=sb_b.set)
        self.tree_buildings.pack(side="left", fill="both", expand=True)
        sb_b.pack(side="right", fill="y")
        self.tree_buildings.bind("<Double-1>", lambda e: self._add_raw_item_to_priority("buildings", self.tree_buildings))
        self.tree_buildings.bind("<Return>", lambda e: self._add_raw_item_to_priority("buildings", self.tree_buildings))
        self.tree_buildings.bind("<Button-3>", lambda e: self._show_raw_context_menu(e, "buildings", self.tree_buildings))
        self.tree_buildings.bind("<<TreeviewSelect>>", lambda e: self._on_raw_item_selected("buildings", self.tree_buildings))

        # Sub-tab 2: Traps & Miscellaneous (Traps, Hero Equipment, Helpers, Builder Base)
        t_misc = ttk.Frame(sub_nb)
        sub_nb.add(t_misc, text="💣 Traps & Miscellaneous")

        mf = tk.Frame(t_misc, bg=BG_CARD, padx=8, pady=5)
        mf.pack(fill="x")
        tk.Label(mf, text="Filter:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 6))
        self.var_misc_filter = tk.StringVar(value="all")
        for fval, flbl in [
            ("all", "All Traps & Misc"),
            ("traps", "💣 Traps Only"),
            ("equipment", "🛡️ Hero Equipment"),
            ("helpers_bb", "🛠️ Helpers & Builder Base"),
        ]:
            tk.Radiobutton(
                mf, text=flbl, variable=self.var_misc_filter, value=fval,
                command=self._refresh_misc_tree,
                bg=BG_CARD, fg=FG_TEXT, selectcolor="#1f2937",
                activebackground=BG_CARD, activeforeground=ACCENT_CYAN,
                font=("Segoe UI", 8, "bold"), cursor="hand2"
            ).pack(side="left", padx=6)

        tk.Button(
            mf, text="➕ Add Trap to Priority (Max for TH)",
            command=lambda: self._add_raw_item_to_priority("misc", self.tree_misc),
            bg="#10b981", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=2, cursor="hand2"
        ).pack(side="right", padx=6)

        m_wrap = ttk.Frame(t_misc)
        m_wrap.pack(fill="both", expand=True)
        self.tree_misc = ttk.Treeview(
            m_wrap, columns=("cat", "name", "qty", "lvl", "max_lvl", "status"), show="headings"
        )
        for cid, txt, w in [
            ("cat", "Category", 110),
            ("name", "Trap / Equipment / Helper / Misc", 240),
            ("qty", "Qty", 60),
            ("lvl", "Current Lvl", 100),
            ("max_lvl", "Max Lvl", 100),
            ("status", "Status", 190),
        ]:
            self.tree_misc.heading(cid, text=txt)
            self.tree_misc.column(cid, width=w, anchor="center" if cid != "name" else "w")
        sb_m = ttk.Scrollbar(m_wrap, orient="vertical", command=self.tree_misc.yview)
        self.tree_misc.configure(yscrollcommand=sb_m.set)
        self.tree_misc.pack(side="left", fill="both", expand=True)
        sb_m.pack(side="right", fill="y")
        self.tree_misc.bind("<Double-1>", lambda e: self._add_raw_item_to_priority("misc", self.tree_misc))
        self.tree_misc.bind("<Return>", lambda e: self._add_raw_item_to_priority("misc", self.tree_misc))
        self.tree_misc.bind("<Button-3>", lambda e: self._show_raw_context_menu(e, "misc", self.tree_misc))
        self.tree_misc.bind("<<TreeviewSelect>>", lambda e: self._on_raw_item_selected("misc", self.tree_misc))

        # Sub-tab 3: Troops, Spells & Sieges
        t_troops = ttk.Frame(sub_nb)
        sub_nb.add(t_troops, text="⚔️ Troops, Spells & Sieges")

        tf = tk.Frame(t_troops, bg=BG_CARD, padx=8, pady=5)
        tf.pack(fill="x")
        tk.Label(
            tf, text="💡 Click any troop/spell/siege to select or Double-click/Enter to add directly to Priority List!",
            bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8, "bold")
        ).pack(side="left", padx=4)
        tk.Button(
            tf, text="➕ Add Selected to Priority (Max for Lab)",
            command=lambda: self._add_raw_item_to_priority("troops", self.tree_troops),
            bg="#10b981", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=2, cursor="hand2"
        ).pack(side="right", padx=6)

        tr_wrap = ttk.Frame(t_troops)
        tr_wrap.pack(fill="both", expand=True)
        self.tree_troops = ttk.Treeview(tr_wrap, columns=("group", "name", "lvl", "max_lvl", "status"), show="headings")
        for cid, txt, w in [("group", "Type", 90), ("name", "Name", 240), ("lvl", "Current Lvl", 110), ("max_lvl", "Max for TH/Lab", 120), ("status", "Status", 160)]:
            self.tree_troops.heading(cid, text=txt)
            self.tree_troops.column(cid, width=w, anchor="center" if cid != "name" else "w")
        sb_t = ttk.Scrollbar(tr_wrap, orient="vertical", command=self.tree_troops.yview)
        self.tree_troops.configure(yscrollcommand=sb_t.set)
        self.tree_troops.pack(side="left", fill="both", expand=True)
        sb_t.pack(side="right", fill="y")
        self.tree_troops.bind("<Double-1>", lambda e: self._add_raw_item_to_priority("troops", self.tree_troops))
        self.tree_troops.bind("<Return>", lambda e: self._add_raw_item_to_priority("troops", self.tree_troops))
        self.tree_troops.bind("<Button-3>", lambda e: self._show_raw_context_menu(e, "troops", self.tree_troops))
        self.tree_troops.bind("<<TreeviewSelect>>", lambda e: self._on_raw_item_selected("troops", self.tree_troops))

        # Sub-tab 4: Heroes & Pets
        t_heroes = ttk.Frame(sub_nb)
        sub_nb.add(t_heroes, text="👑 Heroes & Pets")

        hf = tk.Frame(t_heroes, bg=BG_CARD, padx=8, pady=5)
        hf.pack(fill="x")
        tk.Label(
            hf, text="💡 Click any hero or pet to select or Double-click/Enter to add directly to Priority List!",
            bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8, "bold")
        ).pack(side="left", padx=4)
        tk.Button(
            hf, text="➕ Add Selected to Priority (Max for TH/PH)",
            command=lambda: self._add_raw_item_to_priority("heroes_pets", self.tree_heroes),
            bg="#10b981", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=2, cursor="hand2"
        ).pack(side="right", padx=6)

        hr_wrap = ttk.Frame(t_heroes)
        hr_wrap.pack(fill="both", expand=True)
        self.tree_heroes = ttk.Treeview(hr_wrap, columns=("group", "name", "lvl", "max_lvl", "status"), show="headings")
        for cid, txt, w in [("group", "Type", 90), ("name", "Name", 240), ("lvl", "Current Lvl", 110), ("max_lvl", "Max for TH/PH", 120), ("status", "Status", 180)]:
            self.tree_heroes.heading(cid, text=txt)
            self.tree_heroes.column(cid, width=w, anchor="center" if cid != "name" else "w")
        sb_h = ttk.Scrollbar(hr_wrap, orient="vertical", command=self.tree_heroes.yview)
        self.tree_heroes.configure(yscrollcommand=sb_h.set)
        self.tree_heroes.pack(side="left", fill="both", expand=True)
        sb_h.pack(side="right", fill="y")
        self.tree_heroes.bind("<Double-1>", lambda e: self._add_raw_item_to_priority("heroes_pets", self.tree_heroes))
        self.tree_heroes.bind("<Return>", lambda e: self._add_raw_item_to_priority("heroes_pets", self.tree_heroes))
        self.tree_heroes.bind("<Button-3>", lambda e: self._show_raw_context_menu(e, "heroes_pets", self.tree_heroes))
        self.tree_heroes.bind("<<TreeviewSelect>>", lambda e: self._on_raw_item_selected("heroes_pets", self.tree_heroes))

        # Sub-tab 5: Walls & Summary
        t_walls = ttk.Frame(sub_nb)
        sub_nb.add(t_walls, text="🧱 Walls & Village Summary")
        self.txt_village_summary = tk.Text(
            t_walls, bg="#151922", fg=FG_TEXT, font=("Consolas", 10),
            relief="flat", padx=12, pady=10, state="disabled"
        )
        self.txt_village_summary.pack(fill="both", expand=True)

    # ── TAB 4: Visual Abilities Flow Map & Live Activity Log ───────────

    def _build_flow_map_tab(self):
        # Top: Interactive Visual Flow Map Canvas
        map_lf = ttk.LabelFrame(self.tab_flow, text="🗺️ Live Abilities Flow Map (Active State Highlighted)", padding=6)
        map_lf.pack(fill="x", padx=12, pady=(8, 4))

        self.flow_canvas = tk.Canvas(map_lf, bg="#0f131b", height=220, highlightthickness=0)
        self.flow_canvas.pack(fill="x", expand=True)
        self._flow_node_items: Dict[FlowState, int] = {}
        self._draw_flow_map_diagram()

        # Bottom split: Left = Abilities Audit Table, Right = Live Log
        bot = tk.Frame(self.tab_flow, bg=BG_DARK)
        bot.pack(fill="both", expand=True, padx=12, pady=(4, 10))

        ab_lf = ttk.LabelFrame(bot, text="📁 sequences/abilities/ Registry", padding=6)
        ab_lf.pack(side="left", fill="both", expand=True, padx=(0, 6))

        self.tree_abilities = ttk.Treeview(ab_lf, columns=("state", "file", "runs", "ready"), show="headings", height=10)
        self.tree_abilities.heading("state", text="Flow Node")
        self.tree_abilities.heading("file", text="Ability File")
        self.tree_abilities.heading("runs", text="Runs")
        self.tree_abilities.heading("ready", text="Disk")
        self.tree_abilities.column("state", width=130, anchor="w")
        self.tree_abilities.column("file", width=260, anchor="w")
        self.tree_abilities.column("runs", width=48, anchor="center")
        self.tree_abilities.column("ready", width=56, anchor="center")
        self.tree_abilities.pack(fill="both", expand=True)

        log_lf = ttk.LabelFrame(bot, text="📜 Live Brain Activity Log", padding=6)
        log_lf.pack(side="right", fill="both", expand=True, padx=(6, 0))

        self.txt_log = tk.Text(
            log_lf, bg="#0f131b", fg="#cbd5e1", font=("Consolas", 8),
            relief="flat", state="disabled", wrap="word"
        )
        sb_l = ttk.Scrollbar(log_lf, orient="vertical", command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=sb_l.set)
        self.txt_log.pack(side="left", fill="both", expand=True)
        sb_l.pack(side="right", fill="y")

    def _draw_flow_map_diagram(self):
        c = self.flow_canvas
        c.delete("all")
        self._flow_node_items.clear()

        # Node positions (x, y, label)
        nodes = {
            FlowState.IDLE_OS_CLOCK_WAIT: (110, 110, "🕒 OS CLOCK\nIDLE WAIT"),
            FlowState.COLLECT_RAW_DATA:   (290, 110, "👁️ COLLECT\nRAW DATA"),
            FlowState.RECOVERY:           (290, 190, "🔄 RECOVERY\nEXIT & RELOAD"),
            FlowState.EVALUATE_STATE:     (470, 110, "🧠 EVALUATE\nBUILDERS/LAB"),
            FlowState.UPGRADE_BUILDING:   (670, 42,  "🔨 UPGRADE\nBUILDING"),
            FlowState.UPGRADE_TROOP:      (670, 108, "🧪 UPGRADE\nTROOP / PET"),
            FlowState.DUMPING_FARMING:    (670, 174, "🧱 DUMPING\nFARMING"),
            FlowState.REFILL_RESOURCES:   (900, 110, "💰 REFILL 100%\n(NO DUMPING)"),
        }

        edges = [
            (FlowState.IDLE_OS_CLOCK_WAIT, FlowState.COLLECT_RAW_DATA),
            (FlowState.COLLECT_RAW_DATA, FlowState.EVALUATE_STATE),
            (FlowState.COLLECT_RAW_DATA, FlowState.RECOVERY),
            (FlowState.EVALUATE_STATE, FlowState.UPGRADE_BUILDING),
            (FlowState.EVALUATE_STATE, FlowState.UPGRADE_TROOP),
            (FlowState.EVALUATE_STATE, FlowState.DUMPING_FARMING),
            (FlowState.UPGRADE_BUILDING, FlowState.REFILL_RESOURCES),
            (FlowState.UPGRADE_TROOP, FlowState.REFILL_RESOURCES),
            (FlowState.DUMPING_FARMING, FlowState.REFILL_RESOURCES),
        ]

        for src, dst in edges:
            x1, y1, _ = nodes[src]
            x2, y2, _ = nodes[dst]
            c.create_line(x1, y1, x2, y2, fill="#3b475e", width=2, arrow=tk.LAST)

        # Return arc from REFILL_RESOURCES back to OS CLOCK IDLE WAIT along top
        c.create_line(900, 82, 900, 12, 110, 12, 110, 82, fill="#22c55e", width=2, dash=(4, 3), arrow=tk.LAST)
        c.create_text(505, 10, text="Storages 100% Full ➔ Return to OS Clock Wait", fill="#4ade80", font=("Segoe UI", 8, "bold"))

        w, h = 136, 48
        for st, (cx, cy, lbl) in nodes.items():
            rect_id = c.create_rectangle(
                cx - w // 2, cy - h // 2, cx + w // 2, cy + h // 2,
                fill="#1e2636", outline="#475569", width=2
            )
            c.create_text(cx, cy, text=lbl, fill=FG_TEXT, font=("Segoe UI", 8, "bold"), justify="center")
            self._flow_node_items[st] = rect_id

    # ── Button & Event Handlers ────────────────────────────────────────

    def _on_toggle_live(self):
        self.engine.set_live_mode(self.var_live_mode.get())

    def _on_start(self):
        self.engine.start()

    def _on_pause_resume(self):
        if not self.engine.is_running:
            return
        if self.engine.is_paused:
            self.engine.resume()
            self.btn_pause.config(text="⏸ Pause")
        else:
            self.engine.pause()
            self.btn_pause.config(text="▶ Resume")

    def _on_stop(self):
        self.engine.stop()
        self.btn_pause.config(text="⏸ Pause")

    def _on_add_schedule(self):
        label = self.ent_sched_label.get().strip() or "Scheduled Dump"
        start = self.ent_sched_start.get().strip()
        end = self.ent_sched_end.get().strip()
        days = [d for d, v in self.sched_day_vars.items() if v.get()]
        if not days:
            messagebox.showwarning("Select Days", "Please select at least one day of the week.", parent=self.root)
            return
        try:
            self.engine.add_dumping_schedule(start=start, end=end, label=label, days=days, enabled=True)
            self._refresh_schedule_tree()
        except ValueError as ex:
            messagebox.showerror("Invalid Time Format", str(ex), parent=self.root)

    def _on_toggle_selected_schedule(self):
        sel = self.tree_sched.selection()
        if not sel:
            return
        vals = self.tree_sched.item(sel[0], "values")
        sid = vals[0]
        currently_on = (vals[4] == "✅ ON")
        self.engine.toggle_dumping_schedule(sid, not currently_on)
        self._refresh_schedule_tree()

    def _on_delete_selected_schedule(self):
        sel = self.tree_sched.selection()
        if not sel:
            return
        sid = self.tree_sched.item(sel[0], "values")[0]
        self.engine.remove_dumping_schedule(sid)
        self._refresh_schedule_tree()

    def _refresh_schedule_tree(self):
        for iid in self.tree_sched.get_children():
            self.tree_sched.delete(iid)
        for item in self.engine.config.get_schedule_items():
            self.tree_sched.insert(
                "", "end",
                values=(
                    item.id,
                    item.label,
                    f"{item.start} ➔ {item.end}",
                    ", ".join(item.days),
                    "✅ ON" if item.enabled else "⛔ OFF",
                )
            )

    def _on_engine_log(self, line: str):
        self.root.after(0, lambda: self._append_log_line(line))

    def _append_log_line(self, line: str):
        try:
            self.txt_log.config(state="normal")
            self.txt_log.insert("end", line + "\n")
            self.txt_log.see("end")
            self.txt_log.config(state="disabled")
        except Exception:
            pass

    def _load_initial_logs(self):
        for line in self.engine.get_recent_logs(100):
            self._append_log_line(line)

    # ── Live 1-Second UI Refresh Loop ──────────────────────────────────

    def _refresh_ui(self):
        try:
            st = self.engine.get_ui_status()

            # Header OS Clock & Status
            self.lbl_os_clock.config(text=st["os_clock_str"])
            run_badge = "RUNNING 24/7" if st["running"] and not st["paused"] else ("PAUSED" if st["paused"] else "STOPPED")
            mode_badge = "LIVE" if st["live_mode"] else "DRY-RUN"
            self.lbl_status_line.config(text=f"[{run_badge} | {mode_badge}] {st['status_message']}")

            # Metric Cards
            self.card_state_val.config(text=st["state"])
            self.card_state_sub.config(text=f"Cycles: {st['cycles_completed']}")

            alloc = st["allocation"]
            self.card_builders_val.config(text=f"{alloc['busy']} / {alloc['total']} Busy")
            res_note = f"Free: {alloc['free']} (1 Reserved IDLE)" if alloc["reserved"] else f"Free: {alloc['free']} (All 24/7)"
            self.card_builders_sub.config(text=res_note)

            snap = st["snapshot"] or {}
            lab_txt = "Idle" if snap.get("lab_idle", True) else "Researching"
            pet_txt = "Idle" if snap.get("pet_idle", False) else ("Upgrading" if snap.get("pet_upgrade") else "N/A")
            self.card_lab_val.config(text=f"Lab: {lab_txt}")
            self.card_lab_sub.config(text=f"Pet House: {pet_txt}")

            if st["resources_confirmed_full"]:
                self.card_storage_val.config(text="100% FULL", fg=ACCENT_GREEN)
                self.card_storage_sub.config(text="No-Dump Refill Verified")
            else:
                self.card_storage_val.config(text="PENDING", fg=ACCENT_AMBER)
                self.card_storage_sub.config(text="Will refill before idle")

            nw = st["next_wake"]
            self.card_next_val.config(text=nw["remaining_human"])
            self.card_next_sub.config(text=f"{nw['wake_at_display']} — {nw['reason'][:28]}")

            # Timers Table
            for iid in self.tree_timers.get_children():
                self.tree_timers.delete(iid)
            for t in st["live_timers"]:
                cat_icon = {"builder": "🔨 Builder", "lab": "🧪 Lab", "pet": "🐾 Pet"}.get(t["category"], t["category"])
                st_txt = "✅ DUE / DONE" if t["completed"] else "⏳ Running"
                self.tree_timers.insert(
                    "", "end",
                    values=(
                        cat_icon,
                        t["name"],
                        f"Lvl {t['current_lvl']} ➔ {t['target_lvl']}",
                        t["complete_at_display"],
                        t["remaining_human"],
                        st_txt,
                    )
                )

            # Schedule Status Banner
            if st["in_dumping_schedule"]:
                self.lbl_sched_status.config(
                    text=f"🟢 OS CLOCK INSIDE SCHEDULED DUMPING WINDOW: {st['active_schedule_label']}",
                    fg=ACCENT_GREEN
                )
            else:
                self.lbl_sched_status.config(
                    text="⚪ OS Clock is currently OUTSIDE scheduled dumping windows",
                    fg=FG_MUTED
                )
            ns = st["next_schedule"]
            if ns:
                self.lbl_sched_next.config(
                    text=f"Next Scheduled Window: '{ns['label']}' at {ns['next_start_display']} (in {ns['remaining_human']})"
                )
            else:
                self.lbl_sched_next.config(text="Next Scheduled Window: No enabled schedules configured")

            # Raw Data Inspector (only rebuild when captured_at changes)
            cap_iso = snap.get("captured_at_iso")
            if cap_iso and cap_iso != getattr(self, "_last_rendered_snap_iso", None):
                self._last_rendered_snap_iso = cap_iso
                self._render_raw_inspector(snap)

            # Highlight active Flow Map node
            cur_state = FlowState(st["state"]) if st["state"] in FlowState._value2member_map_ else FlowState.BOOT
            if cur_state == FlowState.UPGRADE_PET:
                cur_state = FlowState.UPGRADE_TROOP  # Shared visual box
            for node_st, rect_id in self._flow_node_items.items():
                if node_st == cur_state:
                    self.flow_canvas.itemconfig(rect_id, fill="#14532d", outline="#22c55e", width=3)
                else:
                    self.flow_canvas.itemconfig(rect_id, fill="#1e2636", outline="#475569", width=2)

            # Abilities Audit Table
            for iid in self.tree_abilities.get_children():
                self.tree_abilities.delete(iid)
            for ab in st["abilities_audit"]:
                self.tree_abilities.insert(
                    "", "end",
                    values=(ab["state"], ab["filename"], ab["runs"], "✅" if ab["exists"] else "❌")
                )

        except Exception as ex:
            logger.debug(f"UI refresh error: {ex}")

        self.root.after(1000, self._refresh_ui)

    def _format_item_status(self, item: Dict[str, Any], max_key: str) -> str:
        if item.get("status_override"):
            return str(item["status_override"])
        if item.get("upgrading"):
            rem = int(item.get("remaining_sec", 0) or 0)
            if rem > 0:
                from fresh_brain.os_clock import format_duration_human
                return f"🔨 Upgrading ({format_duration_human(rem)})"
            return "🔨 Upgrading"
        max_lvl = int(item.get(max_key, 0) or 0)
        lvl = int(item.get("lvl", 0) or 0)
        if max_lvl > 0 and lvl >= max_lvl:
            return "✅ Maxed"
        if max_lvl > 0:
            return f"⬆️ Upgradable (+{max_lvl - lvl})"
        return "Recorded"

    def _refresh_buildings_tree(self):
        for iid in self.tree_buildings.get_children():
            self.tree_buildings.delete(iid)
        snap = self._last_raw_snap or {}
        defenses = snap.get("defenses", [])
        others = snap.get("buildings_other", [])

        if not defenses and not others:
            self.tree_buildings.insert(
                "", "end",
                values=("Info", "Click 'Collect Raw Data Now' to load Defenses & Buildings!", "-", "-", "-", "-")
            )
            return

        flt = self.var_bldg_filter.get()
        rows = []
        if flt == "defense":
            rows = list(defenses)
        elif flt == "army_res":
            rows = list(others)
        else:
            rows = list(defenses) + list(others)

        for item in rows:
            max_th = int(item.get("max_for_th", 0) or 0)
            lvl = int(item.get("lvl", 0) or 0)
            if flt == "upgradable" and (item.get("upgrading") or (max_th > 0 and lvl >= max_th)):
                continue
            st_txt = self._format_item_status(item, "max_for_th")
            self.tree_buildings.insert(
                "", "end",
                values=(
                    item.get("category", "Building"),
                    item.get("name", "?"),
                    f"x{item.get('cnt', 1)}",
                    lvl,
                    max_th if max_th > 0 else "-",
                    st_txt,
                )
            )

    def _refresh_misc_tree(self):
        for iid in self.tree_misc.get_children():
            self.tree_misc.delete(iid)
        snap = self._last_raw_snap or {}
        traps = snap.get("traps", [])
        equip = snap.get("equipment", [])
        misc = snap.get("misc", [])

        if not traps and not equip and not misc:
            self.tree_misc.insert(
                "", "end",
                values=("Info", "Click 'Collect Raw Data Now' to load Traps, Equipment & Misc!", "-", "-", "-", "-")
            )
            return

        flt = self.var_misc_filter.get()
        rows = []
        if flt == "traps":
            rows = [(t, "max_for_th") for t in traps]
        elif flt == "equipment":
            rows = [(e, "max_lvl") for e in equip]
        elif flt == "helpers_bb":
            rows = [(m, "max_lvl") for m in misc]
        else:
            rows = [(t, "max_for_th") for t in traps] + [(e, "max_lvl") for e in equip] + [(m, "max_lvl") for m in misc]

        for item, max_key in rows:
            max_v = int(item.get(max_key, 0) or 0)
            lvl = int(item.get("lvl", 0) or 0)
            st_txt = self._format_item_status(item, max_key)
            self.tree_misc.insert(
                "", "end",
                values=(
                    item.get("category", "Misc"),
                    item.get("name", "?"),
                    f"x{item.get('cnt', 1)}",
                    lvl,
                    max_v if max_v > 0 else "-",
                    st_txt,
                )
            )

    def _render_raw_inspector(self, snap: Dict[str, Any]):
        self._last_raw_snap = snap
        self.lbl_raw_header.config(
            text=(
                f"🏰 {snap.get('tag', '?')} | TH{snap.get('th_level', '?')} | Lab {snap.get('lab_level', 0)} | "
                f"Pet House {snap.get('pet_house_level', 0)} | Captured at OS Time: {snap.get('captured_at_display', '?')}"
            )
        )

        # Defenses & Buildings + Traps & Misc
        self._refresh_buildings_tree()
        self._refresh_misc_tree()

        # Troops / Spells / Sieges
        for iid in self.tree_troops.get_children():
            self.tree_troops.delete(iid)
        for grp_lbl, key in [("Troop", "troops"), ("Spell", "spells"), ("Siege", "sieges")]:
            for item in snap.get(key, []):
                st_txt = "⚡ Researching" if item.get("upgrading") else ("✅ Maxed" if item.get("max_for_lab", 0) and item["lvl"] >= item["max_for_lab"] else "Upgradable")
                self.tree_troops.insert("", "end", values=(grp_lbl, item["name"], item["lvl"], item.get("max_for_lab", "-"), st_txt))

        # Heroes & Pets
        for iid in self.tree_heroes.get_children():
            self.tree_heroes.delete(iid)
        for item in snap.get("heroes", []):
            st_txt = "🔨 Upgrading" if item.get("upgrading") else ("✅ Maxed" if item.get("max_for_th", 0) and item["lvl"] >= item["max_for_th"] else "Ready")
            self.tree_heroes.insert("", "end", values=("Hero", item["name"], item["lvl"], item.get("max_for_th", "-"), st_txt))
        for item in snap.get("pets", []):
            st_txt = "🐾 Upgrading" if item.get("upgrading") else ("✅ Maxed" if item.get("max_for_pet_house", 0) and item["lvl"] >= item["max_for_pet_house"] else "Ready")
            self.tree_heroes.insert("", "end", values=("Pet", item["name"], item["lvl"], item.get("max_for_pet_house", "-"), st_txt))

        # Walls & Summary text
        walls = snap.get("walls", {})
        lines = [
            f"Village Tag       : {snap.get('tag', 'Unknown')}",
            f"Town Hall Level   : TH{snap.get('th_level', '?')}",
            f"Laboratory Level  : {snap.get('lab_level', 0)}",
            f"Pet House Level   : {snap.get('pet_house_level', 0)}",
            f"Hero Hall Level   : {snap.get('hero_hall_level', 0)}",
            f"Blacksmith Level  : {snap.get('blacksmith_level', 0)}",
            f"Builder Hall      : BH{snap.get('bh_level', 0)}",
            "",
            f"Home Builders     : {snap.get('busy_builders', 0)} / {snap.get('total_builders', 6)} Busy ({snap.get('free_builders', 0)} Free)",
            f"Available Upgrades: {snap.get('available_building_upgrades', 0)} Buildings/Heroes | {snap.get('available_lab_upgrades', 0)} Lab | {snap.get('available_pet_upgrades', 0)} Pets",
            "",
            f"Walls Total       : {walls.get('total', 0)}",
            f"Walls Unmaxed     : {walls.get('unmaxed', 0)} (TH Max Wall Lvl: {walls.get('max_for_th', '?')})",
            f"Walls By Level    : {walls.get('by_level', {})}",
        ]
        self.txt_village_summary.config(state="normal")
        self.txt_village_summary.delete("1.0", "end")
        self.txt_village_summary.insert("1.0", "\n".join(lines))
        self.txt_village_summary.config(state="disabled")

    # ── TAB 6: Dedicated Ability Sequences Configuration ───────────────

    def _build_abilities_config_tab(self):
        from fresh_brain.flow_map import ABILITY_FILES

        # Top Control Header
        hdr = tk.Frame(self.tab_abilities_config, bg=BG_CARD, padx=14, pady=10, highlightbackground="#2d3545", highlightthickness=1)
        hdr.pack(fill="x", padx=10, pady=(8, 4))

        left = tk.Frame(hdr, bg=BG_CARD)
        left.pack(side="left", fill="both", expand=True)

        tk.Label(
            left, text="⚙️ Flow Map Ability Sequences Selector & Customizer",
            bg=BG_CARD, fg=ACCENT_CYAN, font=("Segoe UI", 11, "bold")
        ).pack(anchor="w")
        tk.Label(
            left,
            text="Choose or swap the exact .json sequence for each ability. Changes apply live and persist to config/fresh_brain_config.json.",
            bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)
        ).pack(anchor="w", pady=(2, 0))

        btn_box = tk.Frame(hdr, bg=BG_CARD)
        btn_box.pack(side="right")

        tk.Button(
            btn_box, text="🔄 Refresh Files", bg=BG_INPUT, fg=FG_TEXT, font=("Segoe UI", 8, "bold"),
            relief="flat", padx=10, pady=5, cursor="hand2", command=self._refresh_sequence_dropdowns
        ).pack(side="left", padx=4)

        tk.Button(
            btn_box, text="💾 Save All Mappings", bg="#0284c7", fg="#ffffff", font=("Segoe UI", 8, "bold"),
            relief="flat", padx=10, pady=5, cursor="hand2", command=self._save_all_ability_mappings
        ).pack(side="left", padx=4)

        tk.Button(
            btn_box, text="↩️ Reset All to Defaults", bg="#7f1d1d", fg="#ffffff", font=("Segoe UI", 8, "bold"),
            relief="flat", padx=10, pady=5, cursor="hand2", command=self._reset_all_ability_mappings
        ).pack(side="left", padx=4)

        # Scrollable Canvas Container
        canvas_frame = tk.Frame(self.tab_abilities_config, bg=BG_DARK)
        canvas_frame.pack(fill="both", expand=True, padx=10, pady=(4, 10))

        self.ab_cfg_canvas = tk.Canvas(canvas_frame, bg=BG_DARK, highlightthickness=0)
        ab_sb = ttk.Scrollbar(canvas_frame, orient="vertical", command=self.ab_cfg_canvas.yview)
        self.ab_cfg_inner = tk.Frame(self.ab_cfg_canvas, bg=BG_DARK)

        self.ab_cfg_canvas.configure(yscrollcommand=ab_sb.set)
        ab_sb.pack(side="right", fill="y")
        self.ab_cfg_canvas.pack(side="left", fill="both", expand=True)

        inner_win_id = self.ab_cfg_canvas.create_window((0, 0), window=self.ab_cfg_inner, anchor="nw")

        def _on_canvas_configure(evt):
            self.ab_cfg_canvas.itemconfig(inner_win_id, width=evt.width)
        self.ab_cfg_canvas.bind("<Configure>", _on_canvas_configure)

        def _on_inner_configure(evt):
            self.ab_cfg_canvas.configure(scrollregion=self.ab_cfg_canvas.bbox("all"))
        self.ab_cfg_inner.bind("<Configure>", _on_inner_configure)

        def _on_mousewheel(evt):
            if hasattr(evt, "delta") and evt.delta:
                self.ab_cfg_canvas.yview_scroll(int(-1 * (evt.delta / 120)), "units")
            elif getattr(evt, "num", None) == 4:
                self.ab_cfg_canvas.yview_scroll(-1, "units")
            elif getattr(evt, "num", None) == 5:
                self.ab_cfg_canvas.yview_scroll(1, "units")

        self.ab_cfg_canvas.bind_all("<MouseWheel>", _on_mousewheel)
        self.ab_cfg_canvas.bind_all("<Button-4>", _on_mousewheel)
        self.ab_cfg_canvas.bind_all("<Button-5>", _on_mousewheel)

        self._ability_combo_vars: Dict[str, tk.StringVar] = {}
        self._ability_combos: Dict[str, ttk.Combobox] = {}
        self._ability_status_labels: Dict[str, tk.Label] = {}

        self._render_ability_config_cards()

    def _get_seq_action_count(self, fullpath: str) -> Optional[int]:
        if not os.path.isfile(fullpath):
            return None
        try:
            with open(fullpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            actions = data if isinstance(data, list) else data.get("actions", [])
            return len(actions)
        except Exception:
            return None

    def _render_ability_config_cards(self):
        from fresh_brain.flow_map import ABILITY_FILES

        for child in self.ab_cfg_inner.winfo_children():
            child.destroy()
        self._ability_combo_vars.clear()
        self._ability_combos.clear()
        self._ability_status_labels.clear()

        available_files = self.engine.get_available_sequence_files()

        ability_order = [
            ("collect_raw_data", "👁️ COLLECT_RAW_DATA", "#38bdf8", "Sensor"),
            ("refill_resources", "💰 REFILL_RESOURCES (No-Dump Full)", "#22c55e", "Farming"),
            ("dumping_farming", "🧱 DUMPING_FARMING (Loot & Dump)", "#f59e0b", "Dumping"),
            ("upgrade_building", "🔨 UPGRADE_BUILDING (Home Village)", "#a855f7", "Upgrade"),
            ("upgrade_troop", "🧪 UPGRADE_TROOP (Laboratory)", "#a855f7", "Upgrade"),
            ("upgrade_pet", "🐾 UPGRADE_PET (Pet House)", "#a855f7", "Upgrade"),
            ("wall_dump_only", "🧱 WALL_DUMP_ONLY (No Raids)", "#ea580c", "Dumping"),
            ("bb_farm_fill", "⚒️ BB_FARM_FILL (Builder Base 2-Star)", "#06b6d4", "Builder Base"),
            ("bb_farm_full", "⚒️ BB_FARM_FULL (Builder Base Full)", "#06b6d4", "Builder Base"),
            ("recovery_reload", "🔄 RECOVERY_RELOAD (Game Reset)", "#ef4444", "Recovery"),
        ]

        for aid, title, accent, cat_badge in ability_order:
            meta = ABILITY_FILES.get(aid)
            if not meta:
                continue

            card = tk.Frame(self.ab_cfg_inner, bg=BG_CARD, padx=12, pady=10, highlightbackground="#2d3545", highlightthickness=1)
            card.pack(fill="x", pady=4)

            # Row 1: Title, Category & Role
            r1 = tk.Frame(card, bg=BG_CARD)
            r1.pack(fill="x", pady=(0, 4))

            tk.Label(r1, text=title, bg=BG_CARD, fg=accent, font=("Segoe UI", 10, "bold")).pack(side="left")
            tk.Label(r1, text=f" [{cat_badge}] ", bg=BG_INPUT, fg=FG_TEXT, font=("Segoe UI", 7, "bold")).pack(side="left", padx=8)

            role_lbl = tk.Label(r1, text=f"— {meta['role']}", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8))
            role_lbl.pack(side="left", fill="x", expand=True)

            # Row 2: Controls (Combobox, Browse, Default, Test, Validation)
            r2 = tk.Frame(card, bg=BG_CARD)
            r2.pack(fill="x", pady=(4, 0))

            tk.Label(r2, text="Mapped Sequence:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 6))

            current_mapped = self.engine.config.get_ability_sequence(aid)
            default_rel = os.path.join("abilities", meta["filename"]).replace("\\", "/")

            var = tk.StringVar(value=current_mapped if current_mapped else default_rel)
            self._ability_combo_vars[aid] = var

            combo_values = [default_rel] + [f for f in available_files if f != default_rel]
            combo = ttk.Combobox(r2, textvariable=var, values=combo_values, width=48, font=("Segoe UI", 8))
            combo.pack(side="left", padx=4)
            self._ability_combos[aid] = combo

            # Validation Status Label
            st_lbl = tk.Label(r2, text="Checking...", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8))
            st_lbl.pack(side="left", padx=8)
            self._ability_status_labels[aid] = st_lbl

            def _update_status(a_id=aid, v=var, lbl=st_lbl, def_f=default_rel):
                chosen = v.get().strip()
                full_path = self.engine.flow_map.get_ability_fullpath(a_id) if chosen == self.engine.config.get_ability_sequence(a_id) else os.path.join(self.engine.flow_map.sequences_dir, chosen)
                if not os.path.isfile(full_path):
                    if os.path.isabs(chosen) and os.path.isfile(chosen):
                        full_path = chosen
                cnt = self._get_seq_action_count(full_path)
                if cnt is not None:
                    is_cust = (chosen != def_f)
                    tag = "⚡ Custom" if is_cust else "✅ Default"
                    lbl.config(text=f"{tag} ({cnt} actions)", fg=ACCENT_CYAN if is_cust else ACCENT_GREEN)
                else:
                    lbl.config(text="⚠️ File Missing / Invalid", fg=ACCENT_RED)

            _update_status()

            def _on_combo_select(evt, a_id=aid, v=var, cb=_update_status):
                val = v.get().strip()
                def_rel = os.path.join("abilities", ABILITY_FILES[a_id]["filename"]).replace("\\", "/")
                if val == def_rel:
                    self.engine.reset_ability_sequence(a_id)
                else:
                    self.engine.set_ability_sequence(a_id, val)
                cb()

            combo.bind("<<ComboboxSelected>>", _on_combo_select)
            combo.bind("<Return>", lambda e, a_id=aid, v=var, cb=_update_status: _on_combo_select(None, a_id, v, cb))

            # Action buttons on right
            btn_browse = tk.Button(
                r2, text="📂 Browse...", bg=BG_INPUT, fg=FG_TEXT, font=("Segoe UI", 8),
                relief="flat", padx=6, pady=2, cursor="hand2",
                command=lambda a_id=aid, v=var, cb=_update_status: self._on_browse_ability_seq(a_id, v, cb)
            )
            btn_browse.pack(side="left", padx=3)

            btn_default = tk.Button(
                r2, text="↩️ Default", bg=BG_INPUT, fg=FG_MUTED, font=("Segoe UI", 8),
                relief="flat", padx=6, pady=2, cursor="hand2",
                command=lambda a_id=aid, v=var, def_f=default_rel, cb=_update_status: self._on_reset_one_ability(a_id, v, def_f, cb)
            )
            btn_default.pack(side="left", padx=3)

            btn_test = tk.Button(
                r2, text="▶️ Test Ability", bg="#15803d", fg="#ffffff", font=("Segoe UI", 8, "bold"),
                relief="flat", padx=8, pady=2, cursor="hand2",
                command=lambda a_id=aid: self._on_test_single_ability(a_id)
            )
            btn_test.pack(side="left", padx=6)

    def _on_browse_ability_seq(self, ability_id: str, var: tk.StringVar, callback):
        seqs_dir = os.path.abspath(getattr(self.engine.flow_map, "sequences_dir", "sequences"))
        file_path = filedialog.askopenfilename(
            parent=self.root,
            title=f"Select Sequence for '{ability_id}'",
            initialdir=seqs_dir,
            filetypes=[("JSON Sequences", "*.json"), ("All Files", "*.*")]
        )
        if file_path:
            norm_file = os.path.abspath(file_path)
            if norm_file.startswith(seqs_dir):
                rel = os.path.relpath(norm_file, seqs_dir).replace("\\", "/")
            else:
                rel = norm_file
            var.set(rel)
            self.engine.set_ability_sequence(ability_id, rel)
            callback()
            messagebox.showinfo(
                "Sequence Updated",
                f"Ability '{ability_id}' successfully remapped to:\n{rel}",
                parent=self.root
            )

    def _on_reset_one_ability(self, ability_id: str, var: tk.StringVar, default_rel: str, callback):
        var.set(default_rel)
        self.engine.reset_ability_sequence(ability_id)
        callback()

    def _on_test_single_ability(self, ability_id: str):
        full = self.engine.flow_map.get_ability_fullpath(ability_id)
        if not os.path.isfile(full):
            messagebox.showerror("File Not Found", f"Sequence file does not exist on disk:\n{full}", parent=self.root)
            return
        ans = messagebox.askyesno(
            "Test Ability",
            f"Do you want to execute '{ability_id}' now?\n\nTarget Sequence: {self.engine.flow_map.get_ability_relpath(ability_id)}\nMode: {'LIVE BlueStacks' if self.engine.config.live_mode else 'DRY-RUN Simulation'}",
            parent=self.root
        )
        if ans:
            self.engine.enqueue_command(ability_id)

    def _refresh_sequence_dropdowns(self):
        available_files = self.engine.get_available_sequence_files()
        from fresh_brain.flow_map import ABILITY_FILES
        for aid, combo in self._ability_combos.items():
            meta = ABILITY_FILES.get(aid, {})
            def_rel = os.path.join("abilities", meta.get("filename", "")).replace("\\", "/")
            vals = [def_rel] + [f for f in available_files if f != def_rel]
            combo["values"] = vals
        messagebox.showinfo("Refreshed", f"Refreshed sequences list! Found {len(available_files)} sequence files in 'sequences/'.", parent=self.root)

    def _save_all_ability_mappings(self):
        from fresh_brain.flow_map import ABILITY_FILES
        count = 0
        for aid, var in self._ability_combo_vars.items():
            val = var.get().strip()
            def_rel = os.path.join("abilities", ABILITY_FILES[aid]["filename"]).replace("\\", "/")
            if val and val != def_rel:
                self.engine.config.set_ability_sequence(aid, val)
                self.engine.flow_map.set_custom_mapping(aid, val)
                count += 1
            else:
                self.engine.config.set_ability_sequence(aid, None)
                self.engine.flow_map.set_custom_mapping(aid, None)
        self.engine.save_config()
        messagebox.showinfo("Saved", f"All ability sequences saved successfully!\nCustom mappings active: {count}", parent=self.root)

    def _reset_all_ability_mappings(self):
        ans = messagebox.askyesno(
            "Reset All Sequences",
            "Are you sure you want to revert ALL abilities back to their factory default calibrated sequences?",
            parent=self.root
        )
        if ans:
            self.engine.reset_all_ability_sequences()
            self._render_ability_config_cards()
            messagebox.showinfo("Reset Complete", "All abilities reverted to default sequences.", parent=self.root)

    # ── TAB 7: Master Brain Sequencer & Visual Condition Builder ───────

    def _build_brain_builder_tab(self):
        # 1. Top Header & Quick Tools Bar
        hdr_frame = tk.Frame(self.tab_brain_builder, bg=BG_CARD, padx=12, pady=8, highlightbackground="#2d3545", highlightthickness=1)
        hdr_frame.pack(fill="x", padx=8, pady=(8, 4))

        left_h = tk.Frame(hdr_frame, bg=BG_CARD)
        left_h.pack(side="left", fill="both", expand=True)
        tk.Label(
            left_h,
            text="🧠 MASTER BRAIN SEQUENCER & BUILDER",
            bg=BG_CARD, fg=ACCENT_CYAN, font=("Segoe UI", 11, "bold")
        ).pack(anchor="w")

        sub_h = tk.Frame(left_h, bg=BG_CARD)
        sub_h.pack(anchor="w", pady=(2, 0))
        tk.Label(sub_h, text="Active Sequence: ", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side="left")
        seq_fpath = getattr(self.engine.brain_sequencer, "sequence_file", "config/master_brain_sequence.json")
        self.lbl_brain_seq_file = tk.Label(
            sub_h, text=os.path.basename(seq_fpath), bg="#1e293b", fg=ACCENT_GREEN, font=("Consolas", 8, "bold"), padx=6, pady=1
        )
        self.lbl_brain_seq_file.pack(side="left", padx=(0, 8))
        tk.Label(sub_h, text="• Visual autonomous decision engine with condition branching & live test", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side="left")

        right_h = tk.Frame(hdr_frame, bg=BG_CARD)
        right_h.pack(side="right")
        quick_tools = [
            ("📍 Pick Coord", self._on_quick_pick_coordinate, "#3b82f6"),
            ("🎯 Priorities", self._on_open_priorities, "#6366f1"),
            ("💾 Save", self._on_brain_save_sequence, "#059669"),
            ("📂 Load", self._on_brain_load_sequence, "#334155"),
            ("🔄 Default", self._on_brain_reset_default, "#d97706"),
        ]
        for q_txt, q_cmd, q_col in quick_tools:
            tk.Button(
                right_h, text=q_txt, command=q_cmd, bg=q_col, fg="white",
                font=("Segoe UI", 8, "bold"), relief="flat", padx=8, pady=3, cursor="hand2"
            ).pack(side="left", padx=2)

        # 2. Main Steps Table (Treeview) - Spacious and full-height!
        tree_frame = tk.Frame(self.tab_brain_builder, bg=BG_CARD, padx=6, pady=6, highlightbackground="#2d3545", highlightthickness=1)
        tree_frame.pack(fill="both", expand=True, padx=8, pady=(0, 4))

        tree_scroll_y = ttk.Scrollbar(tree_frame, orient="vertical")
        tree_scroll_x = ttk.Scrollbar(tree_frame, orient="horizontal")

        cols = ("id", "enabled", "type", "target", "condition", "then_action", "comment")
        self.tree_brain_steps = ttk.Treeview(
            tree_frame, columns=cols, show="headings", height=11,
            selectmode="extended",
            yscrollcommand=tree_scroll_y.set, xscrollcommand=tree_scroll_x.set
        )
        tree_scroll_y.config(command=self.tree_brain_steps.yview)
        tree_scroll_x.config(command=self.tree_brain_steps.xview)

        col_heads = [
            ("id", "#", 40, "center"),
            ("enabled", "Active", 60, "center"),
            ("type", "Step Type", 140, "w"),
            ("target", "Target / Ability / Script", 200, "w"),
            ("condition", "Condition (If True)", 230, "w"),
            ("then_action", "Then Action / Jump", 180, "w"),
            ("comment", "Comment / Purpose", 220, "w"),
        ]
        for cid, head, w, anc in col_heads:
            self.tree_brain_steps.heading(cid, text=head)
            self.tree_brain_steps.column(cid, width=w, anchor=anc)

        tree_scroll_y.pack(side="right", fill="y")
        tree_scroll_x.pack(side="bottom", fill="x")
        self.tree_brain_steps.pack(fill="both", expand=True)

        self.tree_brain_steps.tag_configure("running", background="#1e3a5f", foreground=ACCENT_CYAN)
        self.tree_brain_steps.tag_configure("disabled", foreground="#64748b")
        self.tree_brain_steps.tag_configure("odd", background="#161b24")
        self.tree_brain_steps.tag_configure("even", background="#12151c")

        # Treeview selection & interaction events
        self.tree_brain_steps.bind("<<TreeviewSelect>>", self._on_brain_step_select)
        self.tree_brain_steps.bind("<Double-1>", lambda e: self._on_brain_edit_step())
        self.tree_brain_steps.bind("<Button-3>", self._show_brain_tree_context_menu)
        self.tree_brain_steps.bind("<Button-2>", self._show_brain_tree_context_menu)
        self.tree_brain_steps.bind("<Delete>", lambda e: self._on_brain_delete_step())
        self.tree_brain_steps.bind("<Control-c>", lambda e: self._copy_brain_steps())
        self.tree_brain_steps.bind("<Control-C>", lambda e: self._copy_brain_steps())
        self.tree_brain_steps.bind("<Control-v>", lambda e: self._paste_brain_steps())
        self.tree_brain_steps.bind("<Control-V>", lambda e: self._paste_brain_steps())
        self.tree_brain_steps.bind("<Control-d>", lambda e: self._on_brain_duplicate_step())
        self.tree_brain_steps.bind("<Control-D>", lambda e: self._on_brain_duplicate_step())
        self.tree_brain_steps.bind("<Control-a>", self._on_brain_select_all)
        self.tree_brain_steps.bind("<Control-A>", self._on_brain_select_all)
        self.tree_brain_steps.bind("<Alt-Up>", lambda e: self._on_brain_move_step("up"))
        self.tree_brain_steps.bind("<Alt-Down>", lambda e: self._on_brain_move_step("down"))
        self.tree_brain_steps.bind("<Control-Up>", lambda e: self._on_brain_move_step("up"))
        self.tree_brain_steps.bind("<Control-Down>", lambda e: self._on_brain_move_step("down"))
        self.tree_brain_steps.bind("<space>", lambda e: self._on_brain_toggle_active_step())
        self.tree_brain_steps.bind("<Shift-Return>", lambda e: self._on_brain_start_from_selected())

        # 3. Sequence Action Buttons Toolbar (Directly under table like Autoclicker)
        tb_frame = tk.Frame(self.tab_brain_builder, bg=BG_DARK, padx=2, pady=2)
        tb_frame.pack(fill="x", padx=8, pady=(0, 4))

        buttons = [
            ("➕ Add Step", self._on_brain_add_step, "#16a34a"),
            ("📌 Insert", self._on_brain_insert_step, "#0284c7"),
            ("📄 Copy", self._copy_brain_steps, "#334155"),
            ("📥 Paste", self._paste_brain_steps, "#334155"),
            ("📋 Duplicate", self._on_brain_duplicate_step, "#334155"),
            ("✏️ Edit Step", self._on_brain_edit_step, "#2563eb"),
            ("⚡ Toggle Active", self._on_brain_toggle_active_step, "#0ea5e9"),
            ("🗑️ Delete", self._on_brain_delete_step, "#dc2626"),
            ("▲ Up", lambda: self._on_brain_move_step("up"), "#1e293b"),
            ("▼ Down", lambda: self._on_brain_move_step("down"), "#1e293b"),
            ("▶ Test Live", self._on_brain_test_step, "#7c3aed"),
            ("🧹 Clear All", self._on_brain_clear_all, "#475569"),
        ]
        for txt, cmd, bg_col in buttons:
            tk.Button(
                tb_frame, text=txt, command=cmd, bg=bg_col, fg="white",
                font=("Segoe UI", 8, "bold"), relief="flat", padx=7, pady=3, cursor="hand2"
            ).pack(side="left", padx=2)

        # 4. Clean Bottom Split Cards (Left: Selected Step Inspector | Right: 24/7 Engine Control)
        btm_frame = tk.Frame(self.tab_brain_builder, bg=BG_DARK)
        btm_frame.pack(fill="x", padx=8, pady=(0, 6))

        # Left Card: Selected Step Inspector
        card_insp = tk.Frame(btm_frame, bg=BG_CARD, padx=10, pady=8, highlightbackground="#2d3545", highlightthickness=1)
        card_insp.pack(side="left", fill="both", expand=True, padx=(0, 4))

        insp_top = tk.Frame(card_insp, bg=BG_CARD)
        insp_top.pack(fill="x", pady=(0, 4))

        self.lbl_insp_title = tk.Label(
            insp_top, text="📋 Step Inspector — No Step Selected",
            bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9, "bold")
        )
        self.lbl_insp_title.pack(side="left")

        insp_btns = tk.Frame(insp_top, bg=BG_CARD)
        insp_btns.pack(side="right")
        self.btn_insp_edit = tk.Button(
            insp_btns, text="✏️ Edit in Dialog", command=self._on_brain_edit_step,
            bg="#2563eb", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=8, pady=2, state="disabled", cursor="hand2"
        )
        self.btn_insp_edit.pack(side="left", padx=2)
        self.btn_insp_test = tk.Button(
            insp_btns, text="▶ Test Live", command=self._on_brain_test_step,
            bg="#7c3aed", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=8, pady=2, state="disabled", cursor="hand2"
        )
        self.btn_insp_test.pack(side="left", padx=2)
        tk.Button(
            insp_btns, text="➕ Add Step", command=self._on_brain_add_step,
            bg="#16a34a", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=8, pady=2, cursor="hand2"
        ).pack(side="left", padx=2)

        self.lbl_insp_type = tk.Label(card_insp, text="Click '➕ Add Step' to create a new step, or click any row above to inspect.", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 8), anchor="w")
        self.lbl_insp_type.pack(fill="x", pady=1)

        self.lbl_insp_cond = tk.Label(card_insp, text="-", bg=BG_CARD, fg=ACCENT_CYAN, font=("Segoe UI", 8), anchor="w")
        self.lbl_insp_cond.pack(fill="x", pady=1)

        self.lbl_insp_route = tk.Label(card_insp, text="-", bg=BG_CARD, fg=ACCENT_AMBER, font=("Segoe UI", 8), anchor="w")
        self.lbl_insp_route.pack(fill="x", pady=1)

        self.lbl_insp_note = tk.Label(card_insp, text="-", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8), anchor="w")
        self.lbl_insp_note.pack(fill="x", pady=1)

        # Right Card: 24/7 Engine Control & Loop Settings
        card_ctrl = tk.Frame(btm_frame, bg=BG_CARD, padx=10, pady=8, highlightbackground="#2d3545", highlightthickness=1)
        card_ctrl.pack(side="right", fill="y", padx=(4, 0))

        tk.Label(
            card_ctrl, text="⚡ 24/7 Autonomous Brain Control",
            bg=BG_CARD, fg=ACCENT_GREEN, font=("Segoe UI", 9, "bold")
        ).pack(anchor="w", pady=(0, 4))

        loop_row = tk.Frame(card_ctrl, bg=BG_CARD)
        loop_row.pack(fill="x", pady=2)
        self.brain_loop_mode_var = tk.StringVar(value="infinite")

        tk.Radiobutton(
            loop_row, text="Infinite", variable=self.brain_loop_mode_var, value="infinite",
            bg=BG_CARD, fg=FG_TEXT, selectcolor=BG_INPUT, activebackground=BG_CARD, font=("Segoe UI", 8)
        ).pack(side="left", padx=(0, 6))

        tk.Radiobutton(
            loop_row, text="Count:", variable=self.brain_loop_mode_var, value="count",
            bg=BG_CARD, fg=FG_TEXT, selectcolor=BG_INPUT, activebackground=BG_CARD, font=("Segoe UI", 8)
        ).pack(side="left")
        self.brain_loop_count_var = tk.StringVar(value="10")
        tk.Entry(
            loop_row, textvariable=self.brain_loop_count_var, width=4,
            bg=BG_INPUT, fg="white", font=("Segoe UI", 8), relief="solid", bd=1
        ).pack(side="left", padx=2)

        tk.Radiobutton(
            loop_row, text="Duration:", variable=self.brain_loop_mode_var, value="duration",
            bg=BG_CARD, fg=FG_TEXT, selectcolor=BG_INPUT, activebackground=BG_CARD, font=("Segoe UI", 8)
        ).pack(side="left", padx=(6, 0))
        self.brain_loop_duration_var = tk.StringVar(value="60")
        tk.Entry(
            loop_row, textvariable=self.brain_loop_duration_var, width=4,
            bg=BG_INPUT, fg="white", font=("Segoe UI", 8), relief="solid", bd=1
        ).pack(side="left", padx=2)
        tk.Label(loop_row, text="min", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side="left")

        ctrl_btns = tk.Frame(card_ctrl, bg=BG_CARD)
        ctrl_btns.pack(fill="x", pady=(4, 0))

        tk.Button(
            ctrl_btns, text="▶️ START 24/7", command=self._on_start,
            bg="#16a34a", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=8, pady=3, cursor="hand2"
        ).pack(side="left", padx=2)

        tk.Button(
            ctrl_btns, text="▶️ From Selected", command=self._on_brain_start_from_selected,
            bg="#2563eb", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=8, pady=3, cursor="hand2"
        ).pack(side="left", padx=2)

        tk.Button(
            ctrl_btns, text="⏸️ Pause", command=self._on_pause_resume,
            bg="#d97706", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=8, pady=3, cursor="hand2"
        ).pack(side="left", padx=2)

        tk.Button(
            ctrl_btns, text="⏹️ Stop", command=self._on_stop,
            bg="#dc2626", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=8, pady=3, cursor="hand2"
        ).pack(side="left", padx=2)

        # 5. Headless Backing Frame (Keeps all test-accessible attributes alive and functional)
        self._build_headless_brain_backing_frame()

        # Initial populate
        self._populate_target_dropdowns()
        self._render_brain_steps_tree()
        self._update_selected_step_card(None)

    def _build_headless_brain_backing_frame(self):
        """Creates backing controls and StringVars to maintain 100% compatibility with test suites without cluttering UI."""
        self.card_brain_editor = tk.Frame(self.tab_brain_builder)
        self.lbl_editor_title = tk.Label(self.card_brain_editor, text="Step Editor")
        self.btn_mode_vis = tk.Button(self.card_brain_editor, text="Visual")
        self.btn_mode_py = tk.Button(self.card_brain_editor, text="Python")
        self._current_editor_mode = "VISUAL"

        self.var_step_name = tk.StringVar()
        self.ent_step_name = tk.Entry(self.card_brain_editor, textvariable=self.var_step_name)
        self.var_step_type = tk.StringVar(value="RUN_ABILITY")
        self.combo_step_type = ttk.Combobox(self.card_brain_editor, textvariable=self.var_step_type, values=AVAILABLE_STEP_TYPES)
        self.var_step_enabled = tk.BooleanVar(value=True)
        self.chk_step_enabled = tk.Checkbutton(self.card_brain_editor, variable=self.var_step_enabled)

        self.frame_visual_mode = tk.Frame(self.card_brain_editor)
        self.frame_python_mode = tk.Frame(self.card_brain_editor)

        self.var_step_target = tk.StringVar()
        self.combo_step_target = ttk.Combobox(self.frame_visual_mode, textvariable=self.var_step_target)
        self.btn_browse_seq = tk.Button(self.frame_visual_mode, text="Browse")
        self.lbl_target_hint = tk.Label(self.frame_visual_mode, text="Hint")

        self.var_cond_enabled = tk.BooleanVar(value=False)
        self.chk_cond_enabled = tk.Checkbutton(self.frame_visual_mode, variable=self.var_cond_enabled)
        self.var_cond_var1 = tk.StringVar(value="workable_free_builders")
        self.combo_cond_var1 = ttk.Combobox(self.frame_visual_mode, textvariable=self.var_cond_var1)
        self.var_cond_op1 = tk.StringVar(value=">")
        self.combo_cond_op1 = ttk.Combobox(self.frame_visual_mode, textvariable=self.var_cond_op1)
        self.var_cond_val1 = tk.StringVar(value="0")
        self.ent_cond_val1 = tk.Entry(self.frame_visual_mode, textvariable=self.var_cond_val1)

        self.var_cond_logic = tk.StringVar(value="AND")
        self.combo_cond_logic = ttk.Combobox(self.frame_visual_mode, textvariable=self.var_cond_logic)
        self.var_cond_var2 = tk.StringVar(value="has_actionable_building")
        self.combo_cond_var2 = ttk.Combobox(self.frame_visual_mode, textvariable=self.var_cond_var2)
        self.var_cond_op2 = tk.StringVar(value="is_true")
        self.combo_cond_op2 = ttk.Combobox(self.frame_visual_mode, textvariable=self.var_cond_op2)
        self.var_cond_val2 = tk.StringVar(value="True")
        self.ent_cond_val2 = tk.Entry(self.frame_visual_mode, textvariable=self.var_cond_val2)

        self.var_then_type = tk.StringVar(value="RUN_ABILITY")
        self.combo_then_type = ttk.Combobox(self.frame_visual_mode, textvariable=self.var_then_type)
        self.var_then_target = tk.StringVar(value="upgrade_building")
        self.combo_then_target = ttk.Combobox(self.frame_visual_mode, textvariable=self.var_then_target)
        self.var_then_jump = tk.StringVar(value="1")
        self.ent_then_jump = tk.Entry(self.frame_visual_mode, textvariable=self.var_then_jump)

        self.var_else_type = tk.StringVar(value="CONTINUE")
        self.combo_else_type = ttk.Combobox(self.frame_visual_mode, textvariable=self.var_else_type)
        self.lbl_else_jump = tk.Label(self.frame_visual_mode, text="Jump")
        self.var_else_jump = tk.StringVar(value="")
        self.ent_else_jump = tk.Entry(self.frame_visual_mode, textvariable=self.var_else_jump)

        self.lbl_python_syntax = tk.Label(self.frame_python_mode, text="🟢 Syntax Valid")
        self.var_quick_var = tk.StringVar(value="+ Insert Variable...")
        self.txt_python_code = tk.Text(self.frame_python_mode, height=7)
        self.txt_python_code.insert("1.0", "# Custom Python Logic\nif gold_resource >= 8000000:\n    run_ability('dumping_farming')\n    jump(1)\n")
        self.txt_python_code.bind("<KeyRelease>", self._on_python_code_key_release)
        self.txt_python_code.bind("<Tab>", self._on_python_tab)
        self.txt_python_code.bind("<Return>", self._on_python_return)
        self.txt_python_code.bind("<Up>", self._on_python_up)
        self.txt_python_code.bind("<Down>", self._on_python_down)
        self.txt_python_code.bind("<Escape>", lambda e: self._hide_autocomplete_popup())
        self.txt_python_code.bind("<FocusOut>", lambda e: self._hide_autocomplete_popup())

        self.var_step_comment = tk.StringVar()
        self.ent_step_comment = tk.Entry(self.card_brain_editor, textvariable=self.var_step_comment)
        self.btn_apply_step = tk.Button(self.card_brain_editor, text="Apply", command=self._on_brain_apply_step)
        self.btn_test_editor_step = tk.Button(self.card_brain_editor, text="Test", command=self._on_brain_test_step)
        self.btn_clear_editor = tk.Button(self.card_brain_editor, text="Clear", command=self._clear_brain_editor)
    # ── Brain Sequencer Helpers & Event Handlers ───────────────────────

    def _insert_python_snippet(self, template: str):
        """Inserts snippet template into python editor at cursor."""
        self.txt_python_code.insert(tk.INSERT, template)
        self.txt_python_code.focus_set()
        self._update_python_syntax_status()

    def _on_quick_var_selected(self, event=None):
        """Inserts selected variable from quick dropdown into python editor."""
        val = self.var_quick_var.get()
        if val and val != "+ Insert Variable...":
            self._insert_python_snippet(val)
            self.var_quick_var.set("+ Insert Variable...")

    def _set_editor_mode(self, mode: str):
        """Switches between Visual Form and Custom Python Script editor modes."""
        self._current_editor_mode = mode
        if mode == "PYTHON":
            self.frame_visual_mode.pack_forget()
            self.frame_python_mode.pack(fill="both", expand=True, pady=2)
            self.btn_mode_vis.config(bg="#1e293b", fg=FG_MUTED)
            self.btn_mode_py.config(bg="#0284c7", fg="white")
            if self.var_step_type.get() != "PYTHON_SCRIPT":
                self.var_step_type.set("PYTHON_SCRIPT")
            self._update_python_syntax_status()
        else:
            self.frame_python_mode.pack_forget()
            self.frame_visual_mode.pack(fill="x", pady=2)
            self.btn_mode_vis.config(bg="#0284c7", fg="white")
            self.btn_mode_py.config(bg="#1e293b", fg=FG_MUTED)
            if self.var_step_type.get() == "PYTHON_SCRIPT":
                self.var_step_type.set("RUN_ABILITY")
            self._hide_autocomplete_popup()

    def _hide_autocomplete_popup(self, event=None):
        """Safely closes floating autocomplete popup if visible."""
        if hasattr(self, "_ac_popup") and self._ac_popup is not None:
            try:
                self._ac_popup.destroy()
            except Exception:
                pass
            self._ac_popup = None
            self._ac_listbox = None
            self._ac_prefix = None
            self._ac_matches = []

    def _show_autocomplete_popup(self, matches: List[str], prefix: str):
        """Displays floating dropdown listbox beneath cursor for live autocomplete."""
        self._ac_matches = matches
        self._ac_prefix = prefix

        if not hasattr(self, "_ac_popup") or self._ac_popup is None:
            self._ac_popup = tk.Toplevel(self.root)
            self._ac_popup.wm_overrideredirect(True)
            self._ac_popup.configure(bg="#2d3748")
            self._ac_listbox = tk.Listbox(
                self._ac_popup,
                bg="#1a202c",
                fg=ACCENT_CYAN,
                selectbackground="#2563eb",
                selectforeground="white",
                font=("Consolas", 9),
                relief="flat",
                highlightthickness=1,
                highlightbackground="#4a5568",
            )
            self._ac_listbox.pack(fill="both", expand=True)
            self._ac_listbox.bind("<Double-Button-1>", lambda e: self._insert_autocomplete())
        else:
            self._ac_listbox.delete(0, tk.END)

        for m in matches:
            self._ac_listbox.insert(tk.END, m)

        self._ac_listbox.selection_set(0)

        # Position popup near current text insertion point
        try:
            bbox = self.txt_python_code.bbox(tk.INSERT)
            if bbox:
                x, y, w, h = bbox
                root_x = self.txt_python_code.winfo_rootx() + x
                root_y = self.txt_python_code.winfo_rooty() + y + h + 2
                popup_h = min(180, len(matches) * 20 + 6)
                self._ac_popup.geometry(f"250x{popup_h}+{root_x}+{root_y}")
                self._ac_popup.lift()
        except Exception:
            pass

    def _on_python_code_key_release(self, event):
        """Validates AST syntax live and triggers autocomplete dropdown on typing."""
        self._update_python_syntax_status()

        # Ignore navigation and modifier keys
        if event.keysym in ("Up", "Down", "Left", "Right", "Return", "Tab", "Escape", "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R"):
            return

        # Determine current word prefix before cursor
        try:
            cur_idx = self.txt_python_code.index(tk.INSERT)
            line, col = cur_idx.split(".")
            line_str = self.txt_python_code.get(f"{line}.0", cur_idx)
            import re
            m = re.search(r"([a-zA-Z_][a-zA-Z0-9_]*)$", line_str)
            if m:
                word = m.group(1)
                if len(word) >= 2:
                    matches = [w for w in AUTOCOMPLETE_WORDS if w.lower().startswith(word.lower()) and w != word]
                    if matches:
                        self._show_autocomplete_popup(matches[:15], word)
                        return
            self._hide_autocomplete_popup()
        except Exception:
            self._hide_autocomplete_popup()

    def _on_python_tab(self, event):
        """Tab key inserts active autocomplete match or standard indentation."""
        if hasattr(self, "_ac_popup") and self._ac_popup is not None:
            self._insert_autocomplete()
            return "break"
        self.txt_python_code.insert(tk.INSERT, "    ")
        return "break"

    def _on_python_return(self, event):
        """Return key accepts autocomplete if popup is active."""
        if hasattr(self, "_ac_popup") and self._ac_popup is not None:
            self._insert_autocomplete()
            return "break"
        return None

    def _on_python_up(self, event):
        """Navigates autocomplete suggestions upward."""
        if hasattr(self, "_ac_popup") and self._ac_popup is not None:
            cur = self._ac_listbox.curselection()
            if cur and cur[0] > 0:
                self._ac_listbox.selection_clear(cur[0])
                self._ac_listbox.selection_set(cur[0] - 1)
                self._ac_listbox.see(cur[0] - 1)
            return "break"
        return None

    def _on_python_down(self, event):
        """Navigates autocomplete suggestions downward."""
        if hasattr(self, "_ac_popup") and self._ac_popup is not None:
            cur = self._ac_listbox.curselection()
            if cur and cur[0] < self._ac_listbox.size() - 1:
                self._ac_listbox.selection_clear(cur[0])
                self._ac_listbox.selection_set(cur[0] + 1)
                self._ac_listbox.see(cur[0] + 1)
            return "break"
        return None

    def _insert_autocomplete(self):
        """Inserts selected completion into text editor, replacing prefix."""
        if not hasattr(self, "_ac_listbox") or self._ac_listbox is None:
            return
        sel = self._ac_listbox.curselection()
        if not sel:
            return
        selected_text = self._ac_listbox.get(sel[0])
        prefix = getattr(self, "_ac_prefix", "") or ""

        try:
            cur_idx = self.txt_python_code.index(tk.INSERT)
            line, col = cur_idx.split(".")
            start_col = max(0, int(col) - len(prefix))
            start_idx = f"{line}.{start_col}"
            self.txt_python_code.delete(start_idx, cur_idx)
            self.txt_python_code.insert(start_idx, selected_text)
        except Exception:
            pass
        finally:
            self._hide_autocomplete_popup()
            self._update_python_syntax_status()

    def _update_python_syntax_status(self):
        """Pre-flight AST syntax check updating visual validation badge live."""
        try:
            code = self.txt_python_code.get("1.0", tk.END).strip()
            if not code:
                self.lbl_python_syntax.config(text="⚪ Empty Script", fg=FG_MUTED)
                return
            valid, msg = validate_python_syntax(code)
            if valid:
                self.lbl_python_syntax.config(text="🟢 Syntax Valid", fg=ACCENT_GREEN)
            else:
                # Truncate message for UI badge
                short_msg = msg if len(msg) < 45 else f"{msg[:42]}..."
                self.lbl_python_syntax.config(text=f"🔴 {short_msg}", fg=ACCENT_RED)
        except Exception:
            pass

    def _populate_target_dropdowns(self):
        abilities = [
            "collect_raw_data",
            "upgrade_building",
            "upgrade_troop",
            "upgrade_pet",
            "refill_resources",
            "dumping_farming",
            "wall_dump_only",
            "bb_farm_fill",
            "bb_farm_full",
            "recovery_reload",
        ]
        seq_files = self.engine.get_available_sequence_files()
        combined = abilities + [f for f in seq_files if f not in abilities]
        self.combo_step_target["values"] = combined
        self.combo_then_target["values"] = combined

    def _render_brain_steps_tree(self):
        for iid in self.tree_brain_steps.get_children():
            self.tree_brain_steps.delete(iid)

        steps = self.engine.brain_sequencer.steps
        type_icons = {
            "RUN_ABILITY": "🔨 RUN_ABILITY",
            "CONDITION_BRANCH": "🔀 CONDITION_BRANCH",
            "PYTHON_SCRIPT": "🐍 PYTHON_SCRIPT",
            "RUN_SEQUENCE": "📜 RUN_SEQUENCE",
            "WAIT_OS_CLOCK": "🕒 WAIT_OS_CLOCK",
            "DELAY": "⏳ DELAY",
            "JUMP_TO_STEP": "➡️ JUMP_TO_STEP",
            "LOG_MESSAGE": "📝 LOG_MESSAGE",
            "SET_VARIABLE": "🏷️ SET_VARIABLE",
            "INCREMENT_COUNTER": "🔢 INCREMENT_COUNTER",
            "CLICK": "🖱️ CLICK",
            "DOUBLE_CLICK": "🖱️ DOUBLE_CLICK",
            "RIGHT_CLICK": "🖱️ RIGHT_CLICK",
            "LONG_PRESS": "👆 LONG_PRESS",
            "DRAG": "↔️ DRAG",
            "PINCH_ZOOM": "🔍 PINCH_ZOOM",
            "PINCH_RESET_MAP": "🗺️ PINCH_RESET_MAP",
            "HOTKEY": "⌨️ HOTKEY",
            "CLICK_TEXT": "🔤 CLICK_TEXT",
            "CLICK_TEMPLATE": "🖼️ CLICK_TEMPLATE",
            "FIND_AND_CLICK": "🎯 FIND_AND_CLICK",
            "WAIT_FOR_PIXEL": "👁️ WAIT_FOR_PIXEL",
            "WAIT_FOR_PIXEL_DISAPPEAR": "💨 WAIT_FOR_PIXEL_DISAPPEAR",
            "DISMISS_MODALS": "🛡️ DISMISS_MODALS",
            "SCREENSHOT": "📸 SCREENSHOT",
            "DUMP_WALLS_BATCH": "🧱 DUMP_WALLS_BATCH",
            "BOOST_APPRENTICE": "🧙 BOOST_APPRENTICE",
            "BOOST_APPRENTICE_BUILDER": "🧙 BOOST_APPRENTICE_BUILDER",
            "CLEAR_OBSTACLES": "🌲 CLEAR_OBSTACLES",
            "COLLECT_LOOT_CART": "🛒 COLLECT_LOOT_CART",
            "COLLECT_LOOT_CART_AND_TREASURY": "🛒 COLLECT_LOOT_CART_AND_TREASURY",
            "CLOCK_TOWER_BOOST": "⏳ CLOCK_TOWER_BOOST",
            "ACTIVATE_CLOCK_TOWER_BOOST": "⏳ ACTIVATE_CLOCK_TOWER_BOOST",
            "SWITCH_ACCOUNT": "👥 SWITCH_ACCOUNT",
            "RELOAD_GAME": "🔄 RELOAD_GAME",
            "FOCUS_BLUESTACKS": "🪟 FOCUS_BLUESTACKS",
            "CLIPBOARD_PASTE": "📋 CLIPBOARD_PASTE",
            "BEEP": "🔔 BEEP",
            "TELEGRAM_ALERT": "✈️ TELEGRAM_ALERT",
            "TELEGRAM_NOTIFY": "✈️ TELEGRAM_NOTIFY",
            "TELEGRAM_SNAPSHOT": "📸 TELEGRAM_SNAPSHOT",
            "TELEGRAM_SEND_SNAPSHOT": "📸 TELEGRAM_SEND_SNAPSHOT",
            "RECOVERY_RELOAD": "🔄 RECOVERY_RELOAD",
            "STOP_ENGINE": "🛑 STOP_ENGINE",
        }
        for idx, s in enumerate(steps):
            active_txt = "✅ Yes" if s.enabled else "❌ No"
            t_icon = type_icons.get(s.step_type, s.step_type)
            tag = "disabled" if not s.enabled else ("even" if idx % 2 == 0 else "odd")

            self.tree_brain_steps.insert(
                "", "end", iid=str(s.id),
                values=(
                    s.id,
                    active_txt,
                    t_icon,
                    s.target or "-",
                    s.format_condition_summary(),
                    s.format_action_summary(),
                    s.comment or "-",
                ),
                tags=(tag,)
            )

    def _get_selected_step(self) -> Optional[BrainStep]:
        sel = self.tree_brain_steps.selection()
        if not sel:
            return None
        try:
            step_id = int(sel[0])
            for s in self.engine.brain_sequencer.steps:
                if s.id == step_id:
                    return s
        except Exception:
            pass
        return None

    def _get_selected_steps(self) -> List[BrainStep]:
        sel = self.tree_brain_steps.selection()
        if not sel:
            return []
        res = []
        for item in sel:
            try:
                sid = int(item)
                step = next((s for s in self.engine.brain_sequencer.steps if s.id == sid), None)
                if step:
                    res.append(step)
            except Exception:
                pass
        return res

    def _get_selected_step_ids(self) -> List[int]:
        return [s.id for s in self._get_selected_steps()]

    def _on_brain_step_select(self, event=None):
        sel = self.tree_brain_steps.selection()
        if len(sel) == 1:
            step = self._get_selected_step()
            if step:
                self._load_step_into_editor(step)
                self._update_selected_step_card(step)
        elif len(sel) > 1:
            self._update_selected_step_card(None)
            if hasattr(self, "lbl_editor_title"):
                self.lbl_editor_title.config(
                    text=f"Selected {len(sel)} Steps — Use Delete, Duplicate, Move, or Toggle Active on group"
                )
        else:
            self._update_selected_step_card(None)

    def _on_else_action_changed(self, event=None):
        """Shows ELSE Jump To only when ELSE Action is JUMP_TO_STEP; otherwise hides it."""
        if hasattr(self, "lbl_else_jump") and hasattr(self, "ent_else_jump"):
            if self.var_else_type.get() == "JUMP_TO_STEP":
                self.lbl_else_jump.pack(side="left", padx=(0, 2))
                self.ent_else_jump.pack(side="left")
            else:
                self.lbl_else_jump.pack_forget()
                self.ent_else_jump.pack_forget()
                self.var_else_jump.set("")

    def _load_step_into_editor(self, step: BrainStep):
        self._editing_step_id = step.id
        self.lbl_editor_title.config(text=f"Editing Step #{step.id}: {step.name or step.step_type}")
        self.var_step_name.set(step.name)
        self.var_step_type.set(step.step_type)
        self.var_step_enabled.set(step.enabled)
        self.var_step_target.set(step.target)
        self.var_step_comment.set(step.comment)

        if step.step_type == "PYTHON_SCRIPT":
            self._set_editor_mode("PYTHON")
            self.txt_python_code.delete("1.0", tk.END)
            self.txt_python_code.insert("1.0", step.python_code or "")
            self._update_python_syntax_status()
            return

        self._set_editor_mode("VISUAL")

        # Condition
        if step.condition:
            self.var_cond_enabled.set(True)
            self.var_cond_var1.set(step.condition.get("variable", "workable_free_builders"))
            self.combo_cond_var1.set(step.condition.get("variable", "workable_free_builders"))
            self.var_cond_op1.set(step.condition.get("operator", "=="))
            self.var_cond_val1.set(str(step.condition.get("value", "0")))
            if step.condition.get("variable2"):
                self.var_cond_logic.set(step.condition.get("logic", "AND"))
                self.var_cond_var2.set(step.condition.get("variable2", ""))
                self.var_cond_op2.set(step.condition.get("operator2", "=="))
                self.var_cond_val2.set(str(step.condition.get("value2", "")))
            else:
                self.var_cond_var2.set("")
                self.var_cond_op2.set("is_true")
                self.var_cond_val2.set("")
        else:
            self.var_cond_enabled.set(step.step_type == "CONDITION_BRANCH")

        # Then Action
        if step.then_action:
            self.var_then_type.set(step.then_action.get("type", "RUN_ABILITY"))
            self.var_then_target.set(step.then_action.get("target", ""))
            self.var_then_jump.set(str(step.then_action.get("jump_to") or ""))
        else:
            self.var_then_type.set("RUN_ABILITY")
            self.var_then_target.set("")
            self.var_then_jump.set("")

        # Else Action
        if step.else_action:
            self.var_else_type.set(step.else_action.get("type", "CONTINUE"))
            self.var_else_jump.set(str(step.else_action.get("jump_to") or step.else_action.get("target") or ""))
        else:
            self.var_else_type.set("CONTINUE")
            self.var_else_jump.set("")
        self._on_else_action_changed()

        self._on_brain_step_type_changed()

    def _clear_brain_editor(self):
        self._editing_step_id = None
        next_id = len(self.engine.brain_sequencer.steps) + 1
        self.lbl_editor_title.config(text=f"New Step #{next_id} — Fill details and click 'Apply & Save'")
        self.var_step_name.set("")
        self.var_step_type.set("RUN_ABILITY")
        self.var_step_enabled.set(True)
        self.var_step_target.set("collect_raw_data")
        self.var_step_comment.set("")
        self.var_cond_enabled.set(False)
        self.var_cond_var1.set("workable_free_builders")
        self.var_cond_op1.set(">")
        self.var_cond_val1.set("0")
        self.var_cond_logic.set("AND")
        self.var_cond_var2.set("")
        self.var_then_type.set("RUN_ABILITY")
        self.var_then_target.set("")
        self.var_then_jump.set("")
        self.var_else_type.set("CONTINUE")
        self.var_else_jump.set("")
        self._on_else_action_changed()
        self.txt_python_code.delete("1.0", tk.END)
        self.txt_python_code.insert("1.0", "# Custom Python Logic\nif gold_resource >= 8000000 and elixir_resource >= 9000000:\n    run_ability('dumping_farming')\n    jump(1)\n")
        self._set_editor_mode("VISUAL")
        self._on_brain_step_type_changed()

    def _on_brain_step_type_changed(self, event=None):
        stype = self.var_step_type.get()
        if stype == "PYTHON_SCRIPT":
            if getattr(self, "_current_editor_mode", "VISUAL") != "PYTHON":
                self._set_editor_mode("PYTHON")
            return
        elif getattr(self, "_current_editor_mode", "VISUAL") == "PYTHON":
            self._set_editor_mode("VISUAL")

        if stype == "RUN_ABILITY":
            self.lbl_target_hint.config(text="Select ability from sequences/abilities/")
            self.btn_browse_seq.config(state="normal")
        elif stype == "RUN_SEQUENCE":
            self.lbl_target_hint.config(text="Select custom .json sequence from sequences/")
            self.btn_browse_seq.config(state="normal")
        elif stype == "CONDITION_BRANCH":
            self.lbl_target_hint.config(text="Evaluates condition below; executes THEN or ELSE action")
            self.var_cond_enabled.set(True)
        elif stype == "WAIT_OS_CLOCK":
            self.lbl_target_hint.config(text="Puts brain in idle wait until exact OS Clock timer ping")
        elif stype == "DELAY":
            self.lbl_target_hint.config(text="Seconds to pause (e.g. 5.0)")
        elif stype == "JUMP_TO_STEP":
            self.lbl_target_hint.config(text="Step # to jump to (e.g. 1)")
        elif stype == "LOG_MESSAGE":
            self.lbl_target_hint.config(text="Message string to log in Brain Log")
        elif stype in ("RECOVERY_RELOAD", "RELOAD_GAME"):
            self.lbl_target_hint.config(text="Runs BlueStacks game reload / recovery routine")
        elif stype == "STOP_ENGINE":
            self.lbl_target_hint.config(text="Stops the 24/7 autonomous loop cleanly")
        elif stype in ("CLICK", "DOUBLE_CLICK", "LONG_PRESS"):
            self.lbl_target_hint.config(text="Mouse action: coordinates e.g. '850, 420'")
        elif stype == "DRAG":
            self.lbl_target_hint.config(text="Swipe action: 'x1, y1, x2, y2, duration'")
        elif stype == "HOTKEY":
            self.lbl_target_hint.config(text="Keyboard hotkey: e.g. 'esc', 'ctrl+-', 'enter'")
        elif stype == "BEEP":
            self.lbl_target_hint.config(text="Audio alert: 'info', 'warning', 'critical', 'success'")
        elif stype in ("TELEGRAM_NOTIFY", "TELEGRAM_SNAPSHOT"):
            self.lbl_target_hint.config(text="Telegram alert: message string or photo caption")
        else:
            self.lbl_target_hint.config(text=f"Atomic action: {stype}")

    def _on_browse_sequence_file(self):
        initial_dir = getattr(self.engine.flow_map, "sequences_dir", "sequences")
        path = filedialog.askopenfilename(
            title="Select Sequence JSON",
            initialdir=initial_dir,
            filetypes=[("JSON Sequences", "*.json"), ("All Files", "*.*")],
            parent=self.root
        )
        if path:
            try:
                rel = os.path.relpath(path, initial_dir).replace("\\", "/")
                self.var_step_target.set(rel)
            except Exception:
                self.var_step_target.set(os.path.basename(path))

    def _on_brain_apply_step(self):
        stype = self.var_step_type.get()
        is_python_mode = (getattr(self, "_current_editor_mode", "VISUAL") == "PYTHON") or (stype == "PYTHON_SCRIPT")

        if is_python_mode:
            stype = "PYTHON_SCRIPT"
            py_code = self.txt_python_code.get("1.0", tk.END).strip()
            if not py_code:
                messagebox.showwarning("Empty Script", "Please enter Python code for this step.", parent=self.root)
                return
            valid, err_msg = validate_python_syntax(py_code)
            if not valid:
                messagebox.showerror(
                    "Python Syntax Error",
                    f"Cannot save step with Python syntax error:\n\n{err_msg}\n\nPlease fix the error before saving.",
                    parent=self.root
                )
                return

            first_line = py_code.splitlines()[0] if py_code else "Python Script"
            step_name = self.var_step_name.get().strip() or f"Script: {first_line[:24]}"
            target = "(Python Script)"
            step_dict = {
                "name": step_name,
                "enabled": self.var_step_enabled.get(),
                "step_type": "PYTHON_SCRIPT",
                "target": target,
                "python_code": py_code,
                "condition": None,
                "then_action": None,
                "else_action": None,
                "comment": self.var_step_comment.get().strip(),
            }
        else:
            target = self.var_step_target.get().strip()

            # Build condition dict
            cond_dict = None
            if self.var_cond_enabled.get() or stype == "CONDITION_BRANCH":
                cond_dict = {
                    "variable": self.var_cond_var1.get().strip(),
                    "operator": self.var_cond_op1.get().strip(),
                    "value": self.var_cond_val1.get().strip(),
                }
                v2 = self.var_cond_var2.get().strip()
                if v2:
                    cond_dict["logic"] = self.var_cond_logic.get().strip()
                    cond_dict["variable2"] = v2
                    cond_dict["operator2"] = self.var_cond_op2.get().strip()
                    cond_dict["value2"] = self.var_cond_val2.get().strip()

            # Build then action dict
            then_dict = None
            if stype == "CONDITION_BRANCH" or self.var_then_target.get().strip() or self.var_then_jump.get().strip():
                then_dict = {
                    "type": self.var_then_type.get().strip(),
                    "target": self.var_then_target.get().strip(),
                }
                j = self.var_then_jump.get().strip()
                if j:
                    try:
                        then_dict["jump_to"] = int(j)
                    except ValueError:
                        then_dict["jump_to"] = j

            # Build else action dict
            else_dict = None
            if self.var_else_type.get() != "CONTINUE" or self.var_else_jump.get().strip():
                else_dict = {
                    "type": self.var_else_type.get().strip(),
                }
                ej = self.var_else_jump.get().strip()
                if ej:
                    try:
                        else_dict["jump_to"] = int(ej)
                    except ValueError:
                        else_dict["jump_to"] = ej

            step_dict = {
                "name": self.var_step_name.get().strip(),
                "enabled": self.var_step_enabled.get(),
                "step_type": stype,
                "target": target,
                "condition": cond_dict,
                "then_action": then_dict,
                "else_action": else_dict,
                "comment": self.var_step_comment.get().strip(),
            }

        if self._editing_step_id is not None:
            ok = self.engine.brain_sequencer.update_step(self._editing_step_id, step_dict)
            if ok:
                self._render_brain_steps_tree()
                self.tree_brain_steps.selection_set(str(self._editing_step_id))
                messagebox.showinfo("Saved", f"Step #{self._editing_step_id} updated successfully!", parent=self.root)
            else:
                messagebox.showerror("Error", f"Could not find Step #{self._editing_step_id} to update.", parent=self.root)
        else:
            new_step = self.engine.brain_sequencer.add_step(step_dict)
            self._render_brain_steps_tree()
            self.tree_brain_steps.selection_set(str(new_step.id))
            self._editing_step_id = new_step.id
            self.lbl_editor_title.config(text=f"Editing Step #{new_step.id}: {new_step.name or new_step.step_type}")
            messagebox.showinfo("Step Added", f"Added new Step #{new_step.id} to master sequence!", parent=self.root)

    def _on_brain_add_step(self):
        self._clear_brain_editor()
        self._open_brain_step_dialog(step=None)

    def _on_brain_edit_step(self):
        step = self._get_selected_step()
        if step:
            self._load_step_into_editor(step)
            self._open_brain_step_dialog(step=step)
        else:
            messagebox.showwarning("No Selection", "Please select a step in the tree above to edit.", parent=self.root)

    def _on_brain_delete_step(self):
        sel_ids = self._get_selected_step_ids()
        if not sel_ids:
            messagebox.showwarning("No Selection", "Please select one or more steps to delete.", parent=self.root)
            return

        count = len(sel_ids)
        if count == 1:
            step = next((s for s in self.engine.brain_sequencer.steps if s.id == sel_ids[0]), None)
            name = f"Step #{sel_ids[0]} ({step.name or step.step_type})" if step else f"Step #{sel_ids[0]}"
            prompt = f"Are you sure you want to delete {name}?"
        else:
            prompt = f"Are you sure you want to delete {count} selected steps?"

        ans = messagebox.askyesno("Confirm Delete", prompt, parent=self.root)
        if not ans:
            return

        ok, broken_alerts, adjusted_count = self.engine.brain_sequencer.delete_steps(sel_ids)
        if ok:
            self._clear_brain_editor()
            self._render_brain_steps_tree()

            if adjusted_count > 0:
                self.engine._log(f"🔄 [Smart Jump] Auto-adjusted {adjusted_count} jump target(s) after step deletion.")

            if broken_alerts:
                msg = (
                    f"⚠️ Safety Alert: {len(broken_alerts)} jump target(s) were pointing to deleted step(s)!\n\n"
                    + "\n".join(f"• {a}" for a in broken_alerts[:8])
                )
                if len(broken_alerts) > 8:
                    msg += f"\n...and {len(broken_alerts) - 8} more."
                msg += "\n\nThese jump targets have been marked broken or reset. Please review your sequence."
                messagebox.showwarning("⚠️ Jump Target Broken", msg, parent=self.root)

            children = self.tree_brain_steps.get_children()
            if children:
                min_del = min(sel_ids)
                next_target = str(min(min_del, len(children)))
                if next_target in children:
                    self.tree_brain_steps.selection_set(next_target)

    def _on_brain_move_step(self, direction: str):
        sel_ids = self._get_selected_step_ids()
        if not sel_ids:
            messagebox.showwarning("No Selection", "Please select one or more steps to move.", parent=self.root)
            return
        ok = self.engine.brain_sequencer.move_steps(sel_ids, direction)
        if ok:
            shift = -1 if direction == "up" else 1
            new_ids = [str(sid + shift) for sid in sel_ids]
            self._render_brain_steps_tree()
            valid_new = [iid for iid in new_ids if iid in self.tree_brain_steps.get_children()]
            if valid_new:
                self.tree_brain_steps.selection_set(valid_new)
                self.tree_brain_steps.see(valid_new[0])

    def _on_brain_duplicate_step(self):
        sel_ids = self._get_selected_step_ids()
        if not sel_ids:
            messagebox.showwarning("No Selection", "Please select one or more steps to duplicate.", parent=self.root)
            return
        new_steps = self.engine.brain_sequencer.duplicate_steps(sel_ids)
        if new_steps:
            self._render_brain_steps_tree()
            new_iids = [str(s.id) for s in new_steps]
            self.tree_brain_steps.selection_set(new_iids)
            if new_iids:
                self.tree_brain_steps.see(new_iids[-1])
            self.engine._log(f"📋 Duplicated {len(new_steps)} step(s).")

    def _on_brain_toggle_active_step(self):
        sel_ids = self._get_selected_step_ids()
        if not sel_ids:
            messagebox.showwarning("No Selection", "Please select one or more steps to toggle.", parent=self.root)
            return
        self.engine.brain_sequencer.toggle_steps_enabled(sel_ids)
        self._render_brain_steps_tree()
        self.tree_brain_steps.selection_set([str(sid) for sid in sel_ids])

    def _on_brain_select_all(self, event=None):
        children = self.tree_brain_steps.get_children()
        if children:
            self.tree_brain_steps.selection_set(children)
        return "break"

    def _show_brain_tree_context_menu(self, event):
        item = self.tree_brain_steps.identify_row(event.y)
        if item:
            curr_sel = self.tree_brain_steps.selection()
            if item not in curr_sel:
                self.tree_brain_steps.selection_set(item)

        sel = self.tree_brain_steps.selection()
        if not sel:
            return

        cnt = len(sel)
        menu = tk.Menu(self.root, tearoff=0, bg=BG_CARD, fg="#ffffff", activebackground="#0284c7", activeforeground="#ffffff")
        if cnt == 1:
            menu.add_command(label="✏️ Edit Step", command=self._on_brain_edit_step)
        menu.add_command(label=f"⚡ Toggle Active ({cnt} selected)", command=self._on_brain_toggle_active_step)
        menu.add_command(label=f"📋 Duplicate ({cnt} selected)", command=self._on_brain_duplicate_step)
        menu.add_command(label=f"🗑️ Delete ({cnt} selected)", command=self._on_brain_delete_step)
        menu.add_separator()
        menu.add_command(label="▲ Move Up", command=lambda: self._on_brain_move_step("up"))
        menu.add_command(label="▼ Move Down", command=lambda: self._on_brain_move_step("down"))
        menu.add_separator()
        menu.add_command(label="🔍 Select All (Ctrl+A)", command=self._on_brain_select_all)
        if cnt == 1:
            menu.add_command(label="▶ Test Step", command=self._on_brain_test_step)

        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _on_brain_test_step(self):
        is_python_mode = (getattr(self, "_current_editor_mode", "VISUAL") == "PYTHON") or (self.var_step_type.get() == "PYTHON_SCRIPT")

        if is_python_mode:
            py_code = self.txt_python_code.get("1.0", tk.END).strip()
            if not py_code:
                messagebox.showwarning("Empty Script", "Please enter Python code before testing.", parent=self.root)
                return
            valid, err = validate_python_syntax(py_code)
            if not valid:
                messagebox.showerror("Syntax Error", f"Cannot test script with syntax error:\n\n{err}", parent=self.root)
                return

            step_id = self._editing_step_id or 1
            step = BrainStep(
                id=step_id,
                name=self.var_step_name.get().strip() or "Python Test Step",
                enabled=self.var_step_enabled.get(),
                step_type="PYTHON_SCRIPT",
                python_code=py_code,
            )
            ctx = self.engine.brain_sequencer.build_runtime_context(self.engine)
            ok, outcome, jump = self.engine.brain_sequencer.execute_single_step(step, self.engine, context=ctx)

            if self._editing_step_id:
                self._highlight_sequencer_step(step_id, "running")
                self.root.after(1500, lambda: self._highlight_sequencer_step(step_id, "done"))

            report = [
                f"Step ID: #{step.id} ({step.name})",
                f"Type: 🐍 PYTHON_SCRIPT",
                f"Result: {'SUCCESS ✅' if ok else 'FAILED ❌'}",
                f"Outcome: {outcome}",
                f"Jump Target: {f'Step #{jump}' if jump else 'None'}",
                "",
                "Live Runtime Context Snapshot:",
                f"  • gold_resource: {ctx.get('gold_resource', 0):,}",
                f"  • elixir_resource: {ctx.get('elixir_resource', 0):,}",
                f"  • dark_elixir_resource: {ctx.get('dark_elixir_resource', 0):,}",
                f"  • workable_free_builders: {ctx.get('workable_free_builders', 0)}",
                f"  • lab_idle: {ctx.get('lab_idle', False)}",
                f"  • pet_idle: {ctx.get('pet_idle', False)}",
            ]
            messagebox.showinfo("Python Step Test Result", "\n".join(report), parent=self.root)
            return

        step = self._get_selected_step()
        if not step:
            # Check if there is an unsaved step in editor
            stype = self.var_step_type.get()
            step = BrainStep(
                id=self._editing_step_id or 1,
                name=self.var_step_name.get().strip(),
                enabled=self.var_step_enabled.get(),
                step_type=stype,
                target=self.var_step_target.get().strip(),
            )
            if self.var_cond_enabled.get() or stype == "CONDITION_BRANCH":
                step.condition = {
                    "variable": self.var_cond_var1.get().strip(),
                    "operator": self.var_cond_op1.get().strip(),
                    "value": self.var_cond_val1.get().strip(),
                }
                v2 = self.var_cond_var2.get().strip()
                if v2:
                    step.condition["logic"] = self.var_cond_logic.get().strip()
                    step.condition["variable2"] = v2
                    step.condition["operator2"] = self.var_cond_op2.get().strip()
                    step.condition["value2"] = self.var_cond_val2.get().strip()
            if self.var_then_target.get().strip() or self.var_then_jump.get().strip():
                step.then_action = {
                    "type": self.var_then_type.get().strip(),
                    "target": self.var_then_target.get().strip(),
                    "jump_to": self.var_then_jump.get().strip(),
                }

        ctx = self.engine.brain_sequencer.build_runtime_context(self.engine)
        cond_met = self.engine.brain_sequencer.evaluate_condition(step, ctx)
        ok, outcome, jump = self.engine.brain_sequencer.execute_single_step(step, self.engine, context=ctx)

        # Highlight in treeview
        self._highlight_sequencer_step(step.id, "running")
        self.root.after(1500, lambda: self._highlight_sequencer_step(step.id, "done"))

        report = [
            f"Step ID: #{step.id} ({step.name or step.step_type})",
            f"Type: {step.step_type}",
            f"Condition: {step.format_condition_summary()}",
            f"Condition Met: {'TRUE ✅' if cond_met else 'FALSE ❌'}",
            f"Action Result: {'SUCCESS ✅' if ok else 'FAILED / SKIPPED ⚠️'}",
            f"Outcome: {outcome}",
            f"Jump Target: {f'Step #{jump}' if jump else 'None'}",
        ]
        messagebox.showinfo("Step Test Result", "\n".join(report), parent=self.root)

    def _on_brain_save_sequence(self):
        self.engine.brain_sequencer.save()
        messagebox.showinfo(
            "Saved",
            f"Master Brain Sequence saved successfully!\n\nFile: {self.engine.brain_sequencer.sequence_file}\nSteps: {len(self.engine.brain_sequencer.steps)}",
            parent=self.root
        )

    def _on_brain_load_sequence(self):
        path = filedialog.askopenfilename(
            title="Load Master Brain Sequence",
            initialdir="config",
            filetypes=[("JSON Sequences", "*.json"), ("All Files", "*.*")],
            parent=self.root
        )
        if path:
            self.engine.brain_sequencer.load(path)
            self._clear_brain_editor()
            self._render_brain_steps_tree()
            self.lbl_brain_seq_file.config(text=os.path.basename(path))
            messagebox.showinfo("Loaded", f"Loaded sequence from {path} with {len(self.engine.brain_sequencer.steps)} steps.", parent=self.root)

    def _on_brain_reset_default(self):
        ans = messagebox.askyesno(
            "Reset to Factory Default",
            "Are you sure you want to reset the master brain sequence back to the factory default 8-step autonomous layout?",
            parent=self.root
        )
        if ans:
            self.engine.brain_sequencer.reset_to_factory_default()
            self._clear_brain_editor()
            self._render_brain_steps_tree()
            messagebox.showinfo("Reset Complete", "Master brain sequence restored to factory default.", parent=self.root)

    def _on_sequencer_step_event(self, step_id: int, step: Any, status: str):
        try:
            self.root.after_idle(lambda: self._highlight_sequencer_step(step_id, status))
        except Exception:
            pass

    def _highlight_sequencer_step(self, step_id: int, status: str):
        if not hasattr(self, "tree_brain_steps"):
            return
        for iid in self.tree_brain_steps.get_children():
            if str(iid) == str(step_id):
                if status == "running":
                    self.tree_brain_steps.item(iid, tags=("running",))
                    self.tree_brain_steps.see(iid)
                else:
                    self.tree_brain_steps.item(iid, tags=("even" if int(step_id) % 2 == 0 else "odd",))
                break

    def _open_brain_step_dialog(self, step: Optional[BrainStep] = None, insert_after_id: Optional[int] = None):
        """Dedicated, beautiful Autoclicker-style modal dialog for adding or editing a BrainStep."""
        dlg = tk.Toplevel(self.root)
        is_new = step is None
        title = "Add Brain Step" if is_new else f"Edit Step #{step.id}: {step.name or step.step_type}"
        dlg.title(title)
        dlg.geometry("740x720")
        dlg.minsize(680, 620)
        dlg.resizable(True, True)
        dlg.configure(bg=BG_DARK)
        dlg.grab_set()

        # Dialog StringVars
        var_name = tk.StringVar(value=step.name if step else "")
        var_enabled = tk.BooleanVar(value=step.enabled if step else True)
        var_stype = tk.StringVar(value=step.step_type if step else "RUN_ABILITY")
        var_target = tk.StringVar(value=step.target if step else "collect_raw_data")
        var_comment = tk.StringVar(value=step.comment if step else "")

        # Condition StringVars
        cond = (step.condition or {}) if step else {}
        var_cond_en = tk.BooleanVar(value=bool(cond) or (step is not None and step.step_type == "CONDITION_BRANCH"))
        var_cvar1 = tk.StringVar(value=cond.get("variable", "workable_free_builders"))
        var_cop1 = tk.StringVar(value=cond.get("operator", ">"))
        var_cval1 = tk.StringVar(value=str(cond.get("value", "0")))
        var_clogic = tk.StringVar(value=cond.get("logic", "AND"))
        var_cvar2 = tk.StringVar(value=cond.get("variable2", ""))
        var_cop2 = tk.StringVar(value=cond.get("operator2", "=="))
        var_cval2 = tk.StringVar(value=str(cond.get("value2", "")))

        # Routing StringVars
        then_d = (step.then_action or {}) if step else {}
        var_ttype = tk.StringVar(value=then_d.get("type", "RUN_ABILITY"))
        var_ttarget = tk.StringVar(value=then_d.get("target", "upgrade_building"))
        var_tjump = tk.StringVar(value=str(then_d.get("jump_to", "1")) if then_d.get("jump_to") is not None else "")

        else_d = (step.else_action or {}) if step else {}
        var_etype = tk.StringVar(value=else_d.get("type", "CONTINUE"))
        var_ejump = tk.StringVar(value=str(else_d.get("jump_to", "")) if else_d.get("jump_to") is not None else "")

        # Pinned Bottom Bar
        btm_bar = tk.Frame(dlg, bg=BG_CARD, padx=12, pady=10, highlightbackground="#2d3545", highlightthickness=1)
        btm_bar.pack(side="bottom", fill="x")

        # Notebook with 3 clean tabs
        nb = ttk.Notebook(dlg)
        nb.pack(side="top", fill="both", expand=True, padx=8, pady=(8, 4))

        tab_action = tk.Frame(nb, bg=BG_CARD, padx=12, pady=10)
        tab_cond = tk.Frame(nb, bg=BG_CARD, padx=12, pady=10)
        tab_py = tk.Frame(nb, bg=BG_CARD, padx=12, pady=10)

        nb.add(tab_action, text="🎯 Action & Timing")
        nb.add(tab_cond, text="⚡ IF / ELSE Logic")
        nb.add(tab_py, text="🐍 Custom Python Script")

        # ── TAB 1: Action & Timing ──────────────────────────────────────────
        r1 = tk.Frame(tab_action, bg=BG_CARD)
        r1.pack(fill="x", pady=(0, 8))
        tk.Label(r1, text="Step Name:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 6))
        ent_name = tk.Entry(r1, textvariable=var_name, bg=BG_INPUT, fg="#ffffff", insertbackground="white", font=("Segoe UI", 9), width=28)
        ent_name.pack(side="left", padx=(0, 14))

        chk_en = tk.Checkbutton(
            r1, text="Active (Enabled in Sequence)", variable=var_enabled,
            bg=BG_CARD, fg=ACCENT_GREEN, selectcolor=BG_INPUT,
            activebackground=BG_CARD, activeforeground=ACCENT_GREEN, font=("Segoe UI", 9, "bold")
        )
        chk_en.pack(side="left")

        r2 = tk.Frame(tab_action, bg=BG_CARD)
        r2.pack(fill="x", pady=(0, 8))
        tk.Label(r2, text="Action Type:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 6))
        combo_type = ttk.Combobox(r2, textvariable=var_stype, values=AVAILABLE_STEP_TYPES, state="readonly", width=22)
        combo_type.pack(side="left", padx=(0, 10))

        param_card = tk.LabelFrame(tab_action, text="⚙️ Action Parameters", bg=BG_CARD, fg=ACCENT_CYAN, padx=10, pady=8)
        param_card.pack(fill="both", expand=True, pady=(0, 8))

        def _rebuild_param_ui(*args):
            for child in param_card.winfo_children():
                child.destroy()

            stype = var_stype.get()
            if stype == "RUN_ABILITY":
                tk.Label(param_card, text="Select Pre-Built Ability Subroutine:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                p_row = tk.Frame(param_card, bg=BG_CARD)
                p_row.pack(fill="x", pady=2)
                abilities = [
                    "collect_raw_data", "upgrade_building", "upgrade_troop", "upgrade_pet",
                    "refill_resources", "dumping_farming", "wall_dump_only",
                    "bb_farm_fill", "bb_farm_full", "recovery_reload"
                ]
                cb = ttk.Combobox(p_row, textvariable=var_target, values=abilities, width=28)
                cb.pack(side="left", padx=(0, 8))
                def _browse_ability():
                    f = filedialog.askopenfilename(initialdir="sequences/abilities", filetypes=[("JSON", "*.json")], parent=dlg)
                    if f:
                        var_target.set(os.path.splitext(os.path.basename(f))[0])
                tk.Button(p_row, text="Browse Abilities...", command=_browse_ability, bg="#334155", fg="white", font=("Segoe UI", 8), relief="flat", padx=8, pady=2).pack(side="left")

                hint_lbl = tk.Label(param_card, text="Runs the complete ability with automatic error handling, return-to-home, and logging.", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8))
                hint_lbl.pack(anchor="w", pady=(6, 2))

            elif stype == "RUN_SEQUENCE":
                tk.Label(param_card, text="Select Autoclicker Sequence (.json):", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                p_row = tk.Frame(param_card, bg=BG_CARD)
                p_row.pack(fill="x", pady=2)
                seq_files = self.engine.get_available_sequence_files()
                cb = ttk.Combobox(p_row, textvariable=var_target, values=seq_files, width=32)
                cb.pack(side="left", padx=(0, 8))
                def _browse_seq():
                    f = filedialog.askopenfilename(initialdir="sequences", filetypes=[("JSON", "*.json")], parent=dlg)
                    if f:
                        try:
                            rel = os.path.relpath(f, "sequences").replace("\\", "/")
                            var_target.set(rel)
                        except Exception:
                            var_target.set(os.path.basename(f))
                tk.Button(p_row, text="Browse Sequences...", command=_browse_seq, bg="#334155", fg="white", font=("Segoe UI", 8), relief="flat", padx=8, pady=2).pack(side="left")

            elif stype in ("CLICK", "DOUBLE_CLICK", "RIGHT_CLICK", "LONG_PRESS"):
                tk.Label(param_card, text=f"Target Screen Coordinates (X, Y) for {stype}:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                p_row = tk.Frame(param_card, bg=BG_CARD)
                p_row.pack(fill="x", pady=2)
                tk.Entry(p_row, textvariable=var_target, bg=BG_INPUT, fg="white", insertbackground="white", font=("Segoe UI", 9), width=24).pack(side="left", padx=(0, 8))
                def _pick_screen():
                    dlg.withdraw()
                    def on_coord_picked(x, y):
                        dlg.deiconify()
                        dlg.lift()
                        var_target.set(f"{x}, {y}")
                    if PositionPicker:
                        PositionPicker(self.root, on_coord_picked)
                    else:
                        dlg.deiconify()
                tk.Button(p_row, text="🎯 Pick from Screen", command=_pick_screen, bg="#3b82f6", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=2).pack(side="left")
                tk.Label(param_card, text="Click 'Pick from Screen' to temporarily hide this dialog and click anywhere on BlueStacks.", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(anchor="w", pady=(6, 2))

            elif stype == "DRAG":
                tk.Label(param_card, text="Drag Swipe Path (x1, y1, x2, y2, duration):", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                p_row = tk.Frame(param_card, bg=BG_CARD)
                p_row.pack(fill="x", pady=2)
                tk.Entry(p_row, textvariable=var_target, bg=BG_INPUT, fg="white", insertbackground="white", font=("Segoe UI", 9), width=32).pack(side="left", padx=(0, 8))
                def _pick_drag():
                    dlg.withdraw()
                    def on_drag_done(x1, y1, x2, y2):
                        dlg.deiconify()
                        dlg.lift()
                        var_target.set(f"{x1}, {y1}, {x2}, {y2}, 0.5")
                    if DragPicker:
                        DragPicker(self.root, on_drag_done)
                    else:
                        dlg.deiconify()
                tk.Button(p_row, text="↔️ Pick Drag Vector", command=_pick_drag, bg="#3b82f6", fg="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=10, pady=2).pack(side="left")

            elif stype == "WAIT_OS_CLOCK":
                tk.Label(param_card, text="Target Upgrade Queue to Sleep Until:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                cb = ttk.Combobox(param_card, textvariable=var_target, values=["any_earliest", "builder", "lab", "pet", "grand_warden"], width=24)
                cb.pack(anchor="w", pady=2)
                tk.Label(param_card, text="Puts the autonomous engine to sleep until the exact second the chosen timer finishes.", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(anchor="w", pady=(4, 2))

            elif stype == "DELAY":
                tk.Label(param_card, text="Delay Duration (seconds):", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                tk.Entry(param_card, textvariable=var_target, bg=BG_INPUT, fg="white", insertbackground="white", font=("Segoe UI", 9), width=16).pack(anchor="w", pady=2)

            elif stype == "JUMP_TO_STEP":
                tk.Label(param_card, text="Jump Target Step Number (#):", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                tk.Entry(param_card, textvariable=var_target, bg=BG_INPUT, fg="white", insertbackground="white", font=("Segoe UI", 9), width=10).pack(anchor="w", pady=2)

            elif stype == "SWITCH_ACCOUNT":
                tk.Label(param_card, text="Supercell ID Account Slot Number (1-5):", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                ttk.Combobox(param_card, textvariable=var_target, values=["1", "2", "3", "4", "5"], width=10).pack(anchor="w", pady=2)

            elif stype == "HOTKEY":
                tk.Label(param_card, text="Keyboard Key Combination (e.g. esc, ctrl+-, enter, space):", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                tk.Entry(param_card, textvariable=var_target, bg=BG_INPUT, fg="white", insertbackground="white", font=("Segoe UI", 9), width=24).pack(anchor="w", pady=2)

            elif stype == "BEEP":
                tk.Label(param_card, text="Alert Sound Tone:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                ttk.Combobox(param_card, textvariable=var_target, values=["info", "warning", "critical", "success"], width=16).pack(anchor="w", pady=2)

            elif stype in ("LOG_MESSAGE", "TELEGRAM_NOTIFY", "TELEGRAM_SNAPSHOT"):
                tk.Label(param_card, text="Message Text / Caption:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                tk.Entry(param_card, textvariable=var_target, bg=BG_INPUT, fg="white", insertbackground="white", font=("Segoe UI", 9), width=48).pack(anchor="w", pady=2)

            elif stype in ("SET_VARIABLE", "INCREMENT_COUNTER"):
                tk.Label(param_card, text="Target Variable Name:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                tk.Entry(param_card, textvariable=var_target, bg=BG_INPUT, fg="white", insertbackground="white", font=("Segoe UI", 9), width=28).pack(anchor="w", pady=2)

            elif stype == "PYTHON_SCRIPT":
                tk.Label(param_card, text="Python Script Step", bg=BG_CARD, fg=ACCENT_CYAN, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                tk.Label(param_card, text="Switch to Tab 3 '🐍 Custom Python Script' to write and test your python block.", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(anchor="w", pady=2)

            else:
                tk.Label(param_card, text=f"Target parameter for {stype}:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(2, 4))
                tk.Entry(param_card, textvariable=var_target, bg=BG_INPUT, fg="white", insertbackground="white", font=("Segoe UI", 9), width=32).pack(anchor="w", pady=2)

        combo_type.bind("<<ComboboxSelected>>", _rebuild_param_ui)
        _rebuild_param_ui()

        r3 = tk.Frame(tab_action, bg=BG_CARD)
        r3.pack(fill="x", pady=6)
        tk.Label(r3, text="Comment / Note:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 6))
        ent_comment = tk.Entry(r3, textvariable=var_comment, bg=BG_INPUT, fg="#ffffff", insertbackground="white", font=("Segoe UI", 9), width=50)
        ent_comment.pack(side="left", fill="x", expand=True)

        # ── TAB 2: IF / ELSE Logic ──────────────────────────────────────────
        chk_cond_en = tk.Checkbutton(
            tab_cond, text="☑ Enable Conditional Logic (Check Condition Before Running)", variable=var_cond_en,
            bg=BG_CARD, fg=ACCENT_CYAN, selectcolor=BG_INPUT,
            activebackground=BG_CARD, activeforeground=ACCENT_CYAN, font=("Segoe UI", 9, "bold")
        )
        chk_cond_en.pack(anchor="w", pady=(0, 8))

        lf_if = tk.LabelFrame(tab_cond, text="1. IF Condition Statement", bg=BG_CARD, fg=ACCENT_CYAN, padx=10, pady=8)
        lf_if.pack(fill="x", pady=(0, 8))

        c1_row = tk.Frame(lf_if, bg=BG_CARD)
        c1_row.pack(fill="x", pady=2)

        var_names = list(AVAILABLE_VARIABLES.keys())
        ttk.Combobox(c1_row, textvariable=var_cvar1, values=var_names, width=24).pack(side="left", padx=(0, 4))
        ttk.Combobox(c1_row, textvariable=var_cop1, values=AVAILABLE_OPERATORS, state="readonly", width=8).pack(side="left", padx=(0, 4))
        tk.Entry(c1_row, textvariable=var_cval1, bg=BG_INPUT, fg="white", insertbackground="white", font=("Segoe UI", 9), width=12).pack(side="left", padx=(0, 8))

        presets_row = tk.Frame(lf_if, bg=BG_CARD)
        presets_row.pack(fill="x", pady=(6, 2))
        tk.Label(presets_row, text="Quick Presets:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side="left", padx=(0, 4))
        presets = [
            ("0", "0"), ("1", "1"), ("100% (Full)", "100"),
            ("8M Gold", "8000000"), ("180k DE", "180000"),
            ("True", "True"), ("False", "False")
        ]
        for p_lbl, p_val in presets:
            tk.Button(
                presets_row, text=p_lbl, command=lambda v=p_val: var_cval1.set(v),
                bg="#1e293b", fg=FG_TEXT, font=("Segoe UI", 8), relief="flat", padx=6, pady=1
            ).pack(side="left", padx=2)

        c2_row = tk.Frame(lf_if, bg=BG_CARD)
        c2_row.pack(fill="x", pady=(8, 2))
        tk.Label(c2_row, text="Optional Secondary Logic:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        ttk.Combobox(c2_row, textvariable=var_clogic, values=["AND", "OR"], state="readonly", width=5).pack(side="left", padx=(0, 4))
        ttk.Combobox(c2_row, textvariable=var_cvar2, values=[""] + var_names, width=24).pack(side="left", padx=(0, 4))
        ttk.Combobox(c2_row, textvariable=var_cop2, values=AVAILABLE_OPERATORS, state="readonly", width=8).pack(side="left", padx=(0, 4))
        tk.Entry(c2_row, textvariable=var_cval2, bg=BG_INPUT, fg="white", insertbackground="white", font=("Segoe UI", 9), width=10).pack(side="left")

        lf_route = tk.LabelFrame(tab_cond, text="2. Outcome Actions & Jump Routing", bg=BG_CARD, fg=ACCENT_AMBER, padx=10, pady=8)
        lf_route.pack(fill="x", pady=(0, 4))

        then_row = tk.Frame(lf_route, bg=BG_CARD)
        then_row.pack(fill="x", pady=4)
        tk.Label(then_row, text="THEN (Condition Met):", bg=BG_CARD, fg=ACCENT_GREEN, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 6))
        ttk.Combobox(then_row, textvariable=var_ttype, values=["RUN_ABILITY", "RUN_SEQUENCE", "CONTINUE", "JUMP_TO_STEP", "STOP_ENGINE"], state="readonly", width=14).pack(side="left", padx=(0, 4))
        ttk.Combobox(then_row, textvariable=var_ttarget, values=list(self.engine.get_available_sequence_files()) + ["upgrade_building", "collect_raw_data", "refill_resources"], width=20).pack(side="left", padx=(0, 6))
        tk.Label(then_row, text="Jump To Step #:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side="left", padx=(0, 2))
        tk.Entry(then_row, textvariable=var_tjump, bg=BG_INPUT, fg="white", insertbackground="white", font=("Segoe UI", 9), width=6).pack(side="left")

        else_row = tk.Frame(lf_route, bg=BG_CARD)
        else_row.pack(fill="x", pady=4)
        tk.Label(else_row, text="ELSE (Condition Not Met):", bg=BG_CARD, fg=ACCENT_AMBER, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        combo_else = ttk.Combobox(else_row, textvariable=var_etype, values=["CONTINUE", "JUMP_TO_STEP", "STOP_ENGINE"], state="readonly", width=14)
        combo_else.pack(side="left", padx=(0, 6))
        lbl_else_j = tk.Label(else_row, text="Jump To Step #:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8))
        ent_else_j = tk.Entry(else_row, textvariable=var_ejump, bg=BG_INPUT, fg="white", insertbackground="white", font=("Segoe UI", 9), width=6)

        def _on_dlg_else_changed(*args):
            if var_etype.get() == "JUMP_TO_STEP":
                lbl_else_j.pack(side="left", padx=(0, 2))
                ent_else_j.pack(side="left")
            else:
                lbl_else_j.pack_forget()
                ent_else_j.pack_forget()
                var_ejump.set("")
        combo_else.bind("<<ComboboxSelected>>", _on_dlg_else_changed)
        _on_dlg_else_changed()

        # ── TAB 3: Custom Python Script ─────────────────────────────────────
        py_top = tk.Frame(tab_py, bg=BG_CARD)
        py_top.pack(fill="x", pady=(0, 4))
        tk.Label(py_top, text="🐍 Custom Python Block — Direct execution with live variables & methods", bg=BG_CARD, fg=ACCENT_CYAN, font=("Segoe UI", 8, "bold")).pack(side="left")
        lbl_py_valid = tk.Label(py_top, text="🟢 Syntax Valid", bg=BG_CARD, fg=ACCENT_GREEN, font=("Segoe UI", 8, "bold"))
        lbl_py_valid.pack(side="right")

        py_tools = tk.Frame(tab_py, bg=BG_CARD)
        py_tools.pack(fill="x", pady=2)
        snippets = [
            ("+ IF Condition", "if gold_resource >= 8000000 and elixir_resource >= 9000000:\n    run_ability('dumping_farming')\n    jump(1)\n"),
            ("+ Jump", "jump(1)\n"),
            ("+ Delay", "delay(3.0)\n"),
            ("+ Wait OS Clock", "wait_os_clock()\n"),
            ("+ Run Ability", "run_ability('collect_raw_data')\n"),
            ("+ Stop Engine", "stop_engine()\n"),
            ("+ Click", "click(850, 420)\n"),
        ]
        def _ins_snip(c):
            txt_py.insert(tk.INSERT, c)
            txt_py.focus_set()
            _check_syntax()

        for stitle, scode in snippets:
            tk.Button(py_tools, text=stitle, command=lambda c=scode: _ins_snip(c), bg="#1e293b", fg=FG_TEXT, font=("Segoe UI", 8), relief="flat", padx=6, pady=1).pack(side="left", padx=1)

        txt_py = tk.Text(tab_py, height=12, bg="#0d1117", fg="#c9d1d9", insertbackground="white", font=("Consolas", 10), relief="sunken", wrap="none")
        txt_py.pack(fill="both", expand=True, pady=4)
        init_code = (step.python_code if (step and step.python_code) else "# Custom Python Logic\nif gold_resource >= 8000000 and elixir_resource >= 9000000:\n    run_ability('dumping_farming')\n    jump(1)\n")
        txt_py.insert("1.0", init_code)

        def _check_syntax(*args):
            code_text = txt_py.get("1.0", tk.END).strip()
            if not code_text:
                lbl_py_valid.config(text="⚪ Empty Script", fg=FG_MUTED)
                return True, ""
            ok, err = validate_python_syntax(code_text)
            if ok:
                lbl_py_valid.config(text="🟢 Syntax Valid", fg=ACCENT_GREEN)
            else:
                lbl_py_valid.config(text="🔴 Syntax Error", fg=ACCENT_RED)
            return ok, err

        txt_py.bind("<KeyRelease>", lambda e: _check_syntax())
        _check_syntax()

        # ── Pinned Bottom Bar ───────────────────────────────────────────────
        def _test_from_dialog():
            stype = var_stype.get()
            is_py = (nb.index("current") == 2) or (stype == "PYTHON_SCRIPT")
            if is_py:
                code_text = txt_py.get("1.0", tk.END).strip()
                ok, err = validate_python_syntax(code_text)
                if not ok:
                    messagebox.showerror("Syntax Error", f"Cannot test script with syntax error:\n\n{err}", parent=dlg)
                    return
                t_step = BrainStep(id=step.id if step else 1, name=var_name.get() or "Python Step", enabled=var_enabled.get(), step_type="PYTHON_SCRIPT", python_code=code_text)
            else:
                t_step = BrainStep(id=step.id if step else 1, name=var_name.get() or stype, enabled=var_enabled.get(), step_type=stype, target=var_target.get())
                if var_cond_en.get() or stype == "CONDITION_BRANCH":
                    t_step.condition = {"variable": var_cvar1.get().strip(), "operator": var_cop1.get().strip(), "value": var_cval1.get().strip()}
                    if var_cvar2.get().strip():
                        t_step.condition["logic"] = var_clogic.get().strip()
                        t_step.condition["variable2"] = var_cvar2.get().strip()
                        t_step.condition["operator2"] = var_cop2.get().strip()
                        t_step.condition["value2"] = var_cval2.get().strip()
                if var_ttype.get() or var_tjump.get():
                    t_step.then_action = {"type": var_ttype.get().strip(), "target": var_ttarget.get().strip(), "jump_to": var_tjump.get().strip()}
                if var_etype.get() != "CONTINUE" or var_ejump.get():
                    t_step.else_action = {"type": var_etype.get().strip(), "jump_to": var_ejump.get().strip()}

            ctx = self.engine.brain_sequencer.build_runtime_context(self.engine)
            cond_met = self.engine.brain_sequencer.evaluate_condition(t_step, ctx)
            ok, outcome, jump = self.engine.brain_sequencer.execute_single_step(t_step, self.engine, context=ctx)
            rep = [
                f"Step: {t_step.name or t_step.step_type}",
                f"Type: {t_step.step_type}",
                f"Condition Met: {'TRUE ✅' if cond_met else 'FALSE ❌'}",
                f"Execution: {'SUCCESS ✅' if ok else 'FAILED / SKIPPED ⚠️'}",
                f"Outcome: {outcome}",
                f"Jump Target: {f'Step #{jump}' if jump else 'None'}",
            ]
            messagebox.showinfo("Step Test Live Result", "\n".join(rep), parent=dlg)

        tk.Button(btm_bar, text="▶ Test Step Live", command=_test_from_dialog, bg="#7c3aed", fg="white", font=("Segoe UI", 9, "bold"), relief="flat", padx=12, pady=5, cursor="hand2").pack(side="left", padx=4)

        def _save_from_dialog():
            stype = var_stype.get()
            is_py = (nb.index("current") == 2) or (stype == "PYTHON_SCRIPT")
            if is_py:
                stype = "PYTHON_SCRIPT"
                code_text = txt_py.get("1.0", tk.END).strip()
                if not code_text:
                    messagebox.showwarning("Empty Script", "Please enter Python code for this step.", parent=dlg)
                    return
                ok, err = validate_python_syntax(code_text)
                if not ok:
                    messagebox.showerror("Syntax Error", f"Cannot save step with syntax error:\n\n{err}", parent=dlg)
                    return
                s_dict = {
                    "name": var_name.get().strip() or f"Script: {code_text.splitlines()[0][:24]}",
                    "enabled": var_enabled.get(),
                    "step_type": "PYTHON_SCRIPT",
                    "target": "(Python Script)",
                    "python_code": code_text,
                    "condition": None, "then_action": None, "else_action": None,
                    "comment": var_comment.get().strip(),
                }
            else:
                c_dict = None
                if var_cond_en.get() or stype == "CONDITION_BRANCH":
                    c_dict = {
                        "variable": var_cvar1.get().strip(),
                        "operator": var_cop1.get().strip(),
                        "value": var_cval1.get().strip(),
                    }
                    if var_cvar2.get().strip():
                        c_dict["logic"] = var_clogic.get().strip()
                        c_dict["variable2"] = var_cvar2.get().strip()
                        c_dict["operator2"] = var_cop2.get().strip()
                        c_dict["value2"] = var_cval2.get().strip()

                th_dict = None
                if stype == "CONDITION_BRANCH" or var_ttarget.get().strip() or var_tjump.get().strip():
                    th_dict = {"type": var_ttype.get().strip(), "target": var_ttarget.get().strip()}
                    tj = var_tjump.get().strip()
                    if tj:
                        try:
                            th_dict["jump_to"] = int(tj)
                        except ValueError:
                            th_dict["jump_to"] = tj

                el_dict = None
                if var_etype.get() != "CONTINUE" or var_ejump.get().strip():
                    el_dict = {"type": var_etype.get().strip()}
                    ej = var_ejump.get().strip()
                    if ej:
                        try:
                            el_dict["jump_to"] = int(ej)
                        except ValueError:
                            el_dict["jump_to"] = ej

                s_dict = {
                    "name": var_name.get().strip(),
                    "enabled": var_enabled.get(),
                    "step_type": stype,
                    "target": var_target.get().strip(),
                    "condition": c_dict,
                    "then_action": th_dict,
                    "else_action": el_dict,
                    "comment": var_comment.get().strip(),
                }

            if step is not None:
                self.engine.brain_sequencer.update_step(step.id, s_dict)
                target_id = step.id
            else:
                new_s = self.engine.brain_sequencer.add_step(s_dict, insert_after_id=insert_after_id)
                target_id = new_s.id

            # Sync to backing frame StringVars for headless tests
            self.var_step_name.set(s_dict["name"])
            self.var_step_type.set(s_dict["step_type"])
            self.var_step_enabled.set(s_dict["enabled"])
            self.var_step_target.set(s_dict.get("target", ""))
            self.var_step_comment.set(s_dict.get("comment", ""))

            self._render_brain_steps_tree()
            self.tree_brain_steps.selection_set(str(target_id))
            updated_step = next((s for s in self.engine.brain_sequencer.steps if s.id == target_id), None)
            if updated_step:
                self._update_selected_step_card(updated_step)
            dlg.destroy()
            messagebox.showinfo("Saved", f"Step #{target_id} saved successfully!", parent=self.root)

        tk.Button(btm_bar, text="💾 Apply & Save Step", command=_save_from_dialog, bg="#16a34a", fg="white", font=("Segoe UI", 9, "bold"), relief="flat", padx=14, pady=5, cursor="hand2").pack(side="left", padx=4)
        tk.Button(btm_bar, text="❌ Cancel", command=dlg.destroy, bg="#475569", fg="white", font=("Segoe UI", 9), relief="flat", padx=12, pady=5, cursor="hand2").pack(side="right", padx=4)

    def _update_selected_step_card(self, step: Optional[BrainStep] = None):
        """Updates the Selected Step Inspector card with plain-English formatted details."""
        if not hasattr(self, "lbl_insp_title"):
            return
        if step is None:
            sel = self.tree_brain_steps.selection()
            if len(sel) == 1:
                step = self._get_selected_step()
            elif len(sel) > 1:
                cnt = len(sel)
                self.lbl_insp_title.config(text=f"📋 Selected {cnt} Steps (Group Selection)", fg=ACCENT_CYAN)
                self.lbl_insp_type.config(text=f"Multi-selection: {cnt} steps highlighted.")
                self.lbl_insp_cond.config(text="Use toolbar buttons below table to Toggle Active, Duplicate, Move, or Delete.")
                self.lbl_insp_route.config(text=f"Selected Step IDs: {', '.join(sel)}")
                self.lbl_insp_note.config(text="-")
                self.btn_insp_edit.config(state="disabled")
                self.btn_insp_test.config(state="disabled")
                return
            else:
                self.lbl_insp_title.config(text="📋 Step Inspector — No Step Selected", fg=FG_MUTED)
                self.lbl_insp_type.config(text="Click '➕ Add Step' to create a new step, or click any row above to inspect.")
                self.lbl_insp_cond.config(text="-")
                self.lbl_insp_route.config(text="-")
                self.lbl_insp_note.config(text="-")
                self.btn_insp_edit.config(state="disabled")
                self.btn_insp_test.config(state="disabled")
                return

        status_badge = "✅ ACTIVE" if step.enabled else "❌ DISABLED"
        self.lbl_insp_title.config(
            text=f"📋 Step #{step.id}: {step.name or step.step_type}  [{status_badge}]",
            fg=ACCENT_GREEN if step.enabled else FG_MUTED
        )
        if step.step_type == "PYTHON_SCRIPT":
            code_lines = (step.python_code or "").strip().splitlines()
            first_line = code_lines[0] if code_lines else "Empty"
            self.lbl_insp_type.config(text=f"Type: 🐍 PYTHON_SCRIPT ({len(code_lines)} lines) | First: {first_line[:40]}")
        else:
            target_str = step.target if step.target else "(None)"
            self.lbl_insp_type.config(text=f"Type: {step.step_type} | Target / Action: {target_str}")

        self.lbl_insp_cond.config(text=f"Condition: {step.format_condition_summary()}")
        self.lbl_insp_route.config(text=f"Routing: {step.format_action_summary()}")
        self.lbl_insp_note.config(text=f"Notes: {step.comment or '(No comment)'}")
        self.btn_insp_edit.config(state="normal")
        self.btn_insp_test.config(state="normal")

    def _on_brain_insert_step(self):
        """Inserts a new step directly after the currently selected step."""
        sel_step = self._get_selected_step()
        insert_after_id = sel_step.id if sel_step else None
        self._open_brain_step_dialog(step=None, insert_after_id=insert_after_id)

    def _copy_brain_steps(self):
        """Copies selected steps into clipboard for duplication or pasting."""
        steps = self._get_selected_steps()
        if not steps:
            messagebox.showwarning("No Selection", "Please select one or more steps to copy.", parent=self.root)
            return
        self._clipboard_brain_steps = [s.to_dict() for s in steps]
        self.engine._log(f"📄 Copied {len(self._clipboard_brain_steps)} step(s) to clipboard.")

    def _paste_brain_steps(self):
        """Pastes steps from clipboard into sequence after current selection."""
        clip = getattr(self, "_clipboard_brain_steps", None)
        if not clip:
            messagebox.showinfo("Clipboard Empty", "No steps in clipboard to paste. Use Copy first.", parent=self.root)
            return
        sel_step = self._get_selected_step()
        insert_after = sel_step.id if sel_step else None

        new_ids = []
        for s_dict in clip:
            new_s = self.engine.brain_sequencer.add_step(s_dict, insert_after_id=insert_after)
            insert_after = new_s.id
            new_ids.append(str(new_s.id))

        self._render_brain_steps_tree()
        self.tree_brain_steps.selection_set(new_ids)
        if new_ids:
            self.tree_brain_steps.see(new_ids[-1])
        self.engine._log(f"📥 Pasted {len(new_ids)} step(s) into sequence.")

    def _on_brain_clear_all(self):
        """Confirms and deletes all steps from the master sequence."""
        ans = messagebox.askyesno(
            "Confirm Clear All",
            "Are you sure you want to delete ALL steps in the master sequence?\nThis will clear the entire sequence list.",
            parent=self.root
        )
        if ans:
            self.engine.brain_sequencer.steps = []
            self.engine.brain_sequencer.save()
            self._render_brain_steps_tree()
            self._update_selected_step_card(None)
            self.engine._log("🧹 Cleared all steps from master sequence.")

    def _on_brain_start_from_selected(self):
        """Starts 24/7 sequence execution starting from the selected step index."""
        step = self._get_selected_step()
        if not step:
            messagebox.showwarning("No Selection", "Please select a step in the table to start execution from.", parent=self.root)
            return
        # Set sequencer current index
        idx = next((i for i, s in enumerate(self.engine.brain_sequencer.steps) if s.id == step.id), 0)
        self.engine.brain_sequencer.current_step_index = idx
        self.engine._log(f"▶️ Starting 24/7 execution sequence from Step #{step.id} ({step.name or step.step_type})")
        if not self.engine.is_running:
            self._on_start()

    def _on_quick_pick_coordinate(self):
        """Top toolbar tool to pick screen coordinate with crosshair overlay and copy to clipboard."""
        if not PositionPicker:
            messagebox.showwarning("Picker Unavailable", "PositionPicker overlay is not available.", parent=self.root)
            return

        def _on_coord(x, y):
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(f"{x}, {y}")
            except Exception:
                pass
            self.engine._log(f"📍 Picked coordinate ({x}, {y}) — copied to clipboard!")
            messagebox.showinfo(
                "Coordinate Picked",
                f"Picked Screen Coordinate:\n\nX = {x}, Y = {y}\n\nCopied '{x}, {y}' to clipboard! You can paste it into any step action.",
                parent=self.root
            )

        PositionPicker(self.root, _on_coord)

    def _on_open_priorities(self):
        """Switches to Upgrade Priorities tab."""
        try:
            self.notebook.select(1)
        except Exception:
            pass

    def _on_close(self):
        if self.engine.is_running:
            self.engine.stop()
        self.root.destroy()

    def run(self):
        self.root.mainloop()
