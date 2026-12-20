"""
dual_brain.py — Coordinated Dual-Brain Precision Architecture
=============================================================
Deconstructs the Autonomous Village Brain into two cooperating brains:
  - Brain A (Frontier VIP Main - Slot 1): Highest priority right-of-way.
    Controls active sessions (5-6 hours with small breaks), builder preservation
    for wall dumping, resource top-off before long breaks (3-6 hours), and
    mid-break wake alarms.
  - Brain B (Feeder Fleet - Slots 2, 3, 4, 5): Subordinate controller.
    Runs strictly during Brain A's break windows or when Main is 100% full & busy.
    Follows November 2026 Feeder meta: Offenses first (Army Camps, Barracks, Lab, CC)
    ➔ Key Defenses. Gracefully yields to Brain A when preemption timers trigger.
"""

import time
import logging
from typing import Dict, Any, Optional, List, Tuple

from spine.contracts import AccountSnapshot, Command, CommandType
from brain.priority_manager import PriorityManager, DEFAULT_META_2026
from brain.clock import UniversalClock
from brain.memory import GlobalMemoryGraph

logger = logging.getLogger("Brain.DualBrain")

# ═══════════════════════════════════════════════════════════════════
#  BUILDER PRESERVATION STRATEGY & MATH
# ═══════════════════════════════════════════════════════════════════

