"""Phase 7: live combat tracker — 2-5 Hz high-SNR HUD scanning.

The blueprint is explicit: do **not** re-run the full 100-building YOLO every
tick (spell glow and troop clutter cause false boxes).  The tracker watches four
clean signals on cheap crops of the HUD / battlefield:

1. **Hero Portrait HP bars** — fixed normalized bottom-bar crops; the HP ratio
   is the coloured fraction of each bar, triggering hero abilities when it
   drops below the configured threshold (or before lethal bursts).
2. **CC emergence / popped Tesla / Tornado swirl** — ROI change-fraction
   triggers around the Clan Castle circle / known Tesla footprints: a large
   pixel change in a small ROI flags the event, injecting confirmed threat
   coordinates into the plan / policy.
3. **Main troop pack centroid** — centroid of troop-coloured pixels in the
   field crop, steering backend troops / siege release / cleanup drops.
4. **Rubble confirmation** — the Klaussss27 rule: a building counts as
   destroyed only when its patch turns rubble-coloured (missing alone != dead).

Every ROI is defined in normalized (0..1) coordinates resolved through the
current screen size; every function takes plain numpy frames so tests run on
synthetic images, and the capture callable is injectable (root
``resource_tracker.capture_screen_rect`` on Windows, synthetic in CI).
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants  # noqa: E402

# Normalized HUD regions (defaults; configs/button_calibration.json can override).
HERO_BAR_REGIONS = {
    "barbarian_king": (0.620, 0.905, 0.028, 0.008),
    "archer_queen": (0.660, 0.905, 0.028, 0.008),
    "grand_warden": (0.700, 0.905, 0.028, 0.008),
    "royal_champion": (0.740, 0.905, 0.028, 0.008),
    "minion_prince": (0.780, 0.905, 0.028, 0.008),
}
CC_TRIGGER_REGION = (0.40, 0.42, 0.10, 0.06)       # normalized clan castle area
PACK_FIELD_REGION = (0.10, 0.12, 0.80, 0.62)       # battlefield crop

MIN_POLL_SECONDS = 0.2      # 5 Hz ceiling
MAX_POLL_SECONDS = 0.5      # 2 Hz floor
TRIGGER_CHANGE_FRACTION = 0.06
RUBBLE_CHANGE_FRACTION = 0.35


def _crop(frame: np.ndarray, region: tuple[float, float, float, float]) -> np.ndarray:
    """Normalized (x, y, w, h) crop of an HxW[x3] frame."""
    height, width = frame.shape[:2]
    x, y = int(region[0] * width), int(region[1] * height)
    w, h = int(region[2] * width), int(region[3] * height)
    return frame[y:y + max(1, h), x:x + max(1, w)]


@dataclass
class LiveSignals:
    t: float
    poll_hz: float
    hero_hp: dict = field(default_factory=dict)          # {hero: ratio 0..1}
    cc_emerged: bool = False
    tesla_popped: bool = False
    tornado_active: bool = False
    pack_centroid: Optional[tuple[int, int]] = None      # pixels
    rubble_confirmed: set = field(default_factory=set)    # tile ids / names
    notes: list = field(default_factory=list)


class LiveTracker:
    """Stateful 2-5 Hz tracker over an injectable frame source."""

    def __init__(self, capture: Callable[[int, int, int, int], np.ndarray],
                 screen: tuple[int, int] = (1600, 900),
                 hero_hp_threshold: float = 0.35,
                 poll_interval: float = 0.25,
                 regions: dict | None = None):
        if not MIN_POLL_SECONDS <= poll_interval <= MAX_POLL_SECONDS:
            raise ValueError(f"poll interval must be {MIN_POLL_SECONDS}-{MAX_POLL_SECONDS}s "
                              "(2-5 Hz)")
        self.capture = capture
        self.screen = screen
        self.hero_hp_threshold = hero_hp_threshold
        self.poll_interval = poll_interval
        self.regions = regions or {"cc": CC_TRIGGER_REGION, "field": PACK_FIELD_REGION}
        self._cc_baseline: Optional[np.ndarray] = None
        self._tesla_baselines: dict[tuple, np.ndarray] = {}
        self._building_baselines: dict[tuple, np.ndarray] = {}
        self._t0 = time.perf_counter()
        self.last_signals: LiveSignals | None = None

    # -- signal 1: hero portrait HP bars ------------------------------------------
    def hero_hp_ratios(self, frame: np.ndarray) -> dict:
        """Coloured fraction of each hero HP bar (green/red dominant pixels)."""
        ratios = {}
        for hero, region in HERO_BAR_REGIONS.items():
            bar = _crop(frame, region)
            if bar.size == 0:
                ratios[hero] = None
                continue
            if bar.ndim == 3:
                # HP pixels are saturated (green->red); background is grey/dark.
                saturation = bar.max(axis=2).astype(int) - bar.min(axis=2).astype(int)
                filled = (saturation > 40).sum(axis=1)
                width = max(1, bar.shape[1])
                ratios[hero] = round(float(filled.max()) / width, 4)
            else:
                ratios[hero] = None
        return ratios

    def heroes_needing_ability(self, ratios: dict) -> list:
        return [hero for hero, ratio in ratios.items()
                if ratio is not None and ratio <= self.hero_hp_threshold]

    # -- signal 2: CC emergence / popped Tesla / tornado -------------------------------
    def _change_fraction(self, baseline: np.ndarray, current: np.ndarray) -> float:
        if baseline.shape != current.shape:
            return 1.0
        if baseline.ndim == 3:
            diff = np.abs(current.astype(int) - baseline.astype(int)).sum(axis=2)
            changed = (diff > 60).mean()
        else:
            changed = (np.abs(current.astype(int) - baseline.astype(int)) > 60).mean()
        return float(changed)

    def cc_emergence(self, frame: np.ndarray) -> bool:
        roi = _crop(frame, self.regions["cc"])
        if self._cc_baseline is None:
            self._cc_baseline = roi.copy()
            return False
        changed = self._change_fraction(self._cc_baseline, roi)
        return changed >= TRIGGER_CHANGE_FRACTION

    def tesla_pop(self, frame: np.ndarray, tiles: list[tuple[int, int]]) -> bool:
        """ROI change at known candidate Tesla footprints (pixels injected)."""
        for tile in tiles:
            roi = _crop(frame, _pixel_region(tile, self.screen))
            baseline = self._tesla_baselines.get(tile)
            if baseline is None:
                self._tesla_baselines[tile] = roi.copy()
                continue
            if self._change_fraction(baseline, roi) >= TRIGGER_CHANGE_FRACTION:
                return True
        return False

    def tornado_active(self, frame: np.ndarray, tiles: list[tuple[int, int]]) -> bool:
        """Abstract swirl detector: sustained ROI churn at a candidate tile."""
        return self.tesla_pop(frame, tiles)

    # -- signal 3: pack centroid -------------------------------------------------------
    def pack_centroid(self, frame: np.ndarray) -> Optional[tuple[int, int]]:
        """Centroid of troop-coloured pixels in the battlefield crop.

        Lightweight colour pass: bright warm blobs (troop banners/skins vary,
        so we take the most-saturated decile and average its positions — a
        deliberately cheap, deterministic proxy for "where is my main pack".
        """
        field = _crop(frame, self.regions["field"])
        if field.ndim != 3 or field.size == 0:
            return None
        saturation = (field.max(axis=2).astype(int) - field.min(axis=2).astype(int))
        # percentile floors at an absolute minimum so empty (dark) fields
        # do not latch onto sensor noise, and dead fields return None
        threshold = max(float(np.percentile(saturation, 90)), 30.0)
        ys, xs = np.nonzero(saturation >= threshold)
        if len(xs) == 0:
            return None
        region = self.regions["field"]
        width, height = self.screen
        origin_x, origin_y = int(region[0] * width), int(region[1] * height)
        return int(origin_x + xs.mean()), int(origin_y + ys.mean())

    # -- signal 4: rubble confirmation --------------------------------------------------
    def rubble_confirmed(self, frame: np.ndarray, tiles: dict) -> set:
        """Klaussss27 rule: destroyed == building patch turned rubble-coloured.

        ``tiles`` maps names to pixel patches ``{name: (x, y, w, h)}``; a tile
        confirms when its mean brightness drops far below the battle baseline
        (rubble is dark/grey vs. living buildings).
        """
        confirmed = set()
        for name, (x, y, w, h) in tiles.items():
            patch = frame[y:y + h, x:x + w]
            baseline = self._building_baselines.get(name)
            if baseline is None:
                self._building_baselines[name] = patch.copy()
                continue
            dimming = 1.0 - float(patch.mean()) / max(1.0, float(baseline.mean()))
            if dimming >= RUBBLE_CHANGE_FRACTION:
                confirmed.add(name)
        return confirmed

    # -- polling loop -----------------------------------------------------------------
    def poll(self, tesla_tiles: list | None = None,
             building_patches: dict | None = None) -> LiveSignals:
        """One 2-5 Hz scan over the four signals."""
        started = time.perf_counter()
        frame = self.capture(0, 0, self.screen[0], self.screen[1])
        signals = LiveSignals(t=round(time.perf_counter() - self._t0, 3),
                               poll_hz=round(1.0 / self.poll_interval, 2))
        signals.hero_hp = self.hero_hp_ratios(frame)
        signals.cc_emerged = self.cc_emergence(frame)
        signals.tesla_popped = self.tesla_pop(frame, tesla_tiles or [])
        signals.pack_centroid = self.pack_centroid(frame)
        signals.rubble_confirmed = self.rubble_confirmed(frame, building_patches or {})
        low = self.heroes_needing_ability(signals.hero_hp)
        if low:
            signals.notes.append(f"hero ability threshold reached: {low}")
        elapsed = time.perf_counter() - started
        self.last_signals = signals
        self._last_scan_seconds = elapsed
        return signals


def _pixel_region(center: tuple[int, int], screen: tuple[int, int],
                  half: int = 24) -> tuple[float, float, float, float]:
    """A small normalized ROI around a pixel (x, y)."""
    x, y = center
    return (max(0.0, (x - half) / screen[0]), max(0.0, (y - half) / screen[1]),
            2 * half / screen[0], 2 * half / screen[1])
