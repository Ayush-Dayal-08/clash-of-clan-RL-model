"""
home_village package — Clash of Clans Home Village Automation Engine
====================================================================
Contains:
- loot_scanner: Left-side raid available loot OCR (Gold, Elixir, Dark Elixir)
- base_scanner: Battlefield computer vision for outer collectors and base accessibility
- decision_engine: 50/25/25 Scoring system (Loot + Outer Collectors + Edrag Clustering)
- storage_reader: Top-right 3-resource storage bar reader (Gold, Elixir, Dark Elixir)
"""

from .loot_scanner import RaidLootScanner
from .base_scanner import BaseLayoutScanner
from .decision_engine import BaseDecisionEngine
from .storage_reader import HomeVillageStorageReader

__version__ = "1.0.0"

__all__ = [
    "RaidLootScanner",
    "BaseLayoutScanner",
    "BaseDecisionEngine",
    "HomeVillageStorageReader",
]