class BuilderPreservationStrategy:
    """
    Precision builder preservation math for wall dumping vs long upgrades:
    - Active Phase (5-6 hours): Preserves 1 builder for wall dumping if walls unmaxed.
    - Approaching Long Break (3-6 hours):
      - If another builder unlocks during break (T_unlock <= T_break): busy current wall
        builder with a long upgrade now & top off storages. The earlier builder becomes
        the free wall builder upon wake-up.
      - If multiple builders unlock during break: busy wall builder, set mid-break wake
        alarm at closest unlock time to assign next long upgrade.
      - If NO builders unlock during break (T_unlock > T_break) and walls unmaxed: preserve
        the wall builder (keep free) through break so post-break farming has a wall sink.
      - If walls 100% maxed: keep all builders busy 100% of the time.
    """

    @staticmethod
    def evaluate(
        account: AccountSnapshot,
        break_duration_sec: float = 21600.0,  # Default 6h break
        active_elapsed_sec: float = 0.0,
        active_target_sec: float = 19800.0   # Default 5.5h active session
    ) -> Dict[str, Any]:
        free_builders = account.free_builders
        unmaxed_walls = account.unmaxed_walls_count
        busy_upgrades = getattr(account, "busy_upgrades", []) or []

        # Sort busy upgrades by remaining duration
        sorted_upgrades = sorted(
            busy_upgrades,
            key=lambda u: float(u.get("remaining_sec", 0.0) or 0.0)
        )
        earliest_unlock_sec = float(sorted_upgrades[0].get("remaining_sec", 0.0)) if sorted_upgrades else 0.0

        # Find all upgrades unlocking within the planned break window
        unlocking_in_break = [
            u for u in sorted_upgrades
            if 0 < float(u.get("remaining_sec", 0.0)) <= break_duration_sec
        ]

        # ── CASE 0: Walls 100% Maxed ─────────────────────────────────
        if unmaxed_walls <= 0:
            return {
                "case": "WALLS_MAXED",
                "preserve_wall_builder": False,
                "assign_long_upgrade": free_builders > 0,
                "should_enter_break": active_elapsed_sec >= active_target_sec and free_builders == 0,
                "mid_break_wake_sec": None,
                "top_off_resources": False,
                "action": "ALL_BUILDERS_WORK",
                "reason": "All walls are 100% maxed. Keep all builders busy at all times."
            }

        # ── CASE 1: Immediate Unlock (< 30 minutes) ──────────────────
        if 0 < earliest_unlock_sec <= 1800.0 and active_elapsed_sec >= active_target_sec:
            return {
                "case": "IMMEDIATE_UNLOCK_PENDING",
                "preserve_wall_builder": False,
                "assign_long_upgrade": False,
                "should_enter_break": False,
                "mid_break_wake_sec": None,
                "top_off_resources": True,
                "action": "WAIT_FOR_IMMEDIATE_UNLOCK",
                "reason": f"Builder finishes in {earliest_unlock_sec/60:.1f}m. Wait for completion, assign, then begin break."
            }

        # ── CASE 2: Active Phase (5-6 hours ongoing) ─────────────────
        if active_elapsed_sec < active_target_sec:
            if free_builders > 1:
                # Extra free builders can take long upgrades
                return {
                    "case": "ACTIVE_EXTRA_BUILDERS",
                    "preserve_wall_builder": True,
                    "assign_long_upgrade": True,
                    "should_enter_break": False,
                    "mid_break_wake_sec": None,
                    "top_off_resources": False,
                    "action": "ASSIGN_EXTRA_BUILDER",
                    "reason": f"Active phase: {free_builders} free builders. Preserving 1 for walls, assigning remaining to upgrade."
                }
            elif free_builders == 1:
                # Exactly 1 builder preserved for wall dumping
                return {
                    "case": "ACTIVE_WALL_PRESERVED",
                    "preserve_wall_builder": True,
                    "assign_long_upgrade": False,
                    "should_enter_break": False,
                    "mid_break_wake_sec": None,
                    "top_off_resources": False,
                    "action": "WALL_DUMP_OR_FARM",
                    "reason": "Active phase: 1 builder preserved exclusively for wall dumping."
                }
            else:
                # 0 builders free
                return {
                    "case": "ACTIVE_ALL_BUSY",
                    "preserve_wall_builder": False,
                    "assign_long_upgrade": False,
                    "should_enter_break": False,
                    "mid_break_wake_sec": None,
                    "top_off_resources": True,
                    "action": "FARM_FILL_STORAGES",
                    "reason": "All builders busy during active phase. Farm until storages are full."
                }

        # ── CASE 3: Approaching Long Break (Break Window Active) ─────
        # Subcase 3A: Multiple builders unlock during break
        if len(unlocking_in_break) >= 2:
            return {
                "case": "BREAK_MULTIPLE_UNLOCKS",
                "preserve_wall_builder": False,
                "assign_long_upgrade": free_builders > 0,
                "should_enter_break": True,
                "mid_break_wake_sec": earliest_unlock_sec,
                "top_off_resources": True,
                "action": "SCHEDULE_MID_BREAK_WAKE",
                "reason": (
                    f"{len(unlocking_in_break)} builders unlock during {break_duration_sec/3600:.1f}h break. "
                    f"Busy current wall builder, top off storages, and set mid-break wake alarm at {earliest_unlock_sec/3600:.1f}h."
                )
            }

        # Subcase 3B: Exactly one builder unlocks during break
        elif len(unlocking_in_break) == 1:
            return {
                "case": "BREAK_SINGLE_UNLOCK",
                "preserve_wall_builder": False,
                "assign_long_upgrade": free_builders > 0,
                "should_enter_break": True,
                "mid_break_wake_sec": None,
                "top_off_resources": True,
                "action": "BUSY_WALL_BUILDER_AND_ENTER_BREAK",
                "reason": (
                    f"An ongoing upgrade unlocks in {earliest_unlock_sec/3600:.1f}h (< break {break_duration_sec/3600:.1f}h). "
                    f"Busy current wall builder with long upgrade now; unlocked builder becomes the wall builder post-break."
                )
            }

        # Subcase 3C: NO builders unlock during break (T_unlock > T_break) and walls unmaxed
        else:
            return {
                "case": "BREAK_PRESERVE_WALL_BUILDER",
                "preserve_wall_builder": True,
                "assign_long_upgrade": False,
                "should_enter_break": True,
                "mid_break_wake_sec": None,
                "top_off_resources": True,
                "action": "PRESERVE_WALL_BUILDER_THROUGH_BREAK",
                "reason": (
                    f"No builders unlock during {break_duration_sec/3600:.1f}h break (earliest: {earliest_unlock_sec/3600:.1f}h). "
                    f"Preserving 1 builder free through break so wall dumping is ready upon return."
                )
            }


# ═══════════════════════════════════════════════════════════════════
#  BRAIN A: FRONTIER VIP MAIN CONTROLLER (SLOT 1 / TH17)
# ═══════════════════════════════════════════════════════════════════

