"""
Base Strategy Interface: Abstract contract for individual Town Hall strategy profiles.
"""

from abc import ABC, abstractmethod
from typing import Dict, List, Any

class BaseStrategy(ABC):
    def __init__(self, th_level: int):
        self.th_level = th_level

    @abstractmethod
    def get_army_composition(self) -> Dict[str, Any]:
        """Return the ideal army training profile for this Town Hall level."""
        pass

    @abstractmethod
    def get_priority_hierarchy(self) -> List[str]:
        """Return the priority tier hierarchy of structures for this Town Hall."""
        pass

    @abstractmethod
    def get_farming_session_target(self) -> Dict[str, Any]:
        """Return loot targets and wall dumping rules for a standard session."""
        pass

    def get_preferred_farming_sequence(self) -> str:
        """Return the .json macro sequence best suited for farming at this Town Hall."""
        return "home village wall dumping.json"
