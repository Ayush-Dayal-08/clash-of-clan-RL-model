"""
TH8 Strategy Profile: Barbarian King Level 15, Mass Dragons / BArch, Level 8 Walls.
"""

from typing import Dict, List, Any
from brain.strategies.base_strategy import BaseStrategy

class TH8Strategy(BaseStrategy):
    def __init__(self):
        super().__init__(th_level=8)

    def get_army_composition(self) -> Dict[str, Any]:
        return {
            "farming": {
                "troops": {"Barbarian": 80, "Archer": 100, "Wall Breaker": 10},
                "spells": {"Lightning Spell": 6}
            },
            "heavy_dragons": {
                "troops": {"Dragon": 10, "Balloon": 4},
                "spells": {"Lightning Spell": 6}
            }
        }

    def get_priority_hierarchy(self) -> List[str]:
        return [
            "Barbarian King", "Laboratory", "Clan Castle", "Air Defense",
            "Hidden Tesla", "Wizard Tower", "Mortar", "Cannons", "Archer Towers"
        ]

    def get_farming_session_target(self) -> Dict[str, Any]:
        return {
            "gold_target_per_session": 4000000,
            "elixir_target_per_session": 4000000,
            "dark_elixir_target": 25000,
            "wall_dump_buffer_gold": 100000,
            "min_wall_level_target": 8
        }