class BrainAController:
    """
    VIP Frontier Brain for Slot 1 (Main TH17):
    - Controls active farming, wall dumping, and builder preservation.
    - Evaluates pre-break builder preservation math.
    - Manages top-off resource farming before breaks.
    """

    def __init__(self, priority_mgr: PriorityManager, clock: UniversalClock):
        self.priority_mgr = priority_mgr
        self.clock = clock
        self.session_start_epoch: float = time.time()
        self.break_start_epoch: Optional[float] = None
        self.break_duration_sec: float = 21600.0  # 6.0 hours default break
        self.active_session_target_sec: float = 19800.0  # 5.5 hours active session
        self.is_on_break: bool = False

    def get_active_elapsed_sec(self) -> float:
        if self.is_on_break:
            return 0.0
        return max(0.0, time.time() - self.session_start_epoch)

    def is_break_active(self) -> bool:
        if not self.is_on_break or self.break_start_epoch is None:
            return False
        elapsed = time.time() - self.break_start_epoch
        if elapsed >= self.break_duration_sec:
            # Break has completed!
            self.end_break()
            return False
        return True

    def start_break(self, duration_hours: float = 6.0, reason: str = "Player sleep window") -> Dict[str, Any]:
        self.is_on_break = True
        self.break_start_epoch = time.time()
        self.break_duration_sec = duration_hours * 3600.0
        timer = self.clock.schedule_break(hours=duration_hours, reason=reason)
        logger.info(f"😴 [Brain A] Entered Break for {duration_hours:.1f}h. Wakeup at {timer.get('target_iso')}")
        return timer

    def end_break(self) -> None:
        self.is_on_break = False
        self.break_start_epoch = None
        self.session_start_epoch = time.time()
        logger.info("⚡ [Brain A] Break ended! Starting fresh active farming session (5-6h).")

    def evaluate_cycle(
        self,
        account: AccountSnapshot,
        live_rd: Dict[str, Any],
        has_feeder_work: bool = False
    ) -> Dict[str, Any]:
        """
        Evaluates one decision step for Slot 1 (Main TH17).
        """
        # 1. Check if on break
        if self.is_break_active():
            return {
                "brain": "A",
                "slot": 1,
                "action": "ON_BREAK",
                "reason": f"Main TH17 is currently in scheduled break ({self.break_duration_sec/3600:.1f}h).",
                "yield_to_brain_b": True
            }

        # 2. Check Builder Preservation Strategy
        active_elapsed = self.get_active_elapsed_sec()
        strategy_res = BuilderPreservationStrategy.evaluate(
            account=account,
            break_duration_sec=self.break_duration_sec,
            active_elapsed_sec=active_elapsed,
            active_target_sec=self.active_session_target_sec
        )

        cur_gold = getattr(account, "gold", 0) or 0
        cur_elixir = getattr(account, "elixir", 0) or 0
        max_storage = 22000000  # TH17 storage capacity approx

        # Check if approaching break and ready to enter
        if strategy_res.get("should_enter_break"):
            # If wall builder needs to be assigned before break and free builder exists
            if strategy_res.get("assign_long_upgrade") and account.free_builders > 0:
                next_bld = self.priority_mgr.get_next_priority_target("1", "buildings", 17, raw_data=live_rd)
                if next_bld:
                    return {
                        "brain": "A",
                        "slot": 1,
                        "action": "PRIORITY_BUILDING_UPGRADE",
                        "target": next_bld,
                        "reason": f"Pre-break builder assignment: {strategy_res['reason']}",
                        "strategy_result": strategy_res
                    }

            # Top off storages before sleeping if resources < 95% full
            if cur_gold < max_storage * 0.95 or cur_elixir < max_storage * 0.95:
                return {
                    "brain": "A",
                    "slot": 1,
                    "action": "FARM_TOP_OFF_RESOURCES",
                    "reason": f"Topping off storages before beginning scheduled long break ({cur_gold:,}/{max_storage:,} Gold, {cur_elixir:,}/{max_storage:,} Elixir).",
                    "strategy_result": strategy_res
                }

            # Register mid-break wake alarm if needed
            mid_wake = strategy_res.get("mid_break_wake_sec")
            if mid_wake and mid_wake > 0:
                self.clock.register_reminder(
                    label="Brain A Mid-Break Builder Unlock",
                    duration_sec=mid_wake,
                    data={"type": "mid_break_wake", "slot": 1}
                )

            # Start break!
            self.start_break(duration_hours=self.break_duration_sec / 3600.0)
            return {
                "brain": "A",
                "slot": 1,
                "action": "ENTER_BREAK",
                "reason": strategy_res["reason"],
                "yield_to_brain_b": True
            }

        # 3. Active Farming Phase Decision
        # Priority building upgrade if extra builders free (> 1) or no wall preservation needed
        if strategy_res.get("assign_long_upgrade") and account.free_builders > 0:
            next_bld = self.priority_mgr.get_next_priority_target("1", "buildings", 17, raw_data=live_rd)
            if next_bld:
                return {
                    "brain": "A",
                    "slot": 1,
                    "action": "PRIORITY_BUILDING_UPGRADE",
                    "target": next_bld,
                    "reason": strategy_res["reason"]
                }

        # Army / Lab Research (if idle)
        next_troop = self.priority_mgr.get_next_priority_target("1", "troops", 17, raw_data=live_rd)
        lab_idle = (live_rd.get("lab_status") == "free" or not any(u.get("timer", 0) > 0 for u in live_rd.get("units", []) + live_rd.get("spells", [])))
        if lab_idle and next_troop:
            return {
                "brain": "A",
                "slot": 1,
                "action": "PRIORITY_TROOP_UPGRADE",
                "target": next_troop,
                "reason": "Laboratory is idle on Main TH17."
            }

        # Hero Pet Research (if idle)
        next_pet = self.priority_mgr.get_next_priority_target("1", "pets", 17, raw_data=live_rd)
        pet_idle = (live_rd.get("pet_status") == "free" or not any(p.get("timer", 0) > 0 for p in live_rd.get("pets", [])))
        if pet_idle and next_pet:
            return {
                "brain": "A",
                "slot": 1,
                "action": "PRIORITY_PET_UPGRADE",
                "target": next_pet,
                "reason": "Pet House is idle on Main TH17."
            }

        # Wall Dumping & Farming
        if account.free_builders > 0 and account.unmaxed_walls_count > 0:
            if cur_gold > 4000000 or cur_elixir > 4000000:
                return {
                    "brain": "A",
                    "slot": 1,
                    "action": "WALL_DUMP_ONLY",
                    "reason": "High resources on Main TH17 with preserved wall builder."
                }
            else:
                return {
                    "brain": "A",
                    "slot": 1,
                    "action": "FARM_WITH_DUMP",
                    "reason": "Active farming phase: farm resources and dump into walls."
                }

        # If all builders busy: strictly farm to fill storages before yielding or breaking
        if account.free_builders == 0:
            if cur_gold < max_storage * 0.95 or cur_elixir < max_storage * 0.95:
                return {
                    "brain": "A",
                    "slot": 1,
                    "action": "FARM_NO_DUMP",
                    "reason": f"All builders busy on Main TH17. Storages not full ({cur_gold:,}/{max_storage:,} Gold, {cur_elixir:,}/{max_storage:,} Elixir). Farming to fill storages to 100% capacity before yielding.",
                    "strategy_result": strategy_res
                }
            elif has_feeder_work:
                return {
                    "brain": "A",
                    "slot": 1,
                    "action": "ALL_BUILDERS_BUSY_YIELD",
                    "reason": "All builders busy and storages 100% full on Main TH17. Yielding control to Feeder Fleet to utilize idle builders.",
                    "yield_to_brain_b": True
                }
            else:
                return {
                    "brain": "A",
                    "slot": 1,
                    "action": "ALL_BUSY_AND_FULL",
                    "reason": "Main TH17 has all builders busy and storages 100% full. Yielding to Brain B.",
                    "yield_to_brain_b": True
                }

        return {
            "brain": "A",
            "slot": 1,
            "action": "STANDBY",
            "reason": "Main TH17 has no pending operations."
        }


