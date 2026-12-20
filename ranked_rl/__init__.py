"""Standalone Ranked Mode RL AI package (`ranked_rl/`).

Self-contained reinforcement-learning + test-time-search + computer-vision attack
system for Clash of Clans Ranked Mode bases.  Everything in this package is new
code: the root automation files (`autoclicker.py`, `main_brain.py`, `fresh_brain/`,
`brain/`, `hand/`, `home_village/`, `sequences/`, `templates/`) are never modified.
The Windows helpers `human_mouse.py`, `input_sender.py`, `anomaly_detector.py` and
`resource_tracker.py` are reused read-only behind lazy, injectable adapters so every
unit test and offline pipeline runs headlessly on Linux.

See `docs/RANKED_RL_AI_MASTER_BLUEPRINT.md` (authoritative specification) and
`ranked_rl/README.md` for the phase-by-phase build plan and verification gates.
"""

__version__ = "0.1.0"
PACKAGE_NAME = "ranked_rl"
