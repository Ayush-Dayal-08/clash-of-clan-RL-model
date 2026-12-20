"""
Spine Contracts: Definitions of Commands, Events, and Shared Dataclasses.
Serves as the decoupled interface contract between the Cognitive Brain and Motor Hand.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional
import time

class CommandType(Enum):
    SWITCH_ACCOUNT = "switch_account"
    EXECUTE_SEQUENCE = "execute_sequence"
    UPGRADE_TARGET = "upgrade_target"
    DUMP_WALLS = "dump_walls"
    PAUSE_SESSION = "pause_session"
    EXTRACT_VILLAGE_DATA = "extract_village_data"

class EventType(Enum):
    COMMAND_SUCCESS = "command_success"
    COMMAND_FAILED = "command_failed"
    ACCOUNT_SWITCHED = "account_switched"
    VILLAGE_DATA_READY = "village_data_ready"
    UPGRADE_COMPLETED = "upgrade_completed"
    WALLS_DUMPED = "walls_dumped"

@dataclass
class Command:
    cmd_type: CommandType
    payload: Dict[str, Any] = field(default_factory=dict)
    cmd_id: str = field(default_factory=lambda: f"cmd_{int(time.time()*1000)}")
    created_at: float = field(default_factory=time.time)

    @property
    def command_type(self) -> CommandType:
        return self.cmd_type

@dataclass
class Event:
    event_type: EventType
    cmd_id: Optional[str] = None
    success: bool = True
    payload: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    timestamp: float = field(default_factory=time.time)

@dataclass
class AccountSnapshot:
    tag: str
    name: str
    th_level: int
    lab_level: int
    builder_count: int
    free_builders: int
    earliest_free_sec: float
    busy_upgrades: List[Dict[str, Any]] = field(default_factory=list)
    wall_counts: Dict[int, int] = field(default_factory=dict)
    unmaxed_walls_count: int = 0
    wall_absorb_capacity_gold: int = 0
    potion_speed: float = 1.0
    potion_remaining_sec: float = 0.0
    last_updated: float = field(default_factory=time.time)
    priority: int = 1  # 0 = Main VIP (Preemptive), 1 = Standard Feeder
    slot_index: int = 1  # 1 to 5 corresponding to Supercell ID switcher slots
    gold: int = 0
    elixir: int = 0
    dark_elixir: int = 0
