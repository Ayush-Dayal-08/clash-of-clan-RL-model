"""
fresh_brain/flow_map.py — Abilities Registry & Deterministic Flow Map Engine
============================================================================
Maps every calibrated sequence in `sequences/abilities/` to its exact Flow Map
state and executes it cleanly via AutoClicker's SequenceRunner engine.

Single-Account 24/7 Flow Map:
  COLLECT_RAW_DATA ──► EVALUATE_STATE
    ├── (Workable Free Builder > 0) ──► UPGRADE_BUILDING ──► REFILL_RESOURCES ──► COLLECT_RAW_DATA
    ├── (Lab Idle & Troop Avail)    ──► UPGRADE_TROOP    ──► REFILL_RESOURCES ──► COLLECT_RAW_DATA
    ├── (Pet Idle & Pet Avail)      ──► UPGRADE_PET      ──► REFILL_RESOURCES ──► COLLECT_RAW_DATA
    ├── (Dumping Demand/Toggle/Sch) ──► DUMPING_FARMING  ──► REFILL_RESOURCES ──► COLLECT_RAW_DATA
    ├── (On-Demand Wall Dump Only)  ──► WALL_DUMP_ONLY   ──► REFILL_RESOURCES ──► COLLECT_RAW_DATA
    ├── (On-Demand BB Farm)         ──► BB_FARM_*        ──► COLLECT_RAW_DATA
    ├── (Resources Not Confirmed)   ──► REFILL_RESOURCES ──► IDLE_OS_CLOCK_WAIT
    └── (All Busy & Full)           ──► IDLE_OS_CLOCK_WAIT
  Any Failure ──► RECOVERY (error game exite and reload) ──► COLLECT_RAW_DATA
"""

import os
import logging
from enum import Enum
from typing import Dict, Any, List, Optional, Tuple

from spine.contracts import Command, CommandType
from hand.sequence_runner import SequenceRunner

logger = logging.getLogger("FreshBrain.FlowMap")


class FlowState(str, Enum):
    BOOT = "BOOT"
    COLLECT_RAW_DATA = "COLLECT_RAW_DATA"
    EVALUATE_STATE = "EVALUATE_STATE"
    UPGRADE_BUILDING = "UPGRADE_BUILDING"
    UPGRADE_TROOP = "UPGRADE_TROOP"
    UPGRADE_PET = "UPGRADE_PET"
    REFILL_RESOURCES = "REFILL_RESOURCES"
    DUMPING_FARMING = "DUMPING_FARMING"
    WALL_DUMP_ONLY = "WALL_DUMP_ONLY"
    BB_FARM_FILL = "BB_FARM_FILL"
    BB_FARM_FULL = "BB_FARM_FULL"
    RECOVERY = "RECOVERY"
    IDLE_OS_CLOCK_WAIT = "IDLE_OS_CLOCK_WAIT"
    PAUSED = "PAUSED"
    STOPPED = "STOPPED"


