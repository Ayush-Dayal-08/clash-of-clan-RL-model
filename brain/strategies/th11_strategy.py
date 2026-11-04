"""
TH11-13 Strategy Profile: Sneaky Goblins, Grand Warden, Royal Champion & Eagle Artillery.
"""

from typing import Dict, List, Any
from brain.strategies.base_strategy import BaseStrategy

class TH11Strategy(BaseStrategy):
    def __init__(self, th_level: int = 11):
        super().__init__(th_level=th_level)

    def get_army_composition(self) -> Dict[str, Any]:
        return {
            "farming": {
                "troops": {"Sneaky Goblin": 60, "Super Barbarian": 20, "Wall Breaker": 8},
                "spells": {"Jump Spell": 2, "Invisibility Spell": 3, "Earthquake Spell": 2},
                "sieges": ["Log Launcher"]
            }
        }

    def get_priority_hierarchy(self) -> List[str]:
        return [
            "Grand Warden", "Royal Champion", "Eagle Artillery", "Scattershot",
            "Laboratory", "Clan Castle", "Army Camp", "Inferno Tower", "Air Defense"
        ]

    def get_farming_session_target(self) -> Dict[str, Any]:
        return {
            "gold_target_per_session": 8000000,
            "elixir_target_per_session": 8000000,
            "dark_elixir_target": 60000,
            "wall_dump_buffer_gold": 1000000,
            "min_wall_level_target": 12
        }
