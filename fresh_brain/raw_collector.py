"""
fresh_brain/raw_collector.py — Raw Village Data Collector & Deep Parser
=======================================================================
Executes the 'only reading or copying raw data inside a account.json' ability
from sequences/abilities/, reads the Windows clipboard JSON, and extracts a
complete structured snapshot of:
- Village Tag, Town Hall, Lab, Pet House, Hero Hall, Blacksmith, Builder Hall
- Exact Builder Status (Total Builders from Builder's Huts + B.O.B's Hut, Busy, Free)
- All Upgrading Buildings, Traps, and Heroes (name, lvl -> next_lvl, remaining_sec)
- Laboratory Research status & Full Troop / Spell / Siege Machine levels inventory
- Pet House status & Full Pet levels inventory
- Hero levels inventory
- Walls level breakdown & unmaxed count
"""

import os
import json
import time
import logging
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple

logger = logging.getLogger("FreshBrain.RawCollector")

RAW_DATA_ABILITY = os.path.join("abilities", "only reading or copying raw data inside a account.json")


def _load_game_db(db_path: str = "coc_game_data.json") -> Dict[str, Any]:
    if os.path.isfile(db_path):
        try:
            with open(db_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as ex:
            logger.warning(f"Failed to load {db_path}: {ex}")
    return {"by_id": {}, "by_name": {}}


def _max_lvl_for_hall(ent: Dict[str, Any], hall_level: int) -> int:
    """Computes max unlockable level for an entity at a given TH/Lab/PetHouse level."""
    levels = ent.get("levels", {})
    if not levels:
        return 0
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


def _absolute_max_lvl(ent: Dict[str, Any]) -> int:
    levels = ent.get("levels", {})
    if not levels:
        return 0
    nums = []
    for k in levels.keys():
        try:
            nums.append(int(k))
        except ValueError:
            pass
    return max(nums) if nums else 0


def parse_full_village_raw_data(
    village_json: Dict[str, Any],
    db_path: str = "coc_game_data.json",
    captured_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Parses raw Clash of Clans exported JSON into a comprehensive snapshot for
    Fresh Brain's Independent OS Clock, Flow Map Evaluator, and UI Inspector.
    """
    now_dt = captured_at or datetime.now()
    db = _load_game_db(db_path)
    by_id = db.get("by_id", {})

    tag = village_json.get("tag", "Unknown")
    buildings = village_json.get("buildings", []) or []
    traps = village_json.get("traps", []) or []
    heroes = village_json.get("heroes", []) or []
    units = village_json.get("units", []) or []
    spells = village_json.get("spells", []) or []
    sieges = village_json.get("siege_machines", []) or []
    pets = village_json.get("pets", []) or []
    buildings2 = village_json.get("buildings2", []) or []
    helpers = village_json.get("helpers", []) or []

    # 1. Core Hall & Hub Levels + Total Builder Count
    th_level = 1
    lab_level = 0
    pet_house_level = 0
    hero_hall_level = 0
    blacksmith_level = 0
    bh_level = 0

    builder_huts = 0
    has_bob_hut = False

    for b in buildings:
        did = b.get("data")
        lvl = int(b.get("lvl", 1) or 1)
        cnt = int(b.get("cnt", 1) or 1)
        if did == 1000001:
            th_level = lvl
        elif did == 1000007:
            lab_level = max(lab_level, lvl)
        elif did == 1000068:
            pet_house_level = max(pet_house_level, lvl)
        elif did == 1000070:
            blacksmith_level = max(blacksmith_level, lvl)
        elif did == 1000071:
            hero_hall_level = max(hero_hall_level, lvl)
        elif did == 1000015:
            builder_huts += cnt
        elif did == 1000064:
            has_bob_hut = True

    for b2 in buildings2:
        if b2.get("data") == 1000034:
            bh_level = max(bh_level, int(b2.get("lvl", 1) or 1))

    total_builders = builder_huts + (1 if has_bob_hut else 0)
    if total_builders <= 0:
        # Sensible fallback if Builder's Hut entries weren't in a minimal JSON
        total_builders = 6 if th_level >= 10 else 5

    # 2. Upgrading Buildings, Traps, and Heroes (each occupies 1 Home Builder)
    upgrading_buildings: List[Dict[str, Any]] = []
    for b in buildings:
        timer = int(b.get("timer", 0) or 0)
        if timer > 0:
            did_str = str(b.get("data"))
            lvl = int(b.get("lvl", 1) or 1)
            ent = by_id.get(did_str, {})
            upgrading_buildings.append({
                "dataId": b.get("data"),
                "name": ent.get("name", f"Building #{did_str}"),
                "kind": "building",
                "current_lvl": lvl,
                "target_lvl": lvl + 1,
                "remaining_sec": timer,
                "helper_active": bool(b.get("helper_recurrent", False)),
            })

    for t in traps:
        timer = int(t.get("timer", 0) or 0)
        if timer > 0:
            did_str = str(t.get("data"))
            lvl = int(t.get("lvl", 1) or 1)
            ent = by_id.get(did_str, {})
            upgrading_buildings.append({
                "dataId": t.get("data"),
                "name": ent.get("name", f"Trap #{did_str}"),
                "kind": "trap",
                "current_lvl": lvl,
                "target_lvl": lvl + 1,
                "remaining_sec": timer,
                "helper_active": False,
            })

    upgrading_heroes: List[Dict[str, Any]] = []
    heroes_inventory: List[Dict[str, Any]] = []
    for h in heroes:
        did_str = str(h.get("data"))
        lvl = int(h.get("lvl", 1) or 1)
        timer = int(h.get("timer", 0) or 0)
        ent = by_id.get(did_str, {})
        name = ent.get("name", f"Hero #{did_str}")
        max_th = _max_lvl_for_hall(ent, th_level) or _absolute_max_lvl(ent)
        heroes_inventory.append({
            "dataId": h.get("data"),
            "name": name,
            "lvl": lvl,
            "max_for_th": max_th,
            "upgrading": timer > 0,
            "remaining_sec": timer,
        })
        if timer > 0:
            upgrading_heroes.append({
                "dataId": h.get("data"),
                "name": name,
                "kind": "hero",
                "current_lvl": lvl,
                "target_lvl": lvl + 1,
                "remaining_sec": timer,
            })

    busy_builders = len(upgrading_buildings) + len(upgrading_heroes)
    if busy_builders > total_builders:
        total_builders = busy_builders
    free_builders = max(0, total_builders - busy_builders)

    # 3. Laboratory Research & Complete Troops / Spells / Siege Levels
    lab_research: Optional[Dict[str, Any]] = None
    troops_inventory: List[Dict[str, Any]] = []
    spells_inventory: List[Dict[str, Any]] = []
    sieges_inventory: List[Dict[str, Any]] = []

    def _collect_lab_group(raw_list: List[Dict[str, Any]], target_inv: List[Dict[str, Any]], default_prefix: str):
        nonlocal lab_research
        for item in raw_list:
            did_str = str(item.get("data"))
            lvl = int(item.get("lvl", 1) or 1)
            timer = int(item.get("timer", 0) or 0)
            ent = by_id.get(did_str, {})
            name = ent.get("name", f"{default_prefix} #{did_str}")
            max_lab = _max_lvl_for_hall(ent, lab_level) if lab_level > 0 else _absolute_max_lvl(ent)
            target_inv.append({
                "dataId": item.get("data"),
                "name": name,
                "lvl": lvl,
                "max_for_lab": max_lab,
                "upgrading": timer > 0,
                "remaining_sec": timer,
            })
            if timer > 0 and lab_research is None:
                lab_research = {
                    "dataId": item.get("data"),
                    "name": name,
                    "current_lvl": lvl,
                    "target_lvl": lvl + 1,
                    "remaining_sec": timer,
                }

    _collect_lab_group(units, troops_inventory, "Troop")
    _collect_lab_group(spells, spells_inventory, "Spell")
    _collect_lab_group(sieges, sieges_inventory, "Siege")

    troops_inventory.sort(key=lambda x: x["name"])
    spells_inventory.sort(key=lambda x: x["name"])
    sieges_inventory.sort(key=lambda x: x["name"])

    available_lab_count = sum(
        1 for grp in (troops_inventory, spells_inventory, sieges_inventory)
        for x in grp
        if not x["upgrading"] and x["max_for_lab"] > 0 and x["lvl"] < x["max_for_lab"]
    )

    # 4. Pet House & Complete Pets Inventory
    pet_upgrade: Optional[Dict[str, Any]] = None
    pets_inventory: List[Dict[str, Any]] = []
    for p in pets:
        did_str = str(p.get("data"))
        lvl = int(p.get("lvl", 1) or 1)
        timer = int(p.get("timer", 0) or 0)
        ent = by_id.get(did_str, {})
        name = ent.get("name", f"Pet #{did_str}")
        max_pet = _max_lvl_for_hall(ent, pet_house_level) if pet_house_level > 0 else _absolute_max_lvl(ent)
        pets_inventory.append({
            "dataId": p.get("data"),
            "name": name,
            "lvl": lvl,
            "max_for_pet_house": max_pet,
            "upgrading": timer > 0,
            "remaining_sec": timer,
        })
        if timer > 0 and pet_upgrade is None:
            pet_upgrade = {
                "dataId": p.get("data"),
                "name": name,
                "current_lvl": lvl,
                "target_lvl": lvl + 1,
                "remaining_sec": timer,
            }
    pets_inventory.sort(key=lambda x: x["name"])

    available_pet_count = sum(
        1 for x in pets_inventory
        if not x["upgrading"] and x["max_for_pet_house"] > 0 and x["lvl"] < x["max_for_pet_house"]
    )

    # 5. Walls Breakdown
    wall_ent = by_id.get("1000010", {})
    max_wall_for_th = _max_lvl_for_hall(wall_ent, th_level) or (th_level + 1)
    walls_by_level: Dict[str, int] = {}
    total_walls = 0
    unmaxed_walls = 0
    for b in buildings:
        if b.get("data") == 1000010:
            wlvl = int(b.get("lvl", 1) or 1)
            wcnt = int(b.get("cnt", 1) or 1)
            walls_by_level[str(wlvl)] = walls_by_level.get(str(wlvl), 0) + wcnt
            total_walls += wcnt
            if wlvl < max_wall_for_th:
                unmaxed_walls += wcnt

    # 6. Available Building/Hero/Trap Upgrades Count (excluding walls)
    available_building_upgrades = 0
    for b in buildings:
        if b.get("data") == 1000010 or int(b.get("timer", 0) or 0) > 0:
            continue
        ent = by_id.get(str(b.get("data")), {})
        if not ent:
            continue
        lvl = int(b.get("lvl", 1) or 1)
        max_for_th = _max_lvl_for_hall(ent, th_level)
        if max_for_th > 0 and lvl < max_for_th:
            available_building_upgrades += int(b.get("cnt", 1) or 1)
    for t in traps:
        if int(t.get("timer", 0) or 0) > 0:
            continue
        ent = by_id.get(str(t.get("data")), {})
        if not ent:
            continue
        lvl = int(t.get("lvl", 1) or 1)
        max_for_th = _max_lvl_for_hall(ent, th_level)
        if max_for_th > 0 and lvl < max_for_th:
            available_building_upgrades += int(t.get("cnt", 1) or 1)
    for h in heroes_inventory:
        if not h["upgrading"] and h["max_for_th"] > 0 and h["lvl"] < h["max_for_th"]:
            available_building_upgrades += 1

    # 7. Full Home Village Defenses, Army/Resource Buildings, Traps, Equipment & Miscellaneous Inventories
    defenses_inventory: List[Dict[str, Any]] = []
    buildings_inventory: List[Dict[str, Any]] = []
    for b in buildings:
        did = b.get("data")
        if did == 1000010:  # Walls shown in Walls tab
            continue
        did_str = str(did)
        lvl = int(b.get("lvl", 1) or 1)
        cnt = int(b.get("cnt", 1) or 1)
        timer = int(b.get("timer", 0) or 0)
        ent = by_id.get(did_str, {})
        name = ent.get("name", f"Building #{did_str}")
        cat = str(ent.get("category", "building")).lower()
        max_th = _max_lvl_for_hall(ent, th_level) or _absolute_max_lvl(ent)
        entry = {
            "dataId": did,
            "category": cat.capitalize(),
            "name": name,
            "lvl": lvl,
            "cnt": cnt,
            "max_for_th": max_th,
            "upgrading": timer > 0,
            "remaining_sec": timer,
        }
        if cat == "defense":
            defenses_inventory.append(entry)
        else:
            buildings_inventory.append(entry)

    defenses_inventory.sort(key=lambda x: (x["name"], -x["lvl"]))
    buildings_inventory.sort(key=lambda x: (x["category"], x["name"], -x["lvl"]))

    traps_inventory: List[Dict[str, Any]] = []
    for t in traps:
        did = t.get("data")
        did_str = str(did)
        lvl = int(t.get("lvl", 1) or 1)
        cnt = int(t.get("cnt", 1) or 1)
        timer = int(t.get("timer", 0) or 0)
        ent = by_id.get(did_str, {})
        name = ent.get("name", f"Trap #{did_str}")
        max_th = _max_lvl_for_hall(ent, th_level) or _absolute_max_lvl(ent)
        traps_inventory.append({
            "dataId": did,
            "category": "Trap",
            "name": name,
            "lvl": lvl,
            "cnt": cnt,
            "max_for_th": max_th,
            "upgrading": timer > 0,
            "remaining_sec": timer,
        })
    traps_inventory.sort(key=lambda x: (x["name"], -x["lvl"]))

    equipment_inventory: List[Dict[str, Any]] = []
    for eq in (village_json.get("equipment", []) or []):
        did = eq.get("data")
        did_str = str(did)
        lvl = int(eq.get("lvl", 1) or 1)
        ent = by_id.get(did_str, {})
        name = ent.get("name", f"Equipment #{did_str}")
        max_eq = _max_lvl_for_hall(ent, blacksmith_level) if blacksmith_level > 0 else _absolute_max_lvl(ent)
        if max_eq <= 0:
            max_eq = _absolute_max_lvl(ent)
        equipment_inventory.append({
            "dataId": did,
            "category": "Equipment",
            "name": name,
            "lvl": lvl,
            "cnt": 1,
            "max_lvl": max_eq,
            "upgrading": False,
            "remaining_sec": 0,
        })
    equipment_inventory.sort(key=lambda x: x["name"])

    # 8. Helpers (Apprentice Builder, Lab Assistant, Alchemist) & Builder Base Miscellaneous
    helpers_info: Dict[str, Any] = {}
    misc_inventory: List[Dict[str, Any]] = []
    helper_names = {
        93000000: "Apprentice Builder",
        93000001: "Lab Assistant",
        93000002: "Alchemist",
    }
    for hp in helpers:
        hid = hp.get("data")
        hlvl = int(hp.get("lvl", 1) or 1)
        hcd = int(hp.get("helper_cooldown", 0) or 0)
        hname = helper_names.get(hid, f"Helper #{hid}")
        if hid == 93000000:
            helpers_info["apprentice_builder"] = {
                "level": hlvl,
                "cooldown_sec": hcd,
                "ready": hcd == 0,
            }
        elif hid == 93000001:
            helpers_info["lab_assistant"] = {
                "level": hlvl,
                "cooldown_sec": hcd,
                "ready": hcd == 0,
            }
        misc_inventory.append({
            "dataId": hid,
            "category": "Helper",
            "name": hname,
            "lvl": hlvl,
            "cnt": 1,
            "max_lvl": 8,
            "upgrading": hcd > 0,
            "remaining_sec": hcd,
            "status_override": "✅ Ready" if hcd == 0 else f"⏳ Cooldown ({hcd // 3600}h {(hcd % 3600) // 60}m)",
        })

    # Builder Base buildings, traps, heroes, troops
    for bb_key, bb_cat, bb_prefix in [
        ("buildings2", "BB Building", "BB Bldg"),
        ("traps2", "BB Trap", "BB Trap"),
        ("heroes2", "BB Hero", "BB Hero"),
        ("units2", "BB Troop", "BB Troop"),
    ]:
        for item in (village_json.get(bb_key, []) or []):
            did = item.get("data")
            did_str = str(did)
            lvl = int(item.get("lvl", 1) or 1)
            cnt = int(item.get("cnt", 1) or 1)
            timer = int(item.get("timer", 0) or 0)
            ent = by_id.get(did_str, {})
            name = ent.get("name", f"{bb_prefix} #{did_str}")
            max_bb = _max_lvl_for_hall(ent, bh_level) if bh_level > 0 else _absolute_max_lvl(ent)
            misc_inventory.append({
                "dataId": did,
                "category": bb_cat,
                "name": name,
                "lvl": lvl,
                "cnt": cnt,
                "max_lvl": max_bb,
                "upgrading": timer > 0,
                "remaining_sec": timer,
            })

    return {
        "captured_at_iso": now_dt.isoformat(),
        "captured_at_display": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "tag": tag,
        "th_level": th_level,
        "lab_level": lab_level,
        "pet_house_level": pet_house_level,
        "hero_hall_level": hero_hall_level,
        "blacksmith_level": blacksmith_level,
        "bh_level": bh_level,
        # Builder Status
        "total_builders": total_builders,
        "busy_builders": busy_builders,
        "free_builders": free_builders,
        "upgrading_buildings": upgrading_buildings,
        "upgrading_heroes": upgrading_heroes,
        "available_building_upgrades": available_building_upgrades,
        # Complete Home Village Defenses, Buildings, Traps, Equipment & Misc
        "defenses": defenses_inventory,
        "buildings_other": buildings_inventory,
        "traps": traps_inventory,
        "equipment": equipment_inventory,
        "misc": misc_inventory,
        # Lab & Troops / Spells / Sieges
        "lab_research": lab_research,
        "lab_idle": lab_research is None,
        "available_lab_upgrades": available_lab_count,
        "troops": troops_inventory,
        "spells": spells_inventory,
        "sieges": sieges_inventory,
        # Pets
        "pet_upgrade": pet_upgrade,
        "pet_idle": (pet_house_level > 0) and (pet_upgrade is None),
        "available_pet_upgrades": available_pet_count,
        "pets": pets_inventory,
        # Heroes
        "heroes": heroes_inventory,
        # Walls
        "walls": {
            "total": total_walls,
            "unmaxed": unmaxed_walls,
            "max_for_th": max_wall_for_th,
            "by_level": walls_by_level,
        },
        # Helpers
        "helpers": helpers_info,
    }


class RawVillageCollector:
    """
    Collects live raw Clash of Clans village JSON using the abilities folder
    ('sequences/abilities/only reading or copying raw data inside a account.json')
    and parses it into a full snapshot.
    """

    def __init__(
        self,
        flow_map=None,
        db_path: str = "coc_game_data.json",
        live_mode: bool = False,
        clipboard_reader=None,
    ):
        self.flow_map = flow_map
        self.db_path = db_path
        self.live_mode = live_mode
        self._clipboard_reader = clipboard_reader

    def _read_clipboard(self) -> Optional[str]:
        if self._clipboard_reader is not None:
            return self._clipboard_reader()
        from hand.clipboard import get_windows_clipboard_text
        return get_windows_clipboard_text()

    def collect(self, captured_at: Optional[datetime] = None) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        """
        Runs the raw data extraction ability and returns:
        (success, parsed_snapshot, message)
        """
        if self.flow_map is not None:
            ok, msg = self.flow_map.run_ability("collect_raw_data")
            if not ok:
                return False, None, f"Raw data ability failed: {msg}"

        if not self.live_mode and self._clipboard_reader is None:
            # Dry-run: check if a cached village raw data file exists, else return clean dry-run snapshot
            raw_file = os.path.join("config", "village_raw_data.json")
            if os.path.isfile(raw_file):
                try:
                    with open(raw_file, "r", encoding="utf-8") as rf:
                        vdata = json.load(rf)
                    snap = parse_full_village_raw_data(vdata, db_path=self.db_path, captured_at=captured_at)
                    snap["simulated"] = True
                    return True, snap, f"Loaded dry-run village snapshot from {raw_file} (tag={snap.get('tag')})"
                except Exception as ex:
                    logger.debug(f"Could not load {raw_file}: {ex}")

            sample_snapshot = parse_full_village_raw_data(
                {
                    "tag": "#DRYRUN",
                    "buildings": [
                        {"data": 1000001, "lvl": 16},
                        {"data": 1000007, "lvl": 14},
                        {"data": 1000068, "lvl": 10},
                        {"data": 1000015, "lvl": 6, "cnt": 5},
                        {"data": 1000064, "lvl": 1, "cnt": 1},
                    ],
                    "heroes": [],
                    "units": [],
                    "pets": [],
                },
                db_path=self.db_path,
                captured_at=captured_at,
            )
            sample_snapshot["simulated"] = True
            return True, sample_snapshot, "Dry-run village snapshot generated."

        # Live mode (or custom clipboard reader in tests)
        if self.live_mode:
            time.sleep(0.8)  # Allow clipboard propagation after Export Data click

        raw_text = self._read_clipboard()
        if not raw_text or not raw_text.strip():
            return False, None, "Clipboard was empty after running raw data extraction ability."

        try:
            raw_json = json.loads(raw_text.strip())
            if not isinstance(raw_json, dict) or "buildings" not in raw_json:
                return False, None, "Clipboard JSON does not look like a Clash of Clans village export."
        except Exception as ex:
            return False, None, f"Failed to parse clipboard JSON: {ex}"

        snapshot = parse_full_village_raw_data(raw_json, db_path=self.db_path, captured_at=captured_at)
        snapshot["simulated"] = False
        return True, snapshot, (
            f"Collected TH{snapshot['th_level']} ({snapshot['tag']}) | "
            f"Builders: {snapshot['busy_builders']}/{snapshot['total_builders']} busy "
            f"({snapshot['free_builders']} free) | "
            f"Lab: {'Busy' if not snapshot['lab_idle'] else 'Idle'} | "
            f"Troops: {len(snapshot['troops'])} | Pets: {len(snapshot['pets'])}"
        )