# Authoritative mapping of every ability inside sequences/abilities/
ABILITY_FILES: Dict[str, Dict[str, Any]] = {
    "collect_raw_data": {
        "filename": "only reading or copying raw data inside a account.json",
        "state": FlowState.COLLECT_RAW_DATA,
        "role": "The Eyes — Collects live raw village JSON (buildings, timers, builders, troops, pets, walls)",
        "category": "sensor",
        "single_account_active": True,
    },
    "recovery_reload": {
        "filename": "error game exite and reload.json",
        "state": FlowState.RECOVERY,
        "role": "Self-Healer — Cleanly exits and reloads Clash of Clans on error/freeze/disconnect",
        "category": "recovery",
        "single_account_active": True,
    },
    "upgrade_building": {
        "filename": "priority building upgrades home village.json",
        "state": FlowState.UPGRADE_BUILDING,
        "role": "Builder Upgrade — Starts an available Home Village building/hero upgrade",
        "category": "upgrade",
        "single_account_active": True,
    },
    "upgrade_troop": {
        "filename": "priority troops upgrades home village.json",
        "state": FlowState.UPGRADE_TROOP,
        "role": "Laboratory Upgrade — Starts an available troop/spell research upgrade",
        "category": "upgrade",
        "single_account_active": True,
    },
    "upgrade_pet": {
        "filename": "priority pets upgrades home village.json",
        "state": FlowState.UPGRADE_PET,
        "role": "Pet House Upgrade — Starts an available Hero Pet upgrade",
        "category": "upgrade",
        "single_account_active": True,
    },
    "refill_resources": {
        "filename": "home village farming without dumping fix full capacity resources.json",
        "state": FlowState.REFILL_RESOURCES,
        "role": "Always-Full-Storage Refill — Farms Home Village to 100% full capacity WITHOUT dumping walls",
        "category": "farming",
        "single_account_active": True,
    },
    "dumping_farming": {
        "filename": "home village farming with dumping.json",
        "state": FlowState.DUMPING_FARMING,
        "role": "Dumping Farming — Farms loot and dumps excess into walls (On-Demand / Toggle / OS Schedule)",
        "category": "dumping",
        "single_account_active": True,
    },
    "wall_dump_only": {
        "filename": "only wall dumping (i.e no farming).json",
        "state": FlowState.WALL_DUMP_ONLY,
        "role": "Wall Dump Only — Dumps existing resources into walls without raiding (On-Demand)",
        "category": "dumping",
        "single_account_active": True,
    },
    "bb_farm_fill": {
        "filename": "builder base 2 star farming until reasoruces fill up.json",
        "state": FlowState.BB_FARM_FILL,
        "role": "Builder Base Fill — 2-star Builder Base farming until BB storages fill up (On-Demand)",
        "category": "builder_base",
        "single_account_active": True,
    },
    "bb_farm_full": {
        "filename": "builder base full match farming.json",
        "state": FlowState.BB_FARM_FULL,
        "role": "Builder Base Full Match — Full Builder Base match farming (On-Demand)",
        "category": "builder_base",
        "single_account_active": True,
    },
}

# Explicit Flow Map Edges (used both for validation and UI Flow Map visualization)
FLOW_EDGES: List[Tuple[FlowState, FlowState, str]] = [
    (FlowState.IDLE_OS_CLOCK_WAIT, FlowState.COLLECT_RAW_DATA, "OS Clock Ping / Wake"),
    (FlowState.COLLECT_RAW_DATA, FlowState.EVALUATE_STATE, "JSON Parsed"),
    (FlowState.COLLECT_RAW_DATA, FlowState.RECOVERY, "Read Fail x2"),
    (FlowState.RECOVERY, FlowState.COLLECT_RAW_DATA, "Reloaded"),
    (FlowState.EVALUATE_STATE, FlowState.UPGRADE_BUILDING, "Free Builder"),
    (FlowState.EVALUATE_STATE, FlowState.UPGRADE_TROOP, "Lab Idle"),
    (FlowState.EVALUATE_STATE, FlowState.UPGRADE_PET, "Pet Idle"),
    (FlowState.EVALUATE_STATE, FlowState.DUMPING_FARMING, "Demand / Toggle / Sched"),
    (FlowState.EVALUATE_STATE, FlowState.WALL_DUMP_ONLY, "Demand Wall Dump"),
    (FlowState.EVALUATE_STATE, FlowState.BB_FARM_FILL, "Demand BB Fill"),
    (FlowState.EVALUATE_STATE, FlowState.REFILL_RESOURCES, "Ensure Full Loot"),
    (FlowState.UPGRADE_BUILDING, FlowState.REFILL_RESOURCES, "After Upgrade"),
    (FlowState.UPGRADE_TROOP, FlowState.REFILL_RESOURCES, "After Upgrade"),
    (FlowState.UPGRADE_PET, FlowState.REFILL_RESOURCES, "After Upgrade"),
    (FlowState.DUMPING_FARMING, FlowState.REFILL_RESOURCES, "Top Off After Dump"),
    (FlowState.WALL_DUMP_ONLY, FlowState.REFILL_RESOURCES, "Refill After Dump"),
    (FlowState.REFILL_RESOURCES, FlowState.COLLECT_RAW_DATA, "Verify & Sync"),
    (FlowState.REFILL_RESOURCES, FlowState.IDLE_OS_CLOCK_WAIT, "Storages Full ➔ Sleep"),
]


