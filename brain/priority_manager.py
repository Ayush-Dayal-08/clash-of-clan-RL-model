"""
priority_manager.py — Multi-Account, Category-Wise Upgrade Priority Engine
===========================================================================
Manages user-defined upgrade priority lists per account (Slots 1-5) and per category:
  - buildings (Defenses, Resources, Traps, Storages)
  - troops (Laboratory Troops, Spells, Siege Machines)
  - pets (Hero Pets)

Features:
  - User Priority First: Evaluates target_level vs current_level.
  - Zero-Time-Waste: If current_level < target_level, item remains active priority across cycles.
  - Brain Fallback: If user list is empty or all targets reached, falls back to TH strategy priority.
  - Automatic Re-engagement: When user adds new items, bot immediately shifts back to user list.
  - Real-time JSON persistence to config/user_priority.json.
"""

import os
import json
import logging
from typing import Dict, List, Any, Optional, Tuple

logger = logging.getLogger("Brain.PriorityManager")

DEFAULT_PRIORITY_FILE = os.path.join("config", "user_priority.json")

# November 2026 Default Upgrade Priorities (Meta Recommendations)
DEFAULT_META_2026 = {
    "1": {
        "buildings": [
            {"name": "Hero Hall", "target_level": 2, "status": "pending"},
            {"name": "Pet House", "target_level": 10, "status": "pending"},
            {"name": "Monolith", "target_level": 3, "status": "pending"},
            {"name": "Ricochet Cannon", "target_level": 2, "status": "pending"},
            {"name": "Multi-Archer Tower", "target_level": 2, "status": "pending"}
        ],
        "troops": [
            {"name": "Sneaky Goblin", "target_level": 9, "status": "pending"}
        ],
        "pets": [
            {"name": "Spirit Fox", "target_level": 10, "status": "pending"}
        ]
    },
    "2": {
        "buildings": [
            {"name": "Army Camp", "target_level": 6, "status": "pending"},
            {"name": "Barracks", "target_level": 10, "status": "pending"},
            {"name": "Laboratory", "target_level": 6, "status": "pending"},
            {"name": "Clan Castle", "target_level": 4, "status": "pending"},
            {"name": "Air Defense", "target_level": 6, "status": "pending"}
        ],
        "troops": [],
        "pets": []
    },
    "3": {
        "buildings": [
            {"name": "Army Camp", "target_level": 5, "status": "pending"},
            {"name": "Barracks", "target_level": 9, "status": "pending"},
            {"name": "Laboratory", "target_level": 5, "status": "pending"},
            {"name": "Clan Castle", "target_level": 3, "status": "pending"}
        ],
        "troops": [],
        "pets": []
    },
    "4": {
        "buildings": [
            {"name": "Army Camp", "target_level": 8, "status": "pending"},
            {"name": "Barracks", "target_level": 12, "status": "pending"},
            {"name": "Laboratory", "target_level": 9, "status": "pending"},
            {"name": "Clan Castle", "target_level": 6, "status": "pending"},
            {"name": "Eagle Artillery", "target_level": 2, "status": "pending"}
        ],
        "troops": [],
        "pets": []
    },
    "5": {
        "buildings": [
            {"name": "Army Camp", "target_level": 4, "status": "pending"},
            {"name": "Barracks", "target_level": 7, "status": "pending"},
            {"name": "Laboratory", "target_level": 3, "status": "pending"},
            {"name": "Clan Castle", "target_level": 2, "status": "pending"}
        ],
        "troops": [],
        "pets": []
    }
}

