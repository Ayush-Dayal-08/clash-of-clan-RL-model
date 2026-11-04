"""
Event Knobs: Independent Multipliers & Modifiers for in-game events.
Handles Hammer Jam, Gold Pass, custom discount events with automated expiry.
"""

import json
import os
import time
from typing import Dict, Any, Optional

DEFAULT_CONFIG_PATH = os.path.join("config", "events.json")

class EventKnobs:
    def __init__(self, config_path: str = DEFAULT_CONFIG_PATH):
        self.config_path = config_path
        self.active_event_name: str = "Standard"
        self.expiry_timestamp: Optional[float] = None
        self.modifiers: Dict[str, float] = {
            "building_cost": 1.0,
            "building_time": 1.0,
            "wall_cost": 1.0,
            "lab_cost": 1.0,
            "lab_time": 1.0,
            "hero_cost": 1.0,
        }
        self.load()

    def is_active(self) -> bool:
        """Check if an active event is currently running and not expired."""
        if self.expiry_timestamp is None:
            return self.active_event_name != "Standard"
        if time.time() > self.expiry_timestamp:
            self.reset_to_default()
            return False
        return True

    def reset_to_default(self) -> None:
        """Reset all multipliers back to 1.0 (standard game stats)."""
        self.active_event_name = "Standard"
        self.expiry_timestamp = None
        for k in self.modifiers:
            self.modifiers[k] = 1.0
        self.save()

    def set_hammer_jam(self, duration_days: float = 14.0) -> None:
        """Preset: Hammer Jam (50% off buildings, walls, and build time)."""
        self.active_event_name = "Hammer Jam"
        self.expiry_timestamp = time.time() + (duration_days * 86400)
        self.modifiers["building_cost"] = 0.50
        self.modifiers["building_time"] = 0.50
        self.modifiers["wall_cost"] = 0.50
        self.modifiers["hero_cost"] = 0.50
        self.save()

    def set_gold_pass(self, discount_pct: int = 20, duration_days: float = 30.0) -> None:
        """Preset: Gold Pass Builder Boost (Cost & time reduced, walls unaffected)."""
        self.active_event_name = f"Gold Pass {discount_pct}%"
        self.expiry_timestamp = time.time() + (duration_days * 86400)
        factor = 1.0 - (discount_pct / 100.0)
        self.modifiers["building_cost"] = factor
        self.modifiers["building_time"] = factor
        self.modifiers["lab_cost"] = factor
        self.modifiers["lab_time"] = factor
        self.modifiers["hero_cost"] = factor
        self.modifiers["wall_cost"] = 1.0  # Gold Pass excludes walls
        self.save()

    def set_custom_knob(self, knob_name: str, multiplier: float, duration_hours: Optional[float] = None) -> None:
        """Set an individual knob directly."""
        if knob_name in self.modifiers:
            self.modifiers[knob_name] = max(0.01, min(multiplier, 2.0))
            if duration_hours:
                self.expiry_timestamp = time.time() + (duration_hours * 3600)
            self.save()

    def scale_building_cost(self, base_cost: int) -> int:
        if not self.is_active():
            return base_cost
        return int(base_cost * self.modifiers.get("building_cost", 1.0))

    def scale_building_time(self, base_sec: int, potion_speed: float = 1.0) -> float:
        """Calculate effective seconds factoring event time discount and active potion."""
        if not self.is_active():
            time_factor = 1.0
        else:
            time_factor = self.modifiers.get("building_time", 1.0)
        speed = max(1.0, potion_speed)
        return (base_sec * time_factor) / speed

    def scale_wall_cost(self, base_wall_cost: int) -> int:
        if not self.is_active():
            return base_wall_cost
        return int(base_wall_cost * self.modifiers.get("wall_cost", 1.0))

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
            data = {
                "active_event": self.active_event_name,
                "expiry_timestamp": self.expiry_timestamp,
                "modifiers": self.modifiers,
                "updated_at": time.time()
            }
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def load(self) -> None:
        if not os.path.exists(self.config_path):
            return
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.active_event_name = data.get("active_event", "Standard")
            self.expiry_timestamp = data.get("expiry_timestamp")
            loaded_mods = data.get("modifiers", {})
            for k, v in loaded_mods.items():
                if k in self.modifiers:
                    self.modifiers[k] = float(v)
            # Check expiry immediately on load
            self.is_active()
        except Exception:
            self.reset_to_default()
