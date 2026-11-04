"""
TH17 Strategy Profile: Late-Game Staggering, Merged Defenses & Root Rider / Sneaky Farming.
"""

from typing import Dict, List, Any
from brain.strategies.base_strategy import BaseStrategy

class TH17Strategy(BaseStrategy):
    def __init__(self):
        super().__init__(th_level=17)

    def get_army_composition(self) -> Dict[str, Any]:
        return {
            "farming": {
                "troops": {"Sneaky Goblin": 70, "Super Barbarian": 20, "Wall Breaker": 8},
                "spells": {"Jump Spell": 3, "Invisibility Spell": 4, "Earthquake Spell": 1},
                "sieges": ["Log Launcher", "Flame Flinger"]
            },
            "trophy_war": {
                "troops": {"Root Rider": 8, "Valkyrie": 6, "Electro Titan": 2, "Druid": 3},
                "spells": {"Rage Spell": 2, "Freeze Spell": 3, "Healing Spell": 2},
                "sieges": ["Siege Barracks"]
            }
        }

    def get_priority_hierarchy(self) -> List[str]:
        return [
            "Hero Hall", "Pet House", "Laboratory", "Clan Castle",
            "Monolith", "Eagle Artillery", "Scattershot", "Ricochet Cannon",
            "Multi-Archer Tower", "Inferno Tower", "Air Defense", "X-Bow"
        ]

    def get_farming_session_target(self) -> Dict[str, Any]:
        return {
            "gold_target_per_session": 15000000,
            "elixir_target_per_session": 15000000,
            "dark_elixir_target": 120000,
            "wall_dump_buffer_gold": 2000000, # Leave 2M reserve for searches
            "min_wall_level_target": 17
        }
