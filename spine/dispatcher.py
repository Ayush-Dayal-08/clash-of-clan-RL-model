"""
Synaptic Dispatcher: Decoupled message routing between Brain and Hand.
Aliases and exposes SynapticBus for clean architectural naming.
"""

from spine.bus import SynapticBus

__all__ = ["SynapticBus"]
