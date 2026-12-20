"""
priority_ui.py — Dedicated GUI Window for Upgrade Priority Management
======================================================================
Provides a modern, responsive Tkinter window for managing upgrade priorities
across all 5 accounts (Slots 1-5) and 3 categories:
  - 🔨 Buildings & Defenses
  - 🧪 Army & Lab Upgrades
  - 🐾 Hero Pets

Wired directly to PriorityManager and persisted to config/user_priority.json.
"""

import os
import json
import tkinter as tk
from tkinter import ttk, messagebox
from typing import Optional, List, Dict, Any

from brain.priority_manager import PriorityManager

class PriorityManagerUI:
    def __init__(
        self,
        master: Optional[tk.Tk] = None,
        priority_manager: Optional[PriorityManager] = None,
        initial_slot: Optional[int] = None,
        on_slot_change: Optional[Any] = None
    ):
        self.pm = priority_manager or PriorityManager()
        self.on_slot_change = on_slot_change
        self.game_data = self._load_game_data()

        # Window Setup
        if master is None:
            self.root = tk.Tk()
            self.is_toplevel = False
        else:
            self.root = tk.Toplevel(master)
            self.is_toplevel = True
            self.root.transient(master)

        self.root.title("🎯 Clash Upgrade Priority Manager")
        self.root.geometry("820x580")
        self.root.minsize(740, 480)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # Apply dark aesthetic matching AutoClicker without modifying global application themes
        self._setup_styles()

        self.current_slot = str(initial_slot) if initial_slot else "1"
        self.current_category = "buildings"

        self._build_ui()
        self._refresh_table()

    def _on_close(self) -> None:
        self.root.destroy()

    def _load_game_data(self) -> Dict[str, List[str]]:
        """Load building, troop, and pet names from coc_game_data.json for dropdowns."""
        cats = {"buildings": [], "troops": [], "pets": []}
        db_file = "coc_game_data.json"
        if os.path.isfile(db_file):
            try:
                with open(db_file, "r", encoding="utf-8") as f:
                    db = json.load(f)
                    by_name = db.get("by_name", {})
                    b_set = set()
                    t_set = set()
                    p_set = set()
                    for k, v in by_name.items():
                        c = v.get("category", "")
                        nm = v.get("name", k.title())
                        if c in ("defense", "trap", "resource", "army"):
                            b_set.add(nm)
                        elif c in ("troop", "spell", "siege"):
                            t_set.add(nm)
                        elif c == "pet":
                            p_set.add(nm)
                    cats["buildings"] = sorted(list(b_set))
                    cats["troops"] = sorted(list(t_set))
                    cats["pets"] = sorted(list(p_set))
            except Exception:
                pass
        return cats

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)

        # Dark theme colors (Namespaced to avoid mutating parent AutoClicker window)
        bg_dark = "#1e1e24"
        fg_light = "#f0f0f0"
        card_bg = "#2b2b36"
        accent_blue = "#3a86ff"

        self.root.configure(bg=bg_dark)
        style.configure("Priority.Dark.TFrame", background=bg_dark)
        style.configure("Priority.Card.TFrame", background=card_bg, relief="flat")
        style.configure("Priority.Header.TLabel", background=bg_dark, foreground="#ffffff", font=("Segoe UI", 13, "bold"))
        style.configure("Priority.SubHeader.TLabel", background=bg_dark, foreground="#aaaaaa", font=("Segoe UI", 9))
        style.configure("Priority.Info.TLabel", background=card_bg, foreground="#38b000", font=("Segoe UI", 9, "bold"))

        style.configure("Priority.Treeview",
                        background=card_bg,
                        foreground=fg_light,
                        fieldbackground=card_bg,
                        rowheight=26,
                        font=("Segoe UI", 9))
        style.configure("Priority.Treeview.Heading",
                        background="#383848",
                        foreground="#ffffff",
                        font=("Segoe UI", 9, "bold"))
        style.map("Priority.Treeview",
                  background=[("selected", accent_blue)],
                  foreground=[("selected", "#ffffff")])

    def _build_ui(self) -> None:
        main_container = ttk.Frame(self.root, style="Priority.Dark.TFrame", padding="12 12 12 12")
        main_container.pack(fill=tk.BOTH, expand=True)

        # Header Title
        header_frame = ttk.Frame(main_container, style="Priority.Dark.TFrame")
        header_frame.pack(fill=tk.X, pady=(0, 10))

        title_lbl = ttk.Label(header_frame, text="🎯 Upgrade Priority Manager", style="Priority.Header.TLabel")
        title_lbl.pack(side=tk.LEFT)
        sub_lbl = ttk.Label(header_frame, text="Custom priority queues with automatic Brain strategy fallback", style="Priority.SubHeader.TLabel")
        sub_lbl.pack(side=tk.LEFT, padx=15, pady=2)

        # 1. Account Selector Bar
        acc_frame = ttk.LabelFrame(main_container, text=" Select Account Slot ", padding="6 6 6 6")
        acc_frame.pack(fill=tk.X, pady=(0, 8))

        self.slot_var = tk.StringVar(value=self.current_slot)
        slots_data = []
        for s in ("1", "2", "3", "4", "5"):
            acc_info = self.pm.data.get("accounts", {}).get(s, {})
            name = acc_info.get("name", f"Slot {s}")
            th = self.pm.get_account_th(s)
            slots_data.append((s, f"{name} (TH{th})"))

        for slot_num, slot_label in slots_data:
            rb = ttk.Radiobutton(
                acc_frame,
                text=f"Slot {slot_num}: {slot_label}",
                value=slot_num,
                variable=self.slot_var,
                command=self._on_slot_changed
            )
            rb.pack(side=tk.LEFT, padx=6)

        self.btn_sync_slot = tk.Button(
            acc_frame,
            text="⚡ Sync Active to AutoClicker",
            font=("Segoe UI", 8, "bold"),
            bg="#2e7d32",
            fg="#ffffff",
            activebackground="#1b5e20",
            activeforeground="#ffffff",
            relief="flat",
            padx=8,
            pady=2,
            cursor="hand2",
            command=self._sync_slot_to_autoclicker
        )
        self.btn_sync_slot.pack(side=tk.RIGHT, padx=4)

        # 2. Category Notebook Tabs
        self.notebook = ttk.Notebook(main_container)
        self.notebook.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        self.tab_buildings = ttk.Frame(self.notebook, padding=6)
        self.tab_troops = ttk.Frame(self.notebook, padding=6)
        self.tab_pets = ttk.Frame(self.notebook, padding=6)

        self.notebook.add(self.tab_buildings, text=" 🔨 Buildings & Defenses ")
        self.notebook.add(self.tab_troops, text=" 🧪 Army & Lab ")
        self.notebook.add(self.tab_pets, text=" 🐾 Hero Pets ")

        self.notebook.bind("<<NotebookTabChanged>>", self._on_category_changed)

        # 3. Main Treeview Table (Shared Frame Container)
        tree_frame = ttk.Frame(main_container, style="Priority.Dark.TFrame")
        tree_frame.pack(fill=tk.BOTH, expand=True)

        cols = ("rank", "name", "current_lvl", "target_lvl", "status")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="browse", style="Priority.Treeview")

        self.tree.heading("rank", text="Rank")
        self.tree.heading("name", text="Upgrade Target Name")
        self.tree.heading("current_lvl", text="Current Level")
        self.tree.heading("target_lvl", text="Target Level")
        self.tree.heading("status", text="Status / Progress")

        self.tree.column("rank", width=50, anchor=tk.CENTER)
        self.tree.column("name", width=220, anchor=tk.W)
        self.tree.column("current_lvl", width=100, anchor=tk.CENTER)
        self.tree.column("target_lvl", width=100, anchor=tk.CENTER)
        self.tree.column("status", width=200, anchor=tk.W)

        tree_scroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)

        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        # 4. Action Buttons Bar
        btn_frame = ttk.Frame(main_container, style="Priority.Dark.TFrame")
        btn_frame.pack(fill=tk.X, pady=(8, 4))

        self.btn_add = ttk.Button(btn_frame, text="➕ Add Upgrade", command=self._add_item_dialog)
        self.btn_add.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_up = ttk.Button(btn_frame, text="⬆️ Move Up", command=self._move_up)
        self.btn_up.pack(side=tk.LEFT, padx=6)

        self.btn_down = ttk.Button(btn_frame, text="⬇️ Move Down", command=self._move_down)
        self.btn_down.pack(side=tk.LEFT, padx=6)

        self.btn_edit = ttk.Button(btn_frame, text="✏️ Edit Level", command=self._edit_level_dialog)
        self.btn_edit.pack(side=tk.LEFT, padx=6)

        self.btn_del = ttk.Button(btn_frame, text="🗑️ Delete", command=self._delete_item)
        self.btn_del.pack(side=tk.LEFT, padx=6)

        # 5. Bottom Status Bar (Active Priority vs Fallback state)
        self.status_lbl = ttk.Label(
            main_container,
            text="💡 Custom Priority Queue active for this category.",
            style="Priority.SubHeader.TLabel"
        )
        self.status_lbl.pack(fill=tk.X, pady=(4, 0))

    def _on_slot_changed(self) -> None:
        self.current_slot = self.slot_var.get()
        self._refresh_table()
        if self.on_slot_change:
            try:
                self.on_slot_change(int(self.current_slot))
            except Exception:
                pass

    def _sync_slot_to_autoclicker(self) -> None:
        self.current_slot = self.slot_var.get()
        if self.on_slot_change:
            try:
                self.on_slot_change(int(self.current_slot))
                messagebox.showinfo(
                    "Account Slot Synced",
                    f"AutoClicker active slot successfully switched to Slot {self.current_slot}!",
                    parent=self.root
                )
            except Exception as e:
                messagebox.showerror("Sync Error", str(e), parent=self.root)

    def _on_category_changed(self, event) -> None:
        sel_idx = self.notebook.index(self.notebook.select())
        cats = ["buildings", "troops", "pets"]
        self.current_category = cats[sel_idx]
        self._refresh_table()

    def _refresh_table(self) -> None:
        # Clear current rows
        for item in self.tree.get_children():
            self.tree.delete(item)

        queue = self.pm.get_account_queue(self.current_slot, self.current_category)

        if not queue:
            # Show Brain Fallback indicator
            fallback = self.pm._get_brain_fallback_target(self.current_slot, self.current_category)
            fb_name = fallback.get("name", "Auto") if fallback else "Optimal Upgrade"
            self.status_lbl.configure(
                text=f"ℹ️ Priority list empty: Bot Brain Fallback Active ➔ Next recommendation: '{fb_name}'",
                foreground="#ffd166"
            )
            return

        all_completed = True
        found_active = False
        for idx, item in enumerate(queue):
            rank_str = f"#{idx + 1}"
            name = item.get("name", "Unknown")
            target_lvl = item.get("target_level", 1)

            curr_lvl = self.pm.get_current_level_from_memory(self.current_slot, name)
            curr_str = f"Lvl {curr_lvl}" if curr_lvl is not None else "Ready"

            is_done = item.get("status") == "completed" or item.get("completed") is True or (curr_lvl is not None and curr_lvl >= target_lvl)
            if is_done:
                display_name = f"-- {name} --"
                status_str = "✅ -- Completed (Skipped) --"
            else:
                display_name = name
                all_completed = False
                if not found_active:
                    status_str = "🟡 Active Priority (Next Upgrade)"
                    found_active = True
                else:
                    status_str = "⏳ Queued"

            self.tree.insert("", tk.END, iid=str(idx), values=(
                rank_str,
                display_name,
                curr_str,
                f"➔ Lvl {target_lvl}",
                status_str
            ))

        if all_completed:
            self.status_lbl.configure(
                text="✅ All user targets completed! Bot Brain Fallback Active until new targets are added.",
                foreground="#38b000"
            )
        else:
            next_target = self.pm.get_next_priority_target(self.current_slot, self.current_category)
            if next_target:
                self.status_lbl.configure(
                    text=f"🎯 Next Priority Upgrade: '{next_target['name']}' ➔ Lvl {next_target['target_level']}",
                    foreground="#06d6a0"
                )

    def _add_item_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title(f"Add Priority Upgrade ({self.current_category.title()})")
        dialog.geometry("380x200")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        frame = ttk.Frame(dialog, padding="15 15 15 15")
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frame, text=f"Select {self.current_category.rstrip('s').title()}:").grid(row=0, column=0, sticky=tk.W, pady=6)
        options = self.game_data.get(self.current_category, [])

        name_var = tk.StringVar(value=options[0] if options else "")
        combo = ttk.Combobox(frame, textvariable=name_var, values=options, state="normal", width=25)
        combo.grid(row=0, column=1, sticky=tk.W, pady=6)

        ttk.Label(frame, text="Target Level:").grid(row=1, column=0, sticky=tk.W, pady=6)
        level_var = tk.IntVar(value=2)
        spin = ttk.Spinbox(frame, from_=1, to=30, textvariable=level_var, width=10)
        spin.grid(row=1, column=1, sticky=tk.W, pady=6)

        def save():
            nm = name_var.get().strip()
            if not nm:
                messagebox.showwarning("Missing Name", "Please select or enter an upgrade name.", parent=dialog)
                return
            lvl = level_var.get()

            # Town Hall level constraint warning
            hall_req = self.pm.get_unit_hall_req(nm)
            acc_th = self.pm.get_account_th(self.current_slot)
            if hall_req is not None and acc_th < hall_req:
                proceed = messagebox.askyesno(
                    "Town Hall Requirement Warning",
                    f"⚠️ '{nm}' requires Town Hall {hall_req}, but Slot {self.current_slot} is currently TH{acc_th}.\n\n"
                    f"The bot will queue this item but automatically skip it until Town Hall {hall_req} is reached.\n\n"
                    f"Do you still want to add it?",
                    parent=dialog
                )
                if not proceed:
                    return

            self.pm.add_item(self.current_slot, self.current_category, nm, lvl)
            dialog.destroy()
            self._refresh_table()

        btn_box = ttk.Frame(frame)
        btn_box.grid(row=2, column=0, columnspan=2, pady=(15, 0))
        ttk.Button(btn_box, text="Save Priority", command=save).pack(side=tk.LEFT, padx=6)
        ttk.Button(btn_box, text="Cancel", command=dialog.destroy).pack(side=tk.LEFT, padx=6)

    def _edit_level_dialog(self) -> None:
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select Item", "Please select an item to edit.", parent=self.root)
            return

        idx = int(sel[0])
        queue = self.pm.get_account_queue(self.current_slot, self.current_category)
        if idx >= len(queue):
            return

        item = queue[idx]
        dialog = tk.Toplevel(self.root)
        dialog.title(f"Edit Target Level: {item['name']}")
        dialog.geometry("320x150")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        frame = ttk.Frame(dialog, padding="15 15 15 15")
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frame, text=f"Item: {item['name']}", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, columnspan=2, sticky=tk.W, pady=4)
        ttk.Label(frame, text="New Target Level:").grid(row=1, column=0, sticky=tk.W, pady=6)

        level_var = tk.IntVar(value=item.get("target_level", 2))
        spin = ttk.Spinbox(frame, from_=1, to=30, textvariable=level_var, width=10)
        spin.grid(row=1, column=1, sticky=tk.W, pady=6)

        def save():
            lvl = level_var.get()
            self.pm.update_item_target_level(self.current_slot, self.current_category, idx, lvl)
            dialog.destroy()
            self._refresh_table()

        btn_box = ttk.Frame(frame)
        btn_box.grid(row=2, column=0, columnspan=2, pady=(12, 0))
        ttk.Button(btn_box, text="Update", command=save).pack(side=tk.LEFT, padx=6)
        ttk.Button(btn_box, text="Cancel", command=dialog.destroy).pack(side=tk.LEFT, padx=6)

    def _move_up(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if idx > 0:
            self.pm.move_item(self.current_slot, self.current_category, idx, idx - 1)
            self._refresh_table()
            self.tree.selection_set(str(idx - 1))

    def _move_down(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        queue = self.pm.get_account_queue(self.current_slot, self.current_category)
        if idx < len(queue) - 1:
            self.pm.move_item(self.current_slot, self.current_category, idx, idx + 1)
            self._refresh_table()
            self.tree.selection_set(str(idx + 1))

    def _delete_item(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if messagebox.askyesno("Confirm Delete", "Remove this item from your priority queue?", parent=self.root):
            self.pm.remove_item(self.current_slot, self.current_category, idx)
            self._refresh_table()

    def run(self) -> None:
        if not self.is_toplevel:
            self.root.mainloop()

if __name__ == "__main__":
    app = PriorityManagerUI()
    app.run()