class PriorityManager:
    def __init__(self, priority_file: str = DEFAULT_PRIORITY_FILE, accounts_file: str = "config/accounts.json"):
        self.priority_file = priority_file
        self.accounts_file = accounts_file
        self.data: Dict[str, Any] = {"accounts": {}}
        self.load()

    def _init_default_structure(self) -> None:
        """Initialize default structure for 5 accounts if not present."""
        default_accounts = {
            "1": {"name": "Main TH17", "tag": "#L80L2C2YQ", "th": 17},
            "2": {"name": "Acc 2", "tag": "#GGULV9YY0", "th": 8},
            "3": {"name": "Acc 3", "tag": "#R0J82RJVJ", "th": 7},
            "4": {"name": "Acc 4", "tag": "#22CUVV0JQ", "th": 11},
            "5": {"name": "Acc 5", "tag": "#GGVPY22P0", "th": 5}
        }
        # Attempt to read live account names/tags from accounts.json
        if os.path.isfile(self.accounts_file):
            try:
                with open(self.accounts_file, "r", encoding="utf-8") as f:
                    accs = json.load(f)
                    for tag, d in accs.items():
                        slot = str(d.get("slot_index", 1))
                        default_accounts[slot] = {
                            "name": d.get("name", f"Slot {slot}"),
                            "tag": tag,
                            "th": d.get("th_level", 1)
                        }
            except Exception:
                pass

        if "accounts" not in self.data:
            self.data["accounts"] = {}

        for slot, info in default_accounts.items():
            if slot not in self.data["accounts"]:
                self.data["accounts"][slot] = {
                    "name": info["name"],
                    "tag": info["tag"],
                    "th": info["th"],
                    "buildings": [],
                    "troops": [],
                    "pets": []
                }
            else:
                # Ensure all categories exist and sync metadata with accounts.json
                acc_entry = self.data["accounts"][slot]
                acc_entry["name"] = info["name"]
                acc_entry["tag"] = info["tag"]
                acc_entry["th"] = info["th"]
                for cat in ("buildings", "troops", "pets"):
                    if cat not in acc_entry:
                        acc_entry[cat] = []

    def load(self) -> None:
        """Load user priorities from disk."""
        if os.path.isfile(self.priority_file):
            try:
                with open(self.priority_file, "r", encoding="utf-8") as f:
                    self.data = json.load(f)
            except Exception as e:
                logger.warning(f"Could not parse {self.priority_file}: {e}")
                self.data = {"accounts": {}}
        self._init_default_structure()

    def save(self) -> None:
        """Persist user priorities to disk."""
        try:
            os.makedirs(os.path.dirname(self.priority_file), exist_ok=True)
            with open(self.priority_file, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save priority list to {self.priority_file}: {e}")

    def get_account_queue(self, slot: str, category: str) -> List[Dict[str, Any]]:
        """Return the priority queue for a specific account slot and category."""
        slot = str(slot)
        acc = self.data.get("accounts", {}).get(slot, {})
        return acc.get(category, [])

    def add_item(self, slot: str, category: str, name: str, target_level: int) -> Dict[str, Any]:
        """Add an upgrade item to the priority list for an account and category."""
        slot = str(slot)
        if slot not in self.data["accounts"]:
            self._init_default_structure()

        queue = self.data["accounts"][slot].setdefault(category, [])
        item = {
            "name": name.strip(),
            "target_level": int(target_level),
            "status": "pending"
        }
        queue.append(item)
        self.save()
        logger.info(f"Added priority item to Slot {slot} [{category}]: {name} -> Lvl {target_level}")
        return item

    def remove_item(self, slot: str, category: str, index: int) -> bool:
        """Remove an item at the specified index."""
        slot = str(slot)
        queue = self.get_account_queue(slot, category)
        if 0 <= index < len(queue):
            removed = queue.pop(index)
            self.save()
            logger.info(f"Removed priority item from Slot {slot} [{category}]: {removed.get('name')}")
            return True
        return False

    def move_item(self, slot: str, category: str, from_index: int, to_index: int) -> bool:
        """Move an item from one index to another to adjust priority rank."""
        slot = str(slot)
        queue = self.get_account_queue(slot, category)
        if 0 <= from_index < len(queue) and 0 <= to_index < len(queue):
            item = queue.pop(from_index)
            queue.insert(to_index, item)
            self.save()
            return True
        return False

    def update_item_target_level(self, slot: str, category: str, index: int, new_target_level: int) -> bool:
        """Update the target level of an existing item."""
        slot = str(slot)
        queue = self.get_account_queue(slot, category)
        if 0 <= index < len(queue):
            queue[index]["target_level"] = int(new_target_level)
            queue[index]["status"] = "pending"
            self.save()
            return True
        return False

    def mark_item_completed(self, slot: str, category: str, name: str, level: Optional[int] = None) -> bool:
        """Marks an item as completed with visual strikethrough (--a--)."""
        slot = str(slot)
        queue = self.get_account_queue(slot, category)
        clean_name = name.strip().lower()
        for item in queue:
            if item.get("name", "").strip().lower() == clean_name:
                item["status"] = "completed"
                item["completed"] = True
                tgt = level if level is not None else item.get("target_level", 1)
                item["target_level"] = tgt
                item["visual_label"] = f"-- {item.get('name')} Lvl {tgt} --"
                self.save()
                logger.info(f"✅ [PriorityManager] Marked '{item.get('name')}' as completed (--a--) for Slot {slot} [{category}].")
                return True
        return False

    def get_current_level_from_memory(self, slot: str, item_name: str) -> Optional[int]:
        """Look up the current live level of an item from memory / accounts.json."""
        slot = str(slot)
        acc_tag = self.data.get("accounts", {}).get(slot, {}).get("tag", "")
        if not acc_tag or not os.path.isfile(self.accounts_file):
            return None

        try:
            with open(self.accounts_file, "r", encoding="utf-8") as f:
                accs = json.load(f)
                acc_data = accs.get(acc_tag, {})

            # 1. Check busy upgrades in account snapshot
            busy_list = acc_data.get("busy_upgrades", [])
            for u in busy_list:
                if u.get("name", "").lower() == item_name.lower():
                    # Return target_lvl if currently upgrading, else current_lvl
                    return u.get("target_lvl", u.get("current_lvl"))

            # 2. Check if we have village export data in logs or raw memory
            # Fallback to None if not explicitly tracked yet
            return None
        except Exception:
            return None

    def _ensure_db_loaded(self) -> None:
        """Lazy load coc_game_data.json mapping dictionary."""
        if not hasattr(self, "_db_by_id") or not self._db_by_id:
            db_path = "coc_game_data.json"
            if os.path.isfile(db_path):
                try:
                    with open(db_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    self._db_by_id = data.get("by_id", {})
                    self._db_by_name = data.get("by_name", {})
                except Exception as e:
                    logger.warning(f"Failed to load coc_game_data.json: {e}")
                    self._db_by_id = {}
                    self._db_by_name = {}
            else:
                self._db_by_id = {}
                self._db_by_name = {}

    @staticmethod
    def _calc_max_lvl_for_hall(ent: Dict[str, Any], hall_level: int) -> int:
        levels = ent.get("levels", {})
        if not levels:
            return int(ent.get("max_level", 0) or 0)
        best = 0
        for lvl_str, info in levels.items():
            try:
                lvl_num = int(lvl_str)
            except ValueError:
                continue
            req = info.get("hall_req")
            if req is None or req <= hall_level:
                if lvl_num > best:
                    best = lvl_num
        return best

    def _load_fallback_raw_data(self, slot: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Auto-loads latest village snapshot only if it matches the target account slot."""
        expected_tag = ""
        if slot is not None:
            slot_str = str(slot)
            expected_tag = self.data.get("accounts", {}).get(slot_str, {}).get("tag", "").strip()

        state_file = os.path.join("config", "fresh_brain_state.json")
        if os.path.isfile(state_file):
            try:
                with open(state_file, "r", encoding="utf-8") as f:
                    state = json.load(f)
                    snap = state.get("latest_snapshot")
                    if isinstance(snap, dict) and snap:
                        snap_tag = snap.get("tag", "").strip()
                        if not expected_tag or not snap_tag or snap_tag == expected_tag:
                            return snap
            except Exception:
                pass
        raw_file = os.path.join("config", "village_raw_data.json")
        if os.path.isfile(raw_file):
            try:
                with open(raw_file, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                    if isinstance(raw, dict) and raw:
                        raw_tag = raw.get("tag", "").strip()
                        if not expected_tag or not raw_tag or raw_tag == expected_tag:
                            return raw
            except Exception:
                pass
        return None

    def get_item_rd_status(self, item_name: str, category: str, raw_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Inspects live raw village JSON or parsed snapshot to determine:
        - current_lvl: level of the next copy needing upgrade (lowest unmaxed or idle unmaxed), or highest if all maxed
        - lowest_lvl: minimum level across all copies
        - highest_lvl: maximum level across all copies
        - lowest_unmaxed_lvl: minimum level among unmaxed copies
        - lowest_idle_unmaxed_lvl: minimum level among idle unmaxed copies (ready to upgrade)
        - total_count: total copies in village
        - idle_count: copies not currently upgrading
        - upgrading_count: copies currently upgrading
        - is_upgrading: whether any copy is currently upgrading
        - all_copies_busy: True if no copy can be upgraded (all busy, or lab/pet house facility busy)
        - can_start_upgrade_now: True if a free builder/lab/pet can legally start an upgrade right now
        - upgrading_target_lvl: target level of upgrading copy (if any)
        - remaining_sec: max remaining timer seconds among active upgrades
        - max_allowed: maximum level attainable at current Town Hall / Lab / Pet House
        - is_maxed / is_fully_maxed: True ONLY if ALL copies are at or upgrading to max level for TH / Lab / Pet House
        """
        self._ensure_db_loaded()
        clean_name = item_name.strip().lower()

        # Check if raw_data is a parsed snapshot (from raw_collector.py)
        is_snapshot = "defenses" in raw_data or "troops" in raw_data or "th_level" in raw_data

        # Determine facility availability (Lab / Pet House)
        lab_is_idle = True
        pet_is_idle = True
        if is_snapshot:
            lab_is_idle = bool(raw_data.get("lab_idle", True))
            pet_is_idle = bool(raw_data.get("pet_idle", True))
        else:
            for u in (raw_data.get("units", []) or []) + (raw_data.get("spells", []) or []) + (raw_data.get("siege_machines", []) or []):
                if float(u.get("timer", 0) or 0) > 0:
                    lab_is_idle = False
                    break
            for p in (raw_data.get("pets", []) or []):
                if float(p.get("timer", 0) or 0) > 0:
                    pet_is_idle = False
                    break

        all_entries: List[Dict[str, Any]] = []

        if is_snapshot:
            lists_to_check = []
            if category == "buildings":
                lists_to_check = [
                    (raw_data.get("defenses", []), "max_for_th"),
                    (raw_data.get("buildings_other", []), "max_for_th"),
                    (raw_data.get("traps", []), "max_for_th"),
                    (raw_data.get("heroes", []), "max_for_th"),
                ]
            elif category == "troops":
                lists_to_check = [
                    (raw_data.get("troops", []), "max_for_lab"),
                    (raw_data.get("spells", []), "max_for_lab"),
                    (raw_data.get("sieges", []), "max_for_lab"),
                ]
            elif category == "pets":
                lists_to_check = [
                    (raw_data.get("pets", []), "max_for_pet_house"),
                ]

            for item_list, max_key in lists_to_check:
                for it in item_list:
                    if it.get("name", "").strip().lower() == clean_name:
                        lvl = int(it.get("lvl", 1) or 1)
                        cnt = int(it.get("cnt", 1) or 1)
                        m_val = int(it.get(max_key, 0) or 0)
                        upg = bool(it.get("upgrading", False))
                        rem = float(it.get("remaining_sec", 0) or 0)
                        all_entries.append({
                            "lvl": lvl,
                            "cnt": cnt,
                            "max_allowed": m_val,
                            "upgrading": upg or rem > 0,
                            "remaining_sec": rem,
                        })
        else:
            th_lvl = 1
            lab_lvl = 0
            pet_lvl = 0
            for b in raw_data.get("buildings", []):
                did = b.get("data")
                blvl = int(b.get("lvl", 1) or 1)
                if did == 1000001:
                    th_lvl = blvl
                elif did == 1000007:
                    lab_lvl = max(lab_lvl, blvl)
                elif did == 1000068:
                    pet_lvl = max(pet_lvl, blvl)

            raw_lists = []
            if category == "buildings":
                raw_lists = [
                    (raw_data.get("buildings", []), th_lvl),
                    (raw_data.get("traps", []), th_lvl),
                    (raw_data.get("heroes", []), th_lvl),
                ]
            elif category == "troops":
                raw_lists = [
                    (raw_data.get("units", []), lab_lvl),
                    (raw_data.get("spells", []), lab_lvl),
                    (raw_data.get("siege_machines", []), lab_lvl),
                ]
            elif category == "pets":
                raw_lists = [
                    (raw_data.get("pets", []), pet_lvl),
                ]

            for raw_list, hall_lvl in raw_lists:
                for item in raw_list:
                    did_str = str(item.get("data"))
                    ent = self._db_by_id.get(did_str, {})
                    ename = ent.get("name", "").strip().lower()
                    if ename == clean_name:
                        lvl = int(item.get("lvl", 1) or 1)
                        cnt = int(item.get("cnt", 1) or 1)
                        timer = float(item.get("timer", 0) or 0)
                        m_val = self._calc_max_lvl_for_hall(ent, hall_lvl)
                        all_entries.append({
                            "lvl": lvl,
                            "cnt": cnt,
                            "max_allowed": m_val,
                            "upgrading": timer > 0,
                            "remaining_sec": timer,
                        })

        if not all_entries:
            return {
                "current_lvl": None,
                "lowest_lvl": None,
                "highest_lvl": None,
                "lowest_unmaxed_lvl": None,
                "lowest_idle_unmaxed_lvl": None,
                "total_count": 0,
                "idle_count": 0,
                "upgrading_count": 0,
                "is_upgrading": False,
                "all_copies_busy": False,
                "can_start_upgrade_now": False,
                "upgrading_target_lvl": None,
                "remaining_sec": 0.0,
                "max_allowed": 0,
                "is_maxed": False,
                "is_fully_maxed": False,
            }

        total_count = sum(e["cnt"] for e in all_entries)
        upgrading_count = sum(e["cnt"] for e in all_entries if e["upgrading"])
        idle_count = total_count - upgrading_count
        highest_lvl = max(e["lvl"] for e in all_entries)
        lowest_lvl = min(e["lvl"] for e in all_entries)
        max_allowed = max(e["max_allowed"] for e in all_entries)

        is_upgrading = upgrading_count > 0
        upgrading_target_lvl = max((e["lvl"] + 1 for e in all_entries if e["upgrading"]), default=None)
        remaining_sec = max((e["remaining_sec"] for e in all_entries if e["upgrading"]), default=0.0)

        # Unmaxed analysis
        unmaxed_entries = [e for e in all_entries if max_allowed > 0 and e["lvl"] < max_allowed]
        lowest_unmaxed_lvl = min((e["lvl"] for e in unmaxed_entries), default=None)

        idle_unmaxed_entries = [
            e for e in all_entries
            if not e["upgrading"] and max_allowed > 0 and e["lvl"] < max_allowed
        ]
        lowest_idle_unmaxed_lvl = min((e["lvl"] for e in idle_unmaxed_entries), default=None)

        # Level representation: prefer lowest idle unmaxed, then lowest unmaxed, else highest
        if lowest_idle_unmaxed_lvl is not None:
            current_lvl = lowest_idle_unmaxed_lvl
        elif lowest_unmaxed_lvl is not None:
            current_lvl = lowest_unmaxed_lvl
        else:
            current_lvl = highest_lvl

        # Full Maxed Evaluation: ALL copies must be at max_allowed or upgrading to max_allowed
        is_fully_maxed = False
        if max_allowed > 0 and total_count > 0:
            unmaxed_effective = 0
            for e in all_entries:
                eff_lvl = e["lvl"] + (1 if e["upgrading"] else 0)
                if eff_lvl < max_allowed:
                    unmaxed_effective += e["cnt"]
            is_fully_maxed = (unmaxed_effective == 0)

        # Can Start Upgrade Now (One Builder Per Building / Facility Lock)
        can_start_upgrade_now = False
        all_copies_busy = False

        if category == "buildings":
            # In Clash of Clans: ONLY ONE BUILDER CAN WORK ON A BUILDING AT A TIME.
            # If all copies are currently upgrading or maxed, no builder can start.
            if idle_unmaxed_entries:
                can_start_upgrade_now = True
                all_copies_busy = False
            else:
                can_start_upgrade_now = False
                all_copies_busy = True if (upgrading_count >= total_count or is_fully_maxed) else False
        elif category == "troops":
            # Laboratory can only research ONE unit at a time
            if lab_is_idle and not is_fully_maxed:
                can_start_upgrade_now = True
                all_copies_busy = False
            else:
                can_start_upgrade_now = False
                all_copies_busy = True
        elif category == "pets":
            # Pet House can only upgrade ONE pet at a time
            if pet_is_idle and not is_fully_maxed:
                can_start_upgrade_now = True
                all_copies_busy = False
            else:
                can_start_upgrade_now = False
                all_copies_busy = True

        return {
            "current_lvl": current_lvl,
            "lowest_lvl": lowest_lvl,
            "highest_lvl": highest_lvl,
            "lowest_unmaxed_lvl": lowest_unmaxed_lvl,
            "lowest_idle_unmaxed_lvl": lowest_idle_unmaxed_lvl,
            "total_count": total_count,
            "idle_count": idle_count,
            "upgrading_count": upgrading_count,
            "is_upgrading": is_upgrading,
            "all_copies_busy": all_copies_busy,
            "can_start_upgrade_now": can_start_upgrade_now,
            "upgrading_target_lvl": upgrading_target_lvl,
            "remaining_sec": remaining_sec,
            "max_allowed": max_allowed,
            "is_maxed": is_fully_maxed,
            "is_fully_maxed": is_fully_maxed,
        }

    def clean_maxed_priorities(self, slot: Any, raw_data_or_snap: Dict[str, Any]) -> List[str]:
        """
        Scans all categories (buildings, troops, pets) in user priority list for this account slot:
        Automatically REMOVES any item that:
        1. Is already maxed for the current Town Hall / Laboratory / Pet House.
        2. Has reached or exceeded its target level (current_lvl >= target_level).
        3. Is actively upgrading to or beyond its target level (upgrading_target_lvl >= target_level).
        4. Is marked as 'completed'.

        Persists config/user_priority.json immediately and returns list of removal notices.
        """
        slot_str = str(slot)
        if slot_str not in self.data.get("accounts", {}):
            return []

        removed_msgs: List[str] = []

        for category in ("buildings", "troops", "pets"):
            queue = self.get_account_queue(slot_str, category)
            if not queue:
                continue

            retained: List[Dict[str, Any]] = []

            for item in queue:
                name = item.get("name", "").strip()
                target_lvl = item.get("target_level")

                # If already marked completed
                if str(item.get("status", "")).lower() == "completed" or item.get("completed"):
                    msg = f"Slot {slot_str} [{category}]: Removed '{name}' (Target Lvl {target_lvl} already completed)."
                    logger.info(f"🧹 [PriorityManager] {msg}")
                    removed_msgs.append(msg)
                    continue

                status = self.get_item_rd_status(name, category, raw_data_or_snap)
                curr_lvl = status.get("current_lvl")
                max_allowed = status.get("max_allowed", 0)
                is_maxed = status.get("is_maxed", False)
                is_upgrading = status.get("is_upgrading", False)
                upg_target = status.get("upgrading_target_lvl")

                # Condition 1: Already maxed for this Town Hall / Lab / Pet House
                if is_maxed:
                    hall_type = "TH" if category == "buildings" else ("Lab" if category == "troops" else "Pet House")
                    lvl_display = f"Lvl {curr_lvl}" if curr_lvl is not None else "Current Lvl"
                    msg = f"Slot {slot_str} [{category}]: Removed '{name}' ({lvl_display} is already MAXED for {hall_type}, Max: Lvl {max_allowed})."
                    logger.info(f"🧹 [PriorityManager] {msg}")
                    removed_msgs.append(msg)
                    continue

                # Condition 2: Target level reached or exceeded across ALL copies in live village
                lowest_lvl = status.get("lowest_lvl", curr_lvl)
                if target_lvl is not None and lowest_lvl is not None and lowest_lvl >= target_lvl:
                    msg = f"Slot {slot_str} [{category}]: Removed '{name}' (All copies reached target Lvl {target_lvl}, Lowest: Lvl {lowest_lvl})."
                    logger.info(f"🧹 [PriorityManager] {msg}")
                    removed_msgs.append(msg)
                    continue

                # Condition 3: Actively upgrading to target level AND no unreached idle copies remaining
                if target_lvl is not None and is_upgrading and upg_target is not None and upg_target >= target_lvl:
                    unreached_idle = status.get("lowest_idle_unmaxed_lvl")
                    if unreached_idle is None or unreached_idle >= target_lvl:
                        msg = f"Slot {slot_str} [{category}]: Removed '{name}' (Actively upgrading to target Lvl {upg_target})."
                        logger.info(f"🧹 [PriorityManager] {msg}")
                        removed_msgs.append(msg)
                        continue

                # Otherwise keep pending/in_progress in queue
                item["status"] = "in_progress" if status.get("all_copies_busy") or is_upgrading else "pending"
                if curr_lvl is not None:
                    item["current_level"] = curr_lvl
                retained.append(item)

            self.data["accounts"][slot_str][category] = retained

        if removed_msgs:
            self.save()

        return removed_msgs

    def sync_with_rd(self, slot: int, raw_data: Dict[str, Any]) -> List[str]:
        """
        Synchronizes user priority list for the given account slot using live Raw Data (RD):
        1. Compares each queued priority item against live status.
        2. If item has reached or exceeded target_level: REMOVE from priority list.
        3. If builder/lab/pet is actively upgrading this item to target_level:
           Goal reached! REMOVE from priority list.
        4. If it is a multi-level upgrade (e.g. 2 levels up needed: 8 -> 10) and an upgrade is in progress (8 -> 9):
           Mark status='in_progress', builder is busy, so do NOT trigger duplicate upgrade while busy.
        5. Persists config/user_priority.json immediately.
        """
        slot_str = str(slot)
        if slot_str not in self.data.get("accounts", {}):
            return []

        changes: List[str] = []

        for category in ("buildings", "troops", "pets"):
            queue = self.get_account_queue(slot_str, category)
            if not queue:
                continue

            retained: List[Dict[str, Any]] = []

            for item in queue:
                name = item.get("name", "")
                target_lvl = item.get("target_level", 1)

                status = self.get_item_rd_status(name, category, raw_data)
                curr_lvl = status.get("current_lvl")
                is_upgrading = status.get("is_upgrading", False)
                upgrading_target_lvl = status.get("upgrading_target_lvl")

                # Case 1: Already reached or exceeded target level in live village
                if curr_lvl is not None and curr_lvl >= target_lvl:
                    item["status"] = "completed"
                    item["completed"] = True
                    item["current_level"] = curr_lvl
                    item["visual_label"] = f"-- {name} Lvl {target_lvl} --"
                    retained.append(item)
                    msg = f"Slot {slot} [{category}]: '{name}' has reached target Lvl {target_lvl} (Current: Lvl {curr_lvl}) ➔ Marked Completed (--a--)."
                    logger.info(f"✅ [PriorityManager] {msg}")
                    changes.append(msg)
                    continue

                # Case 2: Builder/Lab/Pet is actively upgrading this unit to target level
                elif is_upgrading and upgrading_target_lvl is not None and upgrading_target_lvl >= target_lvl:
                    item["status"] = "completed"
                    item["completed"] = True
                    item["current_level"] = upgrading_target_lvl
                    item["upgrading_to"] = upgrading_target_lvl
                    item["visual_label"] = f"-- {name} Lvl {target_lvl} --"
                    retained.append(item)
                    msg = f"Slot {slot} [{category}]: '{name}' is actively upgrading to target Lvl {upgrading_target_lvl} ➔ Marked Completed (--a--)."
                    logger.info(f"🔨 [PriorityManager] {msg}")
                    changes.append(msg)
                    continue

                # Case 3: Upgrading, but target is higher (e.g. 2 time level up: 8 -> 9 active, target 10)
                elif is_upgrading:
                    item["status"] = "in_progress"
                    item["current_level"] = curr_lvl
                    item["upgrading_to"] = upgrading_target_lvl
                    item["levels_remaining"] = max(0, target_lvl - upgrading_target_lvl)
                    retained.append(item)
                    msg = (
                        f"Slot {slot} [{category}]: '{name}' is in progress (Lvl {upgrading_target_lvl}), "
                        f"remaining target: Lvl {target_lvl} ({item['levels_remaining']} step remaining)."
                    )
                    logger.info(f"⏳ [PriorityManager] {msg}")
                    changes.append(msg)

                # Case 4: Not yet upgrading and below target
                else:
                    item["status"] = "pending"
                    if curr_lvl is not None:
                        item["current_level"] = curr_lvl
                        item["levels_remaining"] = max(0, target_lvl - curr_lvl)
                    retained.append(item)

            self.data["accounts"][slot_str][category] = retained

        if changes:
            self.save()

        return changes

    def get_account_th(self, slot: str) -> int:
        """Get live Town Hall level for an account slot."""
        slot = str(slot)
        if os.path.isfile(self.accounts_file):
            try:
                with open(self.accounts_file, "r", encoding="utf-8") as f:
                    accs = json.load(f)
                    for tag, d in accs.items():
                        if str(d.get("slot_index", 1)) == slot:
                            return int(d.get("th_level", 1))
            except Exception:
                pass
        return int(self.data.get("accounts", {}).get(slot, {}).get("th", 17))

    def get_unit_hall_req(self, unit_name: str) -> Optional[int]:
        """Look up the minimum Town Hall level required for a unit/building."""
        if not unit_name:
            return None
        u_clean = unit_name.strip().lower()

        FAST_HALL_REQS = {
            # Buildings & Defenses
            "pet house": 14,
            "monolith": 15,
            "spell tower": 15,
            "eagle artillery": 11,
            "scattershot": 13,
            "ricochet cannon": 16,
            "multi-archer tower": 16,
            "blacksmith": 8,
            "workshop": 12,
            "grand warden": 11,
            "royal champion": 13,
            "minion prince": 9,
            "furnace": 16,
            # Hero Pets (unlock at TH14 with Pet House)
            "l.a.s.s.i": 14,
            "electro owl": 14,
            "mighty yak": 14,
            "unicorn": 14,
            "frosty": 15,
            "diggy": 15,
            "poison lizard": 15,
            "phoenix": 15,
            "spirit fox": 16,
            "angry jelly": 16,
            "sneezy": 17,
            "greedy raven": 17,
            # Army & Laboratory Research: Troops
            "barbarian": 1,
            "archer": 1,
            "giant": 1,
            "goblin": 2,
            "wall breaker": 3,
            "balloon": 4,
            "wizard": 5,
            "healer": 6,
            "dragon": 7,
            "p.e.k.k.a": 8,
            "baby dragon": 9,
            "miner": 10,
            "electro dragon": 11,
            "yeti": 12,
            "dragon rider": 13,
            "electro titan": 14,
            "root rider": 15,
            "thrower": 16,
            "meteor golem": 17,
            "minion": 7,
            "hog rider": 7,
            "valkyrie": 8,
            "golem": 8,
            "witch": 9,
            "lava hound": 9,
            "bowler": 10,
            "ice golem": 11,
            "headhunter": 12,
            "apprentice warden": 13,
            "druid": 14,
            # Spells
            "lightning spell": 5,
            "healing spell": 6,
            "rage spell": 7,
            "jump spell": 9,
            "freeze spell": 9,
            "clone spell": 10,
            "invisibility spell": 11,
            "recall spell": 13,
            "revive spell": 17,
            "totem spell": 16,
            "poison spell": 8,
            "earthquake spell": 8,
            "haste spell": 9,
            "skeleton spell": 9,
            "bat spell": 10,
            "overgrowth spell": 12,
            "angry spell": 14,
            "ice block spell": 13,
            # Sieges
            "wall wrecker": 12,
            "battle blimp": 12,
            "stone slammer": 12,
            "siege barracks": 12,
            "log launcher": 12,
            "flame flinger": 12,
            "battle drill": 15,
            "troop launcher": 17,
            "siege trebuchet": 17,
            "sky wagon": 16
        }
        if u_clean in FAST_HALL_REQS:
            return FAST_HALL_REQS[u_clean]

        data_file = "coc_game_data.json"
        if os.path.isfile(data_file):
            try:
                with open(data_file, "r", encoding="utf-8") as f:
                    gdata = json.load(f)
                entry = gdata.get("by_name", {}).get(u_clean)
                if entry:
                    lvl1 = entry.get("levels", {}).get("1", {})
                    req = lvl1.get("hall_req")
                    if req is not None:
                        return int(req)
            except Exception:
                pass
        return None

    def get_next_priority_target(
        self,
        slot: str,
        category: str,
        account_th: Optional[int] = None,
        fallback_to_brain: bool = True,
        raw_data: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Determine the next target upgrade for this account and category:
        1. Checks user priority queue first.
        2. Validates Town Hall level requirements.
        3. Enforces One-Builder-Per-Building & Facility Locking:
           If an item is actively upgrading (e.g. Archer Queen upgrading 65->66 with target 70)
           or its facility is busy (Lab/Pet House busy), skips to next available item.
           NEVER stacks multiple builders on the same building.
           When the active upgrade completes on the Independent OS Clock, the building is
           automatically re-selected for the next level until target_level is reached.
        4. If all copies are maxed or target reached, marks item completed.
        5. If user queue is empty or all items busy/completed, falls back to Brain strategy.
        """
        slot = str(slot)
        queue = self.get_account_queue(slot, category)
        acc_th = account_th if account_th is not None else self.get_account_th(slot)

        # 1. Evaluate User Priority Queue
        for idx, item in enumerate(queue):
            name = item.get("name", "").strip()
            target_lvl = item.get("target_level", 1)

            # Skip completed items (strikethrough --a--)
            if item.get("status") == "completed" or item.get("completed") is True:
                continue

            # Town Hall level constraint gate
            hall_req = self.get_unit_hall_req(name)
            if hall_req is not None and acc_th < hall_req:
                logger.warning(
                    f"⚠️ [PriorityManager] Item '{name}' requires TH{hall_req} > TH{acc_th} for Slot {slot}. Skipping..."
                )
                continue

            if raw_data:
                rd_stat = self.get_item_rd_status(name, category, raw_data)

                # Case A: Already fully maxed for current TH / Lab / Pet House
                if rd_stat.get("is_maxed"):
                    logger.info(f"✅ [PriorityManager] '{name}' is already fully maxed for TH{acc_th}. Marking completed.")
                    item["status"] = "completed"
                    item["completed"] = True
                    continue

                # Case B: Target level reached across ALL copies in live village
                lowest_lvl = rd_stat.get("lowest_lvl")
                if target_lvl is not None and lowest_lvl is not None and lowest_lvl >= target_lvl:
                    logger.info(f"✅ [PriorityManager] '{name}' has reached target Lvl {target_lvl} across all copies. Marking completed.")
                    item["status"] = "completed"
                    item["completed"] = True
                    continue

                # Case C: Active upgrade in progress on this building or facility busy (One-Builder-Per-Building)
                if not rd_stat.get("can_start_upgrade_now"):
                    upg_tgt = rd_stat.get("upgrading_target_lvl")
                    rem_sec = rd_stat.get("remaining_sec", 0)
                    rem_min = int(rem_sec // 60)
                    logger.info(
                        f"⏳ [PriorityManager] '{name}' currently has an active upgrade (to Lvl {upg_tgt}, ~{rem_min}m remaining). "
                        f"1 builder per building rule — skipping for other free builders until finished on OS Clock..."
                    )
                    continue

                current_lvl = rd_stat.get("current_lvl")
            else:
                # Fallback to in-memory check if no raw data available
                if item.get("status") == "in_progress":
                    logger.info(f"⏳ [PriorityManager] '{name}' is marked in_progress. Skipping for current cycle...")
                    continue
                current_lvl = self.get_current_level_from_memory(slot, name)
                if current_lvl is not None and current_lvl >= target_lvl:
                    item["status"] = "completed"
                    item["completed"] = True
                    continue

            # Item is eligible and ready for a builder/lab/pet right now!
            return {
                "name": name,
                "target_level": target_lvl,
                "current_level": current_lvl,
                "source": "user_priority",
                "queue_index": idx,
                "category": category,
                "slot": slot,
                "account_th": acc_th
            }

        # 2. Brain Fallback if user queue has no actionable targets
        if fallback_to_brain:
            brain_target = self._get_brain_fallback_target(slot, category, raw_data=raw_data)
            if brain_target:
                return brain_target

        return None

    def _get_brain_fallback_target(
        self,
        slot: str,
        category: str,
        raw_data: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict[str, Any]]:
        """Retrieve fallback priority from the Brain's Town Hall strategy profile."""
        slot = str(slot)
        th_level = self.get_account_th(slot)

        # Hero pets do NOT exist below TH14
        if category == "pets" and th_level < 14:
            logger.info(f"ℹ️ [PriorityManager] Hero pets unlock at TH14. Slot {slot} is TH{th_level} (No pets available).")
            return None

        def _is_candidate_actionable(cand_name: str, cand_target: Optional[int]) -> Tuple[bool, Optional[int]]:
            h_req = self.get_unit_hall_req(cand_name)
            if h_req is not None and th_level < h_req:
                return False, None
            if raw_data:
                stat = self.get_item_rd_status(cand_name, category, raw_data)
                if stat.get("is_maxed"):
                    return False, None
                lowest_l = stat.get("lowest_lvl")
                if cand_target is not None and lowest_l is not None and lowest_l >= cand_target:
                    return False, None
                if not stat.get("can_start_upgrade_now"):
                    return False, None
                return True, stat.get("current_lvl")
            return True, None

        # 1. First consult November 2026 Default Meta recommendations
        if slot in DEFAULT_META_2026 and DEFAULT_META_2026[slot].get(category):
            meta_items = DEFAULT_META_2026[slot][category]
            for m in meta_items:
                m_name = m["name"]
                m_tgt = m.get("target_level")
                ok, curr_lvl = _is_candidate_actionable(m_name, m_tgt)
                if ok:
                    return {
                        "name": m_name,
                        "target_level": m_tgt,
                        "current_level": curr_lvl,
                        "source": "brain_fallback",
                        "category": category,
                        "slot": slot,
                        "account_th": th_level
                    }

        try:
            from brain.strategies import get_strategy
            strategy = get_strategy(th_level)

            if category == "buildings":
                hierarchy = strategy.get_priority_hierarchy()
                for b_name in (hierarchy or []):
                    ok, curr_lvl = _is_candidate_actionable(b_name, None)
                    if ok:
                        return {
                            "name": b_name,
                            "target_level": None,
                            "current_level": curr_lvl,
                            "source": "brain_fallback",
                            "category": category,
                            "slot": slot,
                            "account_th": th_level
                        }
            elif category == "troops":
                army_comp = strategy.get_army_composition()
                farming_troops = list(army_comp.get("farming", {}).get("troops", {}).keys())
                for t_name in farming_troops:
                    ok, curr_lvl = _is_candidate_actionable(t_name, None)
                    if ok:
                        return {
                            "name": t_name,
                            "target_level": None,
                            "current_level": curr_lvl,
                            "source": "brain_fallback",
                            "category": category,
                            "slot": slot,
                            "account_th": th_level
                        }
            elif category == "pets":
                pet_order = ["Spirit Fox", "Phoenix", "Diggy", "Frosty", "Mighty Yak", "L.A.S.S.I"]
                for p_name in pet_order:
                    ok, curr_lvl = _is_candidate_actionable(p_name, None)
                    if ok:
                        return {
                            "name": p_name,
                            "target_level": None,
                            "current_level": curr_lvl,
                            "source": "brain_fallback",
                            "category": category,
                            "slot": slot,
                            "account_th": th_level
                        }

            # 3. Dynamic Village Inventory Scan: If fixed meta/strategy items are all busy or maxed,
            # fall back to any available unmaxed, non-busy candidate from the village snapshot!
            if raw_data and isinstance(raw_data, dict):
                candidates_to_scan = []
                if category == "buildings":
                    for grp in ("defenses", "heroes", "buildings_other", "traps"):
                        for item in raw_data.get(grp, []):
                            c_name = item.get("name", "").strip()
                            if c_name and c_name not in candidates_to_scan:
                                candidates_to_scan.append(c_name)
                elif category == "troops":
                    for grp in ("troops", "spells", "sieges"):
                        for item in raw_data.get(grp, []):
                            c_name = item.get("name", "").strip()
                            if c_name and c_name not in candidates_to_scan:
                                candidates_to_scan.append(c_name)
                elif category == "pets":
                    for item in raw_data.get("pets", []):
                        c_name = item.get("name", "").strip()
                        if c_name and c_name not in candidates_to_scan:
                            candidates_to_scan.append(c_name)

                for cand in candidates_to_scan:
                    ok, curr_lvl = _is_candidate_actionable(cand, None)
                    if ok:
                        return {
                            "name": cand,
                            "target_level": None,
                            "current_level": curr_lvl,
                            "source": "village_scan_fallback",
                            "category": category,
                            "slot": slot,
                            "account_th": th_level
                        }
        except Exception as e:
            logger.debug(f"Brain fallback evaluation failed: {e}")

        return None
