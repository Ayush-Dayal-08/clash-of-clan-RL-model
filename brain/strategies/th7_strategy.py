"""
TH7 Strategy Profile: Hero Hall / Barbarian King Unlock, Mass Dragons, Offense Rush.
"""

from typing import Dict, List, Any
from brain.strategies.base_strategy import BaseStrategy

class TH7Strategy(BaseStrategy):
    def __init__(self):
        super().__init__(th_level=7)

    def get_army_composition(self) -> Dict[str, Any]:
        return {
            "farming": {
                "troops": {"Barbarian": 70, "Archer": 90, "Goblin": 30, "Wall Breaker": 5},
                "spells": {"Lightning Spell": 4}
            }
        }

    def get_priority_hierarchy(self) -> List[str]:
        return [
            "Hero Hall", "Barbarian King", "Laboratory", "Army Camp",
            "Dark Elixir Storage", "Dark Elixir Drill", "Air Defense", "Mortar"
        ]

    def get_farming_session_target(self) -> Dict[str, Any]:
        return {
            "gold_target_per_session": 2500000,
            "elixir_target_per_session": 2500000,
            "dark_elixir_target": 10000,
            "wall_dump_buffer_gold": 50000,
            "min_wall_level_target": 7
        }
