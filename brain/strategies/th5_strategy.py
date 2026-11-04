"""
TH5 Strategy Profile: Fast BArch, Level 5 Walls, Rapid Offense Rush to TH6.
"""

from typing import Dict, List, Any
from brain.strategies.base_strategy import BaseStrategy

class TH5Strategy(BaseStrategy):
    def __init__(self):
        super().__init__(th_level=5)

    def get_army_composition(self) -> Dict[str, Any]:
        return {
            "farming": {
                "troops": {"Barbarian": 65, "Archer": 65, "Wall Breaker": 5},
                "spells": {"Lightning Spell": 1}
            }
        }

    def get_priority_hierarchy(self) -> List[str]:
        return [
            "Laboratory", "Clan Castle", "Army Camp", "Elixir Storage",
            "Gold Storage", "Wizard Tower", "Mortar", "Town Hall"
        ]

    def get_farming_session_target(self) -> Dict[str, Any]:
        return {
            "gold_target_per_session": 1000000,
            "elixir_target_per_session": 1000000,
            "dark_elixir_target": 0,
            "wall_dump_buffer_gold": 20000,
            "min_wall_level_target": 5
        }
