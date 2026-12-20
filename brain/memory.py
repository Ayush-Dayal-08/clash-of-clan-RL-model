"""
Global Memory Graph: Persists and monitors live state across all 5 Clash of Clans accounts.
Maintains builders, remaining timers, wall capacities, and VIP priority tags.
"""

import json
import os
import time
from typing import Dict, List, Optional, Any
from spine.contracts import AccountSnapshot
import village_data_analyzer as vda

DEFAULT_ACCOUNTS_FILE = os.path.join("config", "accounts.json")
DEFAULT_GAME_DATA = "coc_game_data.json"

class GlobalMemoryGraph:
    def __init__(self, accounts_file: str = DEFAULT_ACCOUNTS_FILE, game_data_path: str = DEFAULT_GAME_DATA):
        self.accounts_file = accounts_file
        self.game_data_path = game_data_path
        self._analyzer = vda.VillageAnalyzer(db_path=game_data_path)
        self.accounts: Dict[str, AccountSnapshot] = {}
        self.load()

    def update_account(self, raw_json: Dict[str, Any], custom_name: Optional[str] = None) -> AccountSnapshot:
        """Parse raw export JSON and update this account's snapshot in the global memory graph."""
        tag = raw_json.get("tag", "").strip()
        if not tag:
            raise ValueError("Village data JSON missing required 'tag' field")

        parsed = self._analyzer.parse_village(raw_json)
        
        # 1. Builders & Timers (Buildings + Heroes both consume home builders)
        active_buildings = parsed.get("active_home_builders", [])
        active_heroes = parsed.get("active_heroes", [])
        busy_count = len(active_buildings) + len(active_heroes)

        # Builder Huts (1000015) count + B.O.B (1000064)
        b_huts = sum(b.get("cnt", 1) for b in raw_json.get("buildings", []) if b.get("data") == 1000015)
        bob_huts = sum(b.get("cnt", 1) for b in raw_json.get("buildings", []) if b.get("data") == 1000064)
        total_builders = raw_json.get("builder_count") if "builder_count" in raw_json else max(2, b_huts + bob_huts)
        free_builders = raw_json.get("free_builders") if "free_builders" in raw_json else max(0, total_builders - busy_count)
        
        all_busy = active_buildings + active_heroes
        timers = [b["remaining_sec"] for b in all_busy if "remaining_sec" in b]
        earliest_free_sec = min(timers) if timers else 0.0

        # 2. Potion Boosts
        raw_boosts = raw_json.get("boosts", {})
        builder_potion_sec = float(raw_boosts.get("builder_boost", 0))
        potion_speed = 10.0 if builder_potion_sec > 0 else 1.0

        existing_acc = self.accounts.get(tag)

        # 3. Walls & Wall Capacity
        candidate_th = raw_json.get("th_level") or parsed.get("th_level")
        if candidate_th and candidate_th > 1:
            th_level = candidate_th
        elif existing_acc and existing_acc.th_level > 1:
            th_level = existing_acc.th_level
        else:
            th_level = candidate_th or 1

        candidate_lab = raw_json.get("lab_level") or parsed.get("lab_level")
        if candidate_lab and candidate_lab > 1:
            lab_level = candidate_lab
        elif existing_acc and existing_acc.lab_level > 1:
            lab_level = existing_acc.lab_level
        else:
            lab_level = candidate_lab or 1

        walls = [b for b in raw_json.get("buildings", []) if b.get("data") == 1000010]
        wall_counts: Dict[int, int] = {}
        for w in walls:
            lvl = w.get("lvl", 1)
            wall_counts[lvl] = wall_counts.get(lvl, 0) + w.get("cnt", 1)

        # Max wall level for this TH (approx: TH lvl + 1 for TH >= 9; TH lvl for TH <= 8)
        # For TH5: max lvl is 5. For TH7: max is 7. For TH8: max is 8. For TH17: max is 18.
        max_wall_lvl_map = {
            1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7, 8: 8,
            9: 10, 10: 11, 11: 12, 12: 13, 13: 14, 14: 15, 15: 16, 16: 17, 17: 18
        }
        max_wall_lvl = max_wall_lvl_map.get(th_level, th_level)
        
        unmaxed_count = sum(cnt for lvl, cnt in wall_counts.items() if lvl < max_wall_lvl)
        # Approximate gold absorbing capacity (50k for low TH to 7M for TH17)
        avg_cost_per_wall = 50000 if th_level <= 6 else (200000 if th_level <= 8 else 3000000)
        wall_capacity = unmaxed_count * avg_cost_per_wall

        # 4. Priority (TH17 is P0 VIP) & Slot Index
        priority = 0 if th_level >= 17 else 1
        existing_acc = self.accounts.get(tag)
        slot_index = existing_acc.slot_index if existing_acc else (len(self.accounts) + 1)

        name = custom_name or (existing_acc.name if existing_acc else f"TH{th_level}_{tag[-4:]}")

        snapshot = AccountSnapshot(
            tag=tag,
            name=name,
            th_level=th_level,
            lab_level=lab_level,
            builder_count=total_builders,
            free_builders=free_builders,
            earliest_free_sec=earliest_free_sec,
            busy_upgrades=all_busy,
            wall_counts=wall_counts,
            unmaxed_walls_count=unmaxed_count,
            wall_absorb_capacity_gold=wall_capacity,
            potion_speed=potion_speed,
            potion_remaining_sec=builder_potion_sec,
            last_updated=time.time(),
            priority=priority,
            slot_index=slot_index,
            gold=int(raw_json.get("gold", getattr(existing_acc, "gold", 0) if existing_acc else 0)),
            elixir=int(raw_json.get("elixir", getattr(existing_acc, "elixir", 0) if existing_acc else 0)),
            dark_elixir=int(raw_json.get("dark_elixir", getattr(existing_acc, "dark_elixir", 0) if existing_acc else 0))
        )

        self.accounts[tag] = snapshot
        self.save()
        return snapshot

    def get_account(self, tag: str) -> Optional[AccountSnapshot]:
        return self.accounts.get(tag)

    def get_main_account(self) -> Optional[AccountSnapshot]:
        """Return the Priority-0 (TH17) main account."""
        mains = [acc for acc in self.accounts.values() if acc.priority == 0]
        if mains:
            return mains[0]
        # Fallback to highest TH
        if self.accounts:
            return max(self.accounts.values(), key=lambda a: a.th_level)
        return None

    def get_all_accounts(self) -> List[AccountSnapshot]:
        return list(self.accounts.values())

    def get_account_by_slot(self, slot: int) -> Optional[AccountSnapshot]:
        """Retrieve an account snapshot by its 1-indexed Supercell ID slot."""
        for acc in self.accounts.values():
            if acc.slot_index == slot:
                return acc
        return None

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.accounts_file), exist_ok=True)
            data = {}
            for tag, acc in self.accounts.items():
                data[tag] = {
                    "tag": acc.tag,
                    "name": acc.name,
                    "th_level": acc.th_level,
                    "lab_level": acc.lab_level,
                    "builder_count": acc.builder_count,
                    "free_builders": acc.free_builders,
                    "earliest_free_sec": acc.earliest_free_sec,
                    "busy_upgrades": acc.busy_upgrades,
                    "wall_counts": acc.wall_counts,
                    "unmaxed_walls_count": acc.unmaxed_walls_count,
                    "wall_absorb_capacity_gold": acc.wall_absorb_capacity_gold,
                    "potion_speed": acc.potion_speed,
                    "potion_remaining_sec": acc.potion_remaining_sec,
                    "last_updated": acc.last_updated,
                    "priority": acc.priority,
                    "slot_index": acc.slot_index,
                    "gold": getattr(acc, "gold", 0),
                    "elixir": getattr(acc, "elixir", 0),
                    "dark_elixir": getattr(acc, "dark_elixir", 0)
                }
            with open(self.accounts_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def load(self) -> None:
        if not os.path.exists(self.accounts_file):
            return
        try:
            with open(self.accounts_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            for idx, (tag, d) in enumerate(data.items(), start=1):
                self.accounts[tag] = AccountSnapshot(
                    tag=d["tag"],
                    name=d.get("name", tag),
                    th_level=d.get("th_level", 1),
                    lab_level=d.get("lab_level", 1),
                    builder_count=d.get("builder_count", 2),
                    free_builders=d.get("free_builders", 2),
                    earliest_free_sec=d.get("earliest_free_sec", 0.0),
                    busy_upgrades=d.get("busy_upgrades", []),
                    wall_counts={int(k): v for k, v in d.get("wall_counts", {}).items()},
                    unmaxed_walls_count=d.get("unmaxed_walls_count", 0),
                    wall_absorb_capacity_gold=d.get("wall_absorb_capacity_gold", 0),
                    potion_speed=d.get("potion_speed", 1.0),
                    potion_remaining_sec=d.get("potion_remaining_sec", 0.0),
                    last_updated=d.get("last_updated", time.time()),
                    priority=d.get("priority", 1),
                    slot_index=d.get("slot_index", idx),
                    gold=d.get("gold", 0),
                    elixir=d.get("elixir", 0),
                    dark_elixir=d.get("dark_elixir", 0)
                )
        except Exception:
            pass
