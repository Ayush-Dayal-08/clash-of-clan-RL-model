"""
Upgrade Evaluator: Mathematical scoring, Lookahead Staggering, and Micro-Scheduling engine.
Decides whether to dump walls, start a major defense, micro-fit a trap before breaks,
or enforce 100% builder occupancy during active Builder Potions.
"""

from typing import Dict, List, Optional, Any, Tuple
from brain.event_knobs import EventKnobs
from spine.contracts import AccountSnapshot

TOWN_HALL_UPGRADES: Dict[int, Dict[str, Any]] = {
    1: {"cost": 1000, "duration_sec": 10},
    2: {"cost": 4000, "duration_sec": 1800},
    3: {"cost": 25000, "duration_sec": 10800},
    4: {"cost": 150000, "duration_sec": 21600},
    5: {"cost": 500000, "duration_sec": 43200},
    6: {"cost": 1000000, "duration_sec": 64800},
    7: {"cost": 2000000, "duration_sec": 86400},
    8: {"cost": 2500000, "duration_sec": 172800},
    9: {"cost": 3500000, "duration_sec": 259200},
    10: {"cost": 4000000, "duration_sec": 432000},
    11: {"cost": 6000000, "duration_sec": 518400},
    12: {"cost": 9000000, "duration_sec": 604800},
    13: {"cost": 12000000, "duration_sec": 648000},
    14: {"cost": 13000000, "duration_sec": 691200},
    15: {"cost": 15000000, "duration_sec": 777600},
    16: {"cost": 16000000, "duration_sec": 864000},
    17: {"cost": 25000000, "duration_sec": 1036800},
}