class AbilitiesFlowMap:
    """
    Validates, tracks, and executes abilities inside `sequences/abilities/`
    through the SequenceRunner / AutoClicker engine.
    """

    def __init__(
        self,
        sequences_dir: str = "sequences",
        live_mode: bool = False,
        seq_runner: Optional[SequenceRunner] = None,
        custom_mappings: Optional[Dict[str, str]] = None,
    ):
        self.sequences_dir = sequences_dir
        self.live_mode = live_mode
        self.seq_runner = seq_runner or SequenceRunner(sequences_dir=sequences_dir, live_mode=live_mode)
        self.current_state: FlowState = FlowState.BOOT
        self.last_ability_id: Optional[str] = None
        self.custom_mappings: Dict[str, str] = dict(custom_mappings or {})
        self.execution_counts: Dict[str, int] = {k: 0 for k in ABILITY_FILES}

    def set_live_mode(self, live: bool):
        self.live_mode = bool(live)
        self.seq_runner.live_mode = self.live_mode

    def set_custom_mapping(self, ability_id: str, sequence_path: Optional[str]):
        """Sets or resets custom sequence file for a specific ability."""
        if sequence_path and sequence_path.strip():
            self.custom_mappings[ability_id] = sequence_path.strip()
        else:
            self.custom_mappings.pop(ability_id, None)

    def set_all_custom_mappings(self, mappings: Dict[str, str]):
        """Bulk updates all custom ability sequence mappings from configuration."""
        self.custom_mappings = {k: str(v).strip() for k, v in (mappings or {}).items() if v and str(v).strip()}

    def get_ability_relpath(self, ability_id: str) -> str:
        if ability_id in self.custom_mappings and self.custom_mappings[ability_id]:
            custom = self.custom_mappings[ability_id]
            clean = custom.replace("\\", "/")
            if clean.startswith("sequences/"):
                clean = clean[len("sequences/"):]
            return clean

        meta = ABILITY_FILES[ability_id]
        return os.path.join("abilities", meta["filename"]).replace("\\", "/")

    def get_ability_fullpath(self, ability_id: str) -> str:
        rel = self.get_ability_relpath(ability_id)
        if os.path.isabs(rel) and os.path.isfile(rel):
            return rel
        p1 = os.path.join(self.sequences_dir, rel)
        if os.path.isfile(p1):
            return p1
        p2 = os.path.join(self.sequences_dir, "abilities", rel)
        if os.path.isfile(p2):
            return p2
        return p1

    def audit_abilities(self) -> List[Dict[str, Any]]:
        """Returns health/availability report of every ability file on disk."""
        report = []
        for aid, meta in ABILITY_FILES.items():
            full = self.get_ability_fullpath(aid)
            rel = self.get_ability_relpath(aid)
            is_custom = aid in self.custom_mappings and bool(self.custom_mappings[aid])
            exists = os.path.isfile(full)
            report.append({
                "id": aid,
                "state": meta["state"].value,
                "filename": os.path.basename(rel),
                "relpath": rel,
                "fullpath": full,
                "default_filename": meta["filename"],
                "is_custom": is_custom,
                "role": meta["role"],
                "category": meta["category"],
                "exists": exists,
                "runs": self.execution_counts.get(aid, 0),
            })
        return report

    def run_ability(self, ability_id: str) -> Tuple[bool, str]:
        """Executes a registered ability cleanly and updates Flow Map state."""
        if ability_id not in ABILITY_FILES:
            return False, f"Unknown ability_id: '{ability_id}'"

        meta = ABILITY_FILES[ability_id]
        relpath = self.get_ability_relpath(ability_id)
        fullpath = self.get_ability_fullpath(ability_id)

        if not os.path.isfile(fullpath):
            return False, f"Ability file missing on disk: {fullpath} (configured for '{ability_id}')"

        self.current_state = meta["state"]
        self.last_ability_id = ability_id

        if self.live_mode:
            try:
                from anomaly_detector import focus_bluestacks_window
                focus_bluestacks_window()
                time.sleep(0.15)
            except Exception:
                pass

        cmd = Command(
            CommandType.EXECUTE_SEQUENCE,
            payload={"sequence_name": relpath}
        )
        evt = self.seq_runner.execute_sequence(cmd)

        display_name = os.path.basename(relpath)
        if evt.success:
            self.execution_counts[ability_id] = self.execution_counts.get(ability_id, 0) + 1
            return True, f"Ability '{display_name}' completed successfully."
        else:
            return False, evt.error or f"Ability '{display_name}' failed."
