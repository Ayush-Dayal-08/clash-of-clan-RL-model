"""
floating_hud.py — Compact Floating Picture-in-Picture (PiP) Loot HUD
=====================================================================
A sleek, draggable, always-on-top floating HUD window for live Clash of Clans
farming metrics (Loot Collected, Time Elapsed, Loot Speed / Hourly Rate, Runs).

Features:
- Always-On-Top (PiP overlay)
- Draggable custom header
- Clean unclipped layout (305x175px) with comfortable breathing room
- Live digital timer & animated loot rates
- Modern dark-mode aesthetic (slate background, gold & elixir accents)
- One-click close button (no confusing minimize glitches)
"""

import tkinter as tk
from typing import Optional


def format_loot_compact(amount: int) -> str:
    """Format large numbers compactly: e.g. 140000 -> +140k, 1250000 -> +1.25M"""
    if amount is None:
        return "0"
    abs_amt = abs(amount)
    sign = "+" if amount >= 0 else "-"
    if abs_amt >= 1_000_000:
        return f"{sign}{abs_amt / 1_000_000:.2f}M"
    elif abs_amt >= 1_000:
        return f"{sign}{abs_amt / 1_000:.1f}k"
    return f"{sign}{abs_amt}"


class FloatingLootHUD:
    """Always-on-top draggable compact floating HUD window."""

    def __init__(self, parent_root: tk.Tk, tracker, on_close_callback=None):
        self.root = parent_root
        self.tracker = tracker
        self.on_close_callback = on_close_callback

        self.window: Optional[tk.Toplevel] = None
        self.drag_start_x = 0
        self.drag_start_y = 0

        # Sleek dark theme colors
        self.BG_MAIN = "#14171f"
        self.BG_CARD = "#1c212d"
        self.BG_HEADER = "#0d1017"
        self.FG_TITLE = "#e6edf3"
        self.FG_MUTED = "#8b949e"
        self.FG_GOLD = "#ffcf44"
        self.FG_ELIXIR = "#e040fb"
        self.FG_SPEED = "#00e5ff"
        self.FG_GREEN = "#3fb950"
        self.FG_DARK = "#4dd0e1"
        self.village_mode = getattr(tracker, "village_mode", "home")

        self._create_window()

    def _create_window(self):
        if self.window is not None and self.window.winfo_exists():
            self.window.lift()
            return

        self.window = tk.Toplevel(self.root)
        self.window.title("📊 COC Loot Tracker Overlay")
        self.window.overrideredirect(True)  # Frameless for custom gaming titlebar
        self.window.wm_attributes("-topmost", True)
        self.window.wm_attributes("-alpha", 0.94)  # 94% sleek opacity
        self.window.config(bg=self.BG_MAIN)

        # Comfortable unclipped size (305x175) and top-right positioning
        screen_w = self.window.winfo_screenwidth()
        start_x = max(20, screen_w - 335)
        start_y = 60
        self.window.geometry(f"305x175+{start_x}+{start_y}")

        self._build_ui()
        self._bind_drag(self.header_frame)
        self._bind_drag(self.title_label)

        # Register listener with tracker
        self.tracker.add_listener(self.update_data)
        # Initial refresh
        self.update_data(self.tracker.get_metrics())
        # Start continuous 1-second live timer tick
        self.window.after(1000, self._periodic_tick)

    def _periodic_tick(self):
        """1-second timer tick so elapsed time and rates update continuously."""
        try:
            if self.window is not None and self.window.winfo_exists():
                if self.tracker and getattr(self.tracker, "is_active", False) and not getattr(self.tracker, "is_paused", False):
                    self.update_data(self.tracker.get_metrics())
                self.window.after(1000, self._periodic_tick)
        except Exception:
            pass

    def _bind_drag(self, widget):
        widget.bind("<Button-1>", self._on_drag_start)
        widget.bind("<B1-Motion>", self._on_drag_motion)

    def _on_drag_start(self, event):
        self.drag_start_x = event.x
        self.drag_start_y = event.y

    def _on_drag_motion(self, event):
        x = self.window.winfo_x() + (event.x - self.drag_start_x)
        y = self.window.winfo_y() + (event.y - self.drag_start_y)
        self.window.geometry(f"+{x}+{y}")

    def _build_ui(self):
        # Outer border frame
        self.border_frame = tk.Frame(self.window, bg="#2d333b", bd=1)
        self.border_frame.pack(fill="both", expand=True)

        self.main_container = tk.Frame(self.border_frame, bg=self.BG_MAIN)
        self.main_container.pack(fill="both", expand=True, padx=1, pady=1)

        # ── Sleek Drag Header (24px) ──
        self.header_frame = tk.Frame(self.main_container, bg=self.BG_HEADER, height=24)
        self.header_frame.pack(fill="x", side="top")
        self.header_frame.pack_propagate(False)

        self.title_label = tk.Label(
            self.header_frame, text="📊 BlueStacks Loot Tracker",
            font=("Segoe UI", 8, "bold"), fg=self.FG_TITLE, bg=self.BG_HEADER, cursor="fleur"
        )
        self.title_label.pack(side="left", padx=8)

        # Close button
        btn_close = tk.Label(
            self.header_frame, text="✕", font=("Segoe UI", 8, "bold"),
            fg=self.FG_MUTED, bg=self.BG_HEADER, cursor="hand2", padx=8
        )
        btn_close.pack(side="right")
        btn_close.bind("<Button-1>", lambda e: self.close())
        btn_close.bind("<Enter>", lambda e: btn_close.config(fg="#ff5555"))
        btn_close.bind("<Leave>", lambda e: btn_close.config(fg=self.FG_MUTED))

        # ── Full View Container ──
        self.full_view = tk.Frame(self.main_container, bg=self.BG_MAIN, padx=8, pady=6)
        self.full_view.pack(fill="both", expand=True)

        # Subhead: Timer & Attacks
        subhead = tk.Frame(self.full_view, bg=self.BG_MAIN)
        subhead.pack(fill="x", pady=(0, 4))

        self.lbl_timer = tk.Label(
            subhead, text="⏱ 00h 00m 00s", font=("Consolas", 9, "bold"),
            fg=self.FG_TITLE, bg=self.BG_MAIN
        )
        self.lbl_timer.pack(side="left")

        self.lbl_runs = tk.Label(
            subhead, text="🔁 0 Attacks", font=("Segoe UI", 8),
            fg=self.FG_MUTED, bg=self.BG_MAIN
        )
        self.lbl_runs.pack(side="right")

        # ── Cards Row (Gold & Elixir) ──
        cards_frame = tk.Frame(self.full_view, bg=self.BG_MAIN)
        cards_frame.pack(fill="x", pady=(0, 6))

        # Gold Card
        gold_card = tk.Frame(cards_frame, bg=self.BG_CARD, bd=1, relief="flat", padx=6, pady=5)
        gold_card.pack(side="left", fill="both", expand=True, padx=(0, 3))

        # Gold Header + Amount
        g_top = tk.Frame(gold_card, bg=self.BG_CARD)
        g_top.pack(fill="x")
        tk.Label(
            g_top, text="🪙 Gold", font=("Segoe UI", 8, "bold"),
            fg=self.FG_GOLD, bg=self.BG_CARD
        ).pack(side="left")

        self.lbl_gold_curr = tk.Label(
            gold_card, text="0", font=("Consolas", 11, "bold"),
            fg="#ffffff", bg=self.BG_CARD
        )
        self.lbl_gold_curr.pack(anchor="w", pady=(1, 0))

        # Gold Gain & Rate row
        g_sub = tk.Frame(gold_card, bg=self.BG_CARD)
        g_sub.pack(fill="x")
        self.lbl_gold_gain = tk.Label(
            g_sub, text="+0", font=("Segoe UI", 8, "bold"),
            fg=self.FG_GREEN, bg=self.BG_CARD
        )
        self.lbl_gold_gain.pack(side="left")

        self.lbl_gold_rate = tk.Label(
            g_sub, text="• 0/h", font=("Segoe UI", 7),
            fg=self.FG_MUTED, bg=self.BG_CARD
        )
        self.lbl_gold_rate.pack(side="left", padx=(2, 0))

        # Elixir Card
        elixir_card = tk.Frame(cards_frame, bg=self.BG_CARD, bd=1, relief="flat", padx=6, pady=5)
        elixir_card.pack(side="left", fill="both", expand=True, padx=(3, 0))

        # Elixir Header + Amount
        e_top = tk.Frame(elixir_card, bg=self.BG_CARD)
        e_top.pack(fill="x")
        tk.Label(
            e_top, text="🧪 Elixir", font=("Segoe UI", 8, "bold"),
            fg=self.FG_ELIXIR, bg=self.BG_CARD
        ).pack(side="left")

        self.lbl_elixir_curr = tk.Label(
            elixir_card, text="0", font=("Consolas", 11, "bold"),
            fg="#ffffff", bg=self.BG_CARD
        )
        self.lbl_elixir_curr.pack(anchor="w", pady=(1, 0))

        # Elixir Gain & Rate row
        e_sub = tk.Frame(elixir_card, bg=self.BG_CARD)
        e_sub.pack(fill="x")
        self.lbl_elixir_gain = tk.Label(
            e_sub, text="+0", font=("Segoe UI", 8, "bold"),
            fg=self.FG_ELIXIR, bg=self.BG_CARD
        )
        self.lbl_elixir_gain.pack(side="left")

        self.lbl_elixir_rate = tk.Label(
            e_sub, text="• 0/h", font=("Segoe UI", 7),
            fg=self.FG_MUTED, bg=self.BG_CARD
        )
        self.lbl_elixir_rate.pack(side="left", padx=(2, 0))

        # Dark Elixir Card (Home Village)
        self.dark_card = tk.Frame(cards_frame, bg=self.BG_CARD, bd=1, relief="flat", padx=6, pady=5)

        d_top = tk.Frame(self.dark_card, bg=self.BG_CARD)
        d_top.pack(fill="x")
        tk.Label(
            d_top, text="💧 Dark", font=("Segoe UI", 8, "bold"),
            fg=self.FG_DARK, bg=self.BG_CARD
        ).pack(side="left")

        self.lbl_dark_curr = tk.Label(
            self.dark_card, text="0", font=("Consolas", 11, "bold"),
            fg="#ffffff", bg=self.BG_CARD
        )
        self.lbl_dark_curr.pack(anchor="w", pady=(1, 0))

        d_sub = tk.Frame(self.dark_card, bg=self.BG_CARD)
        d_sub.pack(fill="x")
        self.lbl_dark_gain = tk.Label(
            d_sub, text="+0", font=("Segoe UI", 8, "bold"),
            fg=self.FG_DARK, bg=self.BG_CARD
        )
        self.lbl_dark_gain.pack(side="left")

        self.lbl_dark_rate = tk.Label(
            d_sub, text="• 0/h", font=("Segoe UI", 7),
            fg=self.FG_MUTED, bg=self.BG_CARD
        )
        self.lbl_dark_rate.pack(side="left", padx=(2, 0))

        if self.village_mode == "home":
            self.dark_card.pack(side="left", fill="both", expand=True, padx=(3, 0))

        # ── Speed Banner (Properly Padded) ──
        speed_banner = tk.Frame(self.full_view, bg="#18202d", padx=6, pady=4)
        speed_banner.pack(fill="x")

        self.lbl_total_speed = tk.Label(
            speed_banner, text="⚡ Farm Speed: 0 Loot / hr",
            font=("Segoe UI", 8, "bold"), fg=self.FG_SPEED, bg="#18202d"
        )
        self.lbl_total_speed.pack(anchor="center")

    def set_village_mode(self, mode: str):
        """Switches HUD between Home Village (3 cards) and Builder Base (2 cards)."""
        self.village_mode = mode
        if self.window is None or not self.window.winfo_exists():
            return
        x = self.window.winfo_x()
        y = self.window.winfo_y()
        if mode == "home":
            self.dark_card.pack(side="left", fill="both", expand=True, padx=(3, 0))
            self.window.geometry(f"365x175+{x}+{y}")
        else:
            self.dark_card.pack_forget()
            self.window.geometry(f"305x175+{x}+{y}")

    def update_data(self, metrics: dict):
        """Update HUD UI with latest data from tracker."""
        if self.window is None or not self.window.winfo_exists():
            return

        def _ui_update():
            try:
                vm = metrics.get("village_mode")
                if vm and vm != self.village_mode:
                    self.set_village_mode(vm)

                elapsed_str = metrics.get("elapsed_str", "00h 00m 00s")
                self.lbl_timer.config(text=f"⏱ {elapsed_str}")

                runs = metrics.get("runs_completed", 0)
                self.lbl_runs.config(text=f"🔁 {runs} Attacks")

                # Gold
                g_curr = metrics.get("current_gold")
                self.lbl_gold_curr.config(text=f"{g_curr:,}" if g_curr is not None else "--")
                g_gain = metrics.get("gold_gained", 0)
                self.lbl_gold_gain.config(text=f"+{g_gain:,}")
                g_rate = metrics.get("gold_rate_hr", 0.0)
                self.lbl_gold_rate.config(text=f"• {format_loot_compact(int(g_rate))}/h")

                # Elixir
                e_curr = metrics.get("current_elixir")
                self.lbl_elixir_curr.config(text=f"{e_curr:,}" if e_curr is not None else "--")
                e_gain = metrics.get("elixir_gained", 0)
                self.lbl_elixir_gain.config(text=f"+{e_gain:,}")
                e_rate = metrics.get("elixir_rate_hr", 0.0)
                self.lbl_elixir_rate.config(text=f"• {format_loot_compact(int(e_rate))}/h")

                # Dark Elixir (Home Village)
                if self.village_mode == "home":
                    d_curr = metrics.get("current_dark")
                    self.lbl_dark_curr.config(text=f"{d_curr:,}" if d_curr is not None else "--")
                    d_gain = metrics.get("dark_gained", 0)
                    self.lbl_dark_gain.config(text=f"+{d_gain:,}")
                    d_rate = metrics.get("dark_rate_hr", 0.0)
                    self.lbl_dark_rate.config(text=f"• {format_loot_compact(int(d_rate))}/h")

                # Total speed
                tot_rate = metrics.get("total_rate_hr", 0.0)
                self.lbl_total_speed.config(text=f"⚡ Farm Speed: {tot_rate:,.0f} Loot / hr")
            except Exception:
                pass

        self.root.after(0, _ui_update)

    def close(self):
        """Close HUD window."""
        if self.window is not None and self.window.winfo_exists():
            self.window.destroy()
        self.window = None
        if self.on_close_callback:
            self.on_close_callback()

    def show(self):
        """Bring window to foreground or recreate if closed."""
        if self.window is None or not self.window.winfo_exists():
            self._create_window()
        else:
            self.window.deiconify()
            self.window.lift()

    def hide(self):
        if self.window is not None and self.window.winfo_exists():
            self.window.withdraw()
