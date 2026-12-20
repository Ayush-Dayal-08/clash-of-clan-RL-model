"""
fresh_brain/config.py — Persistent Configuration & State Storage for Fresh Brain
================================================================================
Stores user toggles, independent OS clock schedules, and latest village snapshots
cleanly in config/fresh_brain_config.json and config/fresh_brain_state.json.
"""

import os
import json
import uuid
import logging
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Any, Optional

logger = logging.getLogger("FreshBrain.Config")

ALL_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _valid_hhmm(value: str) -> str:
    """Validates and normalizes a 24-hour 'HH:MM' wall-clock string."""
    raw = str(value or "").strip()
    parts = raw.split(":")
    if len(parts) != 2:
        raise ValueError(f"Time must be in HH:MM (24-hour) format, got: '{raw}'")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"Hour must be 00-23 and minute 00-59, got: '{raw}'")
    return f"{h:02d}:{m:02d}"


@dataclass
class DumpingScheduleItem:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    label: str = "Scheduled Dumping Farming"
    start: str = "22:00"
    end: str = "23:30"
    days: List[str] = field(default_factory=lambda: list(ALL_WEEKDAYS))
    enabled: bool = True

    def __post_init__(self):
        self.start = _valid_hhmm(self.start)
        self.end = _valid_hhmm(self.end)
        if not self.days:
            self.days = list(ALL_WEEKDAYS)
        else:
            valid = [d for d in self.days if d in ALL_WEEKDAYS]
            self.days = valid or list(ALL_WEEKDAYS)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DumpingScheduleItem":
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:8]),
            label=str(data.get("label") or "Scheduled Dumping Farming"),
            start=str(data.get("start") or "22:00"),
            end=str(data.get("end") or "23:30"),
            days=list(data.get("days") or ALL_WEEKDAYS),
            enabled=bool(data.get("enabled", True)),
        )


@dataclass
class FreshBrainConfig:
    # Active Account Slot (1-5)
    active_account_slot: int = 1

    # Core Single-Account Builder Management
    keep_free_builder: bool = False  # OFF = all builders work 24/7; ON = keep 1 builder idle/not working
    enable_building_upgrades: bool = True
    enable_troop_upgrades: bool = True
    enable_pet_upgrades: bool = True

    # Always-Full-Resources Policy (no dumping)
    always_refill_after_upgrade: bool = True
    always_refill_before_idle: bool = True

    # Dumping Farming Controls (On-Demand + Toggle + OS Clock Schedule)
    dumping_farming_toggle: bool = False  # Continuous dumping farming toggle
    dumping_schedules: List[Dict[str, Any]] = field(default_factory=list)

    # Independent Computer OS Clock Settings
    ping_interval_minutes: int = 30       # Periodic safety OS clock ping if no builder finishes sooner
    completion_buffer_sec: int = 15       # Buffer past exact OS completion time before pinging game
    upgrade_retry_cooldown_min: int = 15  # Cooldown if an upgrade ability runs without starting an upgrade

    # Execution Mode
    live_mode: bool = False               # False = Dry-Run simulation, True = Live BlueStacks execution

    # Master Brain Autonomous Sequence Path
    master_sequence_path: str = os.path.join("config", "master_brain_sequence.json")

    # Custom Ability Sequence Mappings {ability_id: sequence_path}
    # When empty or omitted, falls back to the default file in sequences/abilities/
    ability_sequences: Dict[str, str] = field(default_factory=dict)

    def get_ability_sequence(self, ability_id: str) -> Optional[str]:
        return self.ability_sequences.get(ability_id)

    def set_ability_sequence(self, ability_id: str, seq_path: Optional[str]):
        if seq_path and seq_path.strip():
            self.ability_sequences[ability_id] = seq_path.strip()
        else:
            self.ability_sequences.pop(ability_id, None)

    def reset_ability_sequences(self):
        self.ability_sequences.clear()

    def get_schedule_items(self) -> List[DumpingScheduleItem]:
        items = []
        for raw in self.dumping_schedules:
            try:
                items.append(DumpingScheduleItem.from_dict(raw))
            except Exception as ex:
                logger.warning(f"Skipping invalid schedule entry {raw}: {ex}")
        return items

    def add_schedule(
        self,
        start: str,
        end: str,
        label: str = "Scheduled Dump",
        days: Optional[List[str]] = None,
        enabled: bool = True
    ) -> DumpingScheduleItem:
        item = DumpingScheduleItem(
            label=label,
            start=start,
            end=end,
            days=days if days else list(ALL_WEEKDAYS),
            enabled=enabled,
        )
        self.dumping_schedules.append(item.to_dict())
        return item

    def remove_schedule(self, schedule_id: str) -> bool:
        before = len(self.dumping_schedules)
        self.dumping_schedules = [s for s in self.dumping_schedules if s.get("id") != schedule_id]
        return len(self.dumping_schedules) < before

    def set_schedule_enabled(self, schedule_id: str, enabled: bool) -> bool:
        for s in self.dumping_schedules:
            if s.get("id") == schedule_id:
                s["enabled"] = bool(enabled)
                return True
        return False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FreshBrainConfig":
        valid_fields = cls.__dataclass_fields__.keys()
        filtered = {k: v for k, v in (d or {}).items() if k in valid_fields}
        return cls(**filtered)


class ConfigStore:
    """Handles atomic JSON persistence for FreshBrainConfig and live village/clock state."""

    def __init__(
        self,
        config_path: str = os.path.join("config", "fresh_brain_config.json"),
        state_path: str = os.path.join("config", "fresh_brain_state.json"),
    ):
        self.config_path = config_path
        self.state_path = state_path

    def _atomic_write(self, path: str, payload: Dict[str, Any]):
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp_path = path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, path)

    def load_config(self) -> FreshBrainConfig:
        if os.path.isfile(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    return FreshBrainConfig.from_dict(json.load(f))
            except Exception as ex:
                logger.warning(f"Could not read {self.config_path}, using defaults: {ex}")
        return FreshBrainConfig()

    def save_config(self, cfg: FreshBrainConfig):
        self._atomic_write(self.config_path, cfg.to_dict())

    def load_state(self) -> Dict[str, Any]:
        if os.path.isfile(self.state_path):
            try:
                with open(self.state_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as ex:
                logger.warning(f"Could not read {self.state_path}: {ex}")
        return {}

    def save_state(self, state: Dict[str, Any]):
        self._atomic_write(self.state_path, state)