# ═══════════════════════════════════════════════════════════════════
#  BRAIN B: FEEDER FLEET CONTROLLER (SLOTS 2, 3, 4, 5)
# ═══════════════════════════════════════════════════════════════════

class BrainBController:
    """
    Subordinate Feeder Brain for Slots 2, 3, 4, 5:
    - Runs strictly during Brain A's breaks or when Main is fully busy & full.
    - Follows November 2026 Feeder meta: Offenses first (Army Camps, Barracks, Lab, CC)
      ➔ Key Defenses.
    - Checks Brain A's timeline before every action to yield cleanly before wakeups.
    """

    def __init__(self, memory: GlobalMemoryGraph, priority_mgr: PriorityManager, clock: UniversalClock):
        self.memory = memory
        self.priority_mgr = priority_mgr
        self.clock = clock

    def should_yield_to_brain_a(self) -> Tuple[bool, str]:
        """
        Checks if Brain A has an upcoming wake event or builder unlock in <= 5 minutes.
        """
        main_acc = self.memory.get_main_account()
        if not main_acc:
            return False, ""

        # Condition 1: Main has a free builder waiting
        if main_acc.free_builders > 0:
            return True, f"Brain A Preemption: Main TH17 has {main_acc.free_builders} free builder(s) waiting!"

        # Condition 2: Main builder finishes in <= 5 minutes (300s)
        if 0 < main_acc.earliest_free_sec <= 300.0:
            return True, f"Brain A Preemption: Main builder unlocking in {main_acc.earliest_free_sec/60:.1f} minutes!"

        return False, ""

    def select_best_feeder_slot(self, current_slot: int = 2) -> Optional[int]:
        """
        Selects which feeder account needs attention most:
        Checks Slots 2, 3, 4, 5 for free builders and pending priority upgrades.
        """
        feeder_slots = [2, 3, 4, 5]
        # Check current slot first if it is a feeder
        candidates = []
        for s in feeder_slots:
            acc = self.memory.get_account_by_slot(s)
            if not acc:
                continue
            bld = self.priority_mgr.get_next_priority_target(str(s), "buildings", acc.th_level)
            lab_free = acc.free_builders > 0 or True  # Feeder lab check
            troop = self.priority_mgr.get_next_priority_target(str(s), "troops", acc.th_level)

            score = 0
            if acc.free_builders > 0 and bld:
                score += 10
            if acc.free_builders > 0 and acc.unmaxed_walls_count > 0:
                score += 5
            if troop:
                score += 3
            if score > 0:
                candidates.append((s, score))

        if not candidates:
            return None

        # Sort by score descending
        candidates.sort(key=lambda c: c[1], reverse=True)
        return candidates[0][0]

    def evaluate_cycle(self, active_account: AccountSnapshot, live_rd: Dict[str, Any]) -> Dict[str, Any]:
        """
        Evaluates one decision step for a feeder account.
        """
        slot = active_account.slot_index

        # Preemption check: Does Brain A need right-of-way?
        preempt, reason = self.should_yield_to_brain_a()
        if preempt:
            return {
                "brain": "B",
                "slot": slot,
                "action": "YIELD_TO_BRAIN_A",
                "reason": reason,
                "switch_to_slot": 1
            }

        # 1. Building Upgrades (Offenses first)
        next_bld = self.priority_mgr.get_next_priority_target(str(slot), "buildings", active_account.th_level, raw_data=live_rd)
        if active_account.free_builders > 0 and next_bld:
            return {
                "brain": "B",
                "slot": slot,
                "action": "PRIORITY_BUILDING_UPGRADE",
                "target": next_bld,
                "reason": f"Slot {slot} feeder priority upgrade: {next_bld.get('name')} ➔ Lvl {next_bld.get('target_level')}"
            }

        # 2. Laboratory Research
        next_troop = self.priority_mgr.get_next_priority_target(str(slot), "troops", active_account.th_level, raw_data=live_rd)
        lab_idle = (live_rd.get("lab_status") == "free" or not any(u.get("timer", 0) > 0 for u in live_rd.get("units", []) + live_rd.get("spells", [])))
        if lab_idle and next_troop:
            return {
                "brain": "B",
                "slot": slot,
                "action": "PRIORITY_TROOP_UPGRADE",
                "target": next_troop,
                "reason": f"Slot {slot} laboratory idle research: {next_troop.get('name')}"
            }

        # 3. Wall Sinking or Farming
        if active_account.free_builders > 0 and active_account.unmaxed_walls_count > 0:
            cur_gold = getattr(active_account, "gold", 0) or 0
            cur_elixir = getattr(active_account, "elixir", 0) or 0
            if cur_gold > 2000000 or cur_elixir > 2000000:
                return {
                    "brain": "B",
                    "slot": slot,
                    "action": "WALL_DUMP_ONLY",
                    "reason": f"Slot {slot} feeder wall dumping."
                }
            else:
                return {
                    "brain": "B",
                    "slot": slot,
                    "action": "FARM_WITH_DUMP",
                    "reason": f"Slot {slot} feeder farming with wall dump."
                }

        # 4. Check if another feeder account needs attention
        other_feeder = self.select_best_feeder_slot(current_slot=slot)
        if other_feeder and other_feeder != slot:
            return {
                "brain": "B",
                "slot": slot,
                "action": "SWITCH_FEEDER_ACCOUNT",
                "reason": f"Slot {slot} has no pending work. Switching to Slot {other_feeder}.",
                "switch_to_slot": other_feeder
            }

        return {
            "brain": "B",
            "slot": slot,
            "action": "FEEDER_STANDBY",
            "reason": f"All feeder accounts (Slots 2-5) are busy/optimized."
        }