class UpgradeEvaluator:
    def __init__(self, event_knobs: Optional[EventKnobs] = None, auto_upgrade_th: bool = True):
        self.knobs = event_knobs or EventKnobs()
        self.auto_upgrade_th = auto_upgrade_th

    def is_structural_base_maxed(self, account: AccountSnapshot, available_upgrades: List[Dict[str, Any]]) -> Tuple[bool, str]:
        """
        User Rule: Town Hall upgrades when all structural upgrades are complete:
        - Defenses, Collectors, Storages, and Traps must have 0 remaining upgrades for this TH.
        - Walls must be 100% maxed (unmaxed_walls_count == 0).
        - EXCLUDED: Heroes, Troops, Spells, Pets, Equipment do NOT block TH upgrade.
        """
        # 1. Check Walls
        if account.unmaxed_walls_count > 0:
            return False, f"{account.unmaxed_walls_count} walls still need upgrading to current TH max"

        # 2. Check remaining structural upgrades (Defenses, Collectors, Storages, Traps)
        # Exclude heroes, hero altars, troop research, pets, and equipment
        blocking_structures = []
        for u in available_upgrades:
            name = u.get("name", "").lower()
            cat = str(u.get("category", "")).lower()

            # Ignore heroes, troop/spell research, and equipment
            if any(h in name for h in ["king", "queen", "warden", "champion", "minion prince", "dragon duke", "hero altar"]):
                continue
            if cat in ["hero", "pet", "troop", "spell", "siege", "equipment"]:
                continue

            blocking_structures.append(u.get("name", "Unknown Structure"))

        if blocking_structures:
            sample = ", ".join(blocking_structures[:3])
            more = f" (+{len(blocking_structures)-3} more)" if len(blocking_structures) > 3 else ""
            return False, f"{len(blocking_structures)} structural upgrades remaining: {sample}{more}"

        return True, f"All defenses, collectors, storages, traps, and walls are 100% maxed for TH {account.th_level}!"

    def evaluate_builder_action(
        self,
        account: AccountSnapshot,
        available_upgrades: List[Dict[str, Any]],
        current_gold: int,
        current_elixir: int,
        session_remaining_sec: float,
        planned_break_sec: float = 21600.0  # default 6h break
    ) -> Dict[str, Any]:
        """
        Evaluate the optimal action for free builders on this account.
        Returns a strategic directive dictionary:
          {
            "action": "LOCK_POTION" | "MICRO_FIT_BREAK" | "STAGGER_HOLD_WALLS" | "START_MAJOR_DEFENSE",
            "target_upgrade": dict or None,
            "walls_to_dump": int,
            "reason": str
          }
        """
        # RULE 0: All Builders Occupied -> Wall Dumping Unavailable
        if account.free_builders == 0:
            return {
                "action": "FARM_FULL_RESOURCES_NO_DUMP",
                "target_upgrade": None,
                "walls_to_dump": 0,
                "reason": f"All {account.builder_count} builders are busy (earliest unlock in {account.earliest_free_sec/3600:.1f}h). Wall dumping unavailable. Farm to fill resources to full capacity."
            }

        # RULE 1: Active Builder Potion Override (100% Builder Occupancy)
        if account.potion_speed > 1.0 or account.potion_remaining_sec > 0:
            best_upgrade = self._find_longest_upgrade(available_upgrades, current_gold, current_elixir)
            return {
                "action": "LOCK_POTION",
                "target_upgrade": best_upgrade,
                "walls_to_dump": 0,
                "reason": f"Builder Potion active ({account.potion_speed}x)! Lock all builders on maximum duration upgrades."
            }

        # RULE 2: Pre-Break Micro-Fit (Entering offline rest window)
        # If session is expiring within 10 minutes and we have a free builder
        if session_remaining_sec <= 600.0 and account.free_builders >= 1:
            # Find an upgrade that finishes WITHIN the break duration
            micro_target = self._find_break_fit_upgrade(available_upgrades, planned_break_sec, current_gold, current_elixir)
            if micro_target:
                # Dump whatever excess loot remains before starting the micro-fit
                cost = self.knobs.scale_building_cost(micro_target.get("cost", 0))
                excess_gold = max(0, current_gold - cost)
                wall_cost = self.knobs.scale_wall_cost(micro_target.get("wall_cost_ref", 500000))
                walls_to_dump = excess_gold // wall_cost if wall_cost > 0 else 0

                return {
                    "action": "MICRO_FIT_BREAK",
                    "target_upgrade": micro_target,
                    "walls_to_dump": walls_to_dump,
                    "reason": f"Account entering {planned_break_sec/3600:.1f}h break! Start '{micro_target['name']}' to complete while offline."
                }

        # RULE 3 & 4: Rolling Staggering & Wall Dumping
        # Check when next busy builder completes
        t_next = account.earliest_free_sec
        
        # Case A: Next builder unlocks soon (<= 2 hours) -> KEEP FREE for walls!
        if account.free_builders == 1 and t_next > 0 and t_next <= 7200.0:
            wall_cost = self.knobs.scale_wall_cost(1000000) # baseline reference
            dumpable = current_gold // wall_cost if wall_cost > 0 else 0
            return {
                "action": "STAGGER_HOLD_WALLS",
                "target_upgrade": None,
                "walls_to_dump": min(dumpable, account.unmaxed_walls_count),
                "reason": f"Next builder unlocks in {t_next/3600:.1f}h (<= 2h). Hold floating builder free and sink loot into walls."
            }

        # Case B: Multiple builders free, or next builder far away -> Start major defense!
        best_upgrade = self._find_longest_upgrade(available_upgrades, current_gold, current_elixir)

        # RULE 5: Autonomous Town Hall Upgrade (When Defenses, Collectors, Traps & Walls Maxed)
        # Excludes Heroes and Troops from blocking the Town Hall upgrade
        if self.auto_upgrade_th and account.th_level in TOWN_HALL_UPGRADES:
            next_th_info = TOWN_HALL_UPGRADES[account.th_level]
            th_cost = self.knobs.scale_building_cost(next_th_info["cost"])
            is_maxed, max_reason = self.is_structural_base_maxed(account, available_upgrades)

            if is_maxed:
                if current_gold >= th_cost:
                    th_dur = self.knobs.scale_building_time(next_th_info["duration_sec"], account.potion_speed)
                    return {
                        "action": "UPGRADE_TOWN_HALL",
                        "target_upgrade": {
                            "name": f"Town Hall ➔ Lvl {account.th_level + 1}",
                            "dataId": 1000001,
                            "target_lvl": account.th_level + 1,
                            "cost": th_cost,
                            "currency": "Gold",
                            "duration_sec": th_dur
                        },
                        "walls_to_dump": 0,
                        "reason": f"{max_reason} Autonomously upgrading Town Hall to level {account.th_level + 1}."
                    }
                else:
                    return {
                        "action": "FARM_FOR_TOWN_HALL",
                        "target_upgrade": None,
                        "walls_to_dump": 0,
                        "reason": f"Village structurally maxed for TH {account.th_level}! Farming gold to reach {th_cost:,} Gold for TH {account.th_level + 1}."
                    }

        if best_upgrade:
            cost = self.knobs.scale_building_cost(best_upgrade.get("cost", 0))
            excess_gold = max(0, current_gold - cost)
            wall_cost = self.knobs.scale_wall_cost(1000000)
            walls_to_dump = excess_gold // wall_cost if wall_cost > 0 else 0

            return {
                "action": "START_MAJOR_DEFENSE",
                "target_upgrade": best_upgrade,
                "walls_to_dump": min(walls_to_dump, account.unmaxed_walls_count),
                "reason": f"Start major defense '{best_upgrade['name']}' (takes {best_upgrade['duration_sec']/86400:.1f}d). Pre-dump excess into walls."
            }

        # Default fallback: Dump walls if room exists
        return {
            "action": "STAGGER_HOLD_WALLS",
            "target_upgrade": None,
            "walls_to_dump": min(current_gold // 1000000, account.unmaxed_walls_count),
            "reason": "Standard farming loop: maintain floating builder buffer for wall dumps."
        }

    def _find_longest_upgrade(self, upgrades: List[Dict[str, Any]], gold: int, elixir: int) -> Optional[Dict[str, Any]]:
        """Filter affordable upgrades and pick the longest duration (highest builder days)."""
        affordable = []
        for u in upgrades:
            cost = self.knobs.scale_building_cost(u.get("cost", 0))
            curr = u.get("currency", "Gold")
            if curr == "Gold" and gold >= cost:
                affordable.append(u)
            elif curr == "Elixir" and elixir >= cost:
                affordable.append(u)

        if not affordable:
            return None
        return max(affordable, key=lambda x: x.get("duration_sec", 0))

    def _find_break_fit_upgrade(
        self,
        upgrades: List[Dict[str, Any]],
        max_duration_sec: float,
        gold: int,
        elixir: int
    ) -> Optional[Dict[str, Any]]:
        """Find an affordable upgrade whose duration is <= break duration (micro-fit)."""
        candidates = []
        for u in upgrades:
            dur = self.knobs.scale_building_time(u.get("duration_sec", 0))
            if dur <= max_duration_sec:
                cost = self.knobs.scale_building_cost(u.get("cost", 0))
                curr = u.get("currency", "Gold")
                if curr == "Gold" and gold >= cost:
                    candidates.append((u, dur))
                elif curr == "Elixir" and elixir >= cost:
                    candidates.append((u, dur))

        if not candidates:
            return None
        # Pick the candidate that fills closest to max_duration_sec (e.g. 5.5h of a 6h break)
        candidates.sort(key=lambda x: x[1], reverse=True)
        return candidates[0][0]
