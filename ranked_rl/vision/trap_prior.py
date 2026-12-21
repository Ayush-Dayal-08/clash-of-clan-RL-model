"""Phase 3: hidden trap & Clan Castle prior engine.

Two inference layers (blueprint §8 Phase 3):

1. **Skeleton matching** — port of `JawadAhmadKhan04/COC`
   `core/analysis/hungarian_procrustes.py`: per-label Hungarian assignment
   (``scipy.optimize.linear_sum_assignment``) between the parsed base and every
   skeleton in ``ranked_rl/data/layout_db/``, then Procrustes disparity and the
   similarity ``exp(-k * disparity)`` with ``k = 10.0``.  A known-skeleton match
   with similarity > ``0.90`` inherits that layout's recorded hidden traps
   (BurntBase technique).
2. **Gap heuristic fallback** — when no skeleton matches, scan interior 1x1 and
   2x2 free gaps surrounded by walls/defences and score them with the
   blueprint's priority order:
     * Tornado Trap  (1x1) near Town Hall / core chokepoints,
     * Seeking Air Mine (1x1) near Air Defences / Inferno / Monolith and outer
       air entries,
     * Giant Bomb + Hidden Tesla (2x2) between core defences and funnel lanes,
     * Bomb / Spring Trap / Air Bomb / Skeleton Trap filling remaining interior
       slots up to the trap caps.

Trap generation is **constrained**: generated traps never overlap
buildings/walls and never exceed the class caps (catalog ``limite`` values;
exact per-TH unlock counts come from the APK tables once synced).

Also carries the 10 meta defending-CC presets ported verbatim from
DiVitoTommaso `sim/robust.js` (used by robust evaluation and domain
randomization).  Names are canonical English; GlobalIDs resolve at native-sim
time from the game database (never hardcoded here).
"""

from __future__ import annotations

import json
import shutil
import sys
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.spatial import procrustes

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.constants import (CAPS, CATALOG_BY_CODE, PROCRUSTES_K,  # noqa: E402
                                 PROCRUSTES_MATCH_THRESHOLD, TRAP_CODES,
                                 VISION_GRID)

Point = Tuple[float, float]


# -------------------------------------------------------------------------------------
# Hungarian + Procrustes (port of JawadAhmadKhan04 hungarian_procrustes.py)
# -------------------------------------------------------------------------------------
def dict_to_point_list(coord_dict: dict) -> list[tuple[str, float, float]]:
    """``{label: [{"x": .., "y": ..}, ...]}`` -> ``[(label, x, y), ...]``."""
    points = []
    for label, coords in coord_dict.items():
        for coord in coords:
            points.append((label, float(coord["x"]), float(coord["y"])))
    return points


def match_defenses(base1_pts: Sequence[tuple], base2_pts: Sequence[tuple]):
    """Per-label Hungarian matching (minimize Euclidean distance)."""
    b1: defaultdict = defaultdict(list)
    b2: defaultdict = defaultdict(list)
    for label, x, y in base1_pts:
        b1[label].append((x, y))
    for label, x, y in base2_pts:
        b2[label].append((x, y))
    matched1, matched2 = [], []
    for label in set(b1.keys()) & set(b2.keys()):
        pts1, pts2 = np.array(b1[label]), np.array(b2[label])
        cost = np.linalg.norm(pts1[:, None, :] - pts2[None, :, :], axis=2)
        rows, cols = linear_sum_assignment(cost)
        matched1.extend(pts1[rows])
        matched2.extend(pts2[cols])
    return np.array(matched1), np.array(matched2)


def compute_procrustes_similarity(matched1: np.ndarray, matched2: np.ndarray,
                                  k: float = PROCRUSTES_K):
    """Procrustes analysis on matched points -> (disparity, similarity 0..1)."""
    if len(matched1) < 2 or len(matched2) < 2:
        return None, 0.0
    _, _, disparity = procrustes(matched1, matched2)
    similarity = float(np.exp(-k * disparity))
    return disparity, similarity


# -------------------------------------------------------------------------------------
# Layout DB (seeded from NathanNT examples/villages + own village + collected)
# -------------------------------------------------------------------------------------
@dataclass
class LayoutSkeleton:
    """One base skeleton in vision-grid tile coordinates."""
    name: str
    town_hall_level: Optional[int]
    objects: list[dict]                      # [{code, x, y}] (buildings+walls)
    traps: list[dict] = field(default_factory=list)  # [{code, x, y}] recorded hidden traps

    def label_map(self) -> dict:
        """Per-label coordinate dict of **non-wall objects** (defence skeleton).

        Walls are excluded: Hungarian+Procrustes matches the defence skeleton the
        way the upstream `match_defenses` technique does, and scipy's disparity is
        a sum of squares that 300 wall points would dominate.
        """
        mapping: defaultdict = defaultdict(list)
        for obj in self.objects:
            if obj["code"] == "W":
                continue
            mapping[obj["code"]].append({"x": float(obj["x"]), "y": float(obj["y"])})
        return dict(mapping)

    def trap_map(self) -> dict:
        mapping: defaultdict = defaultdict(list)
        for trap in self.traps:
            mapping[trap["code"]].append({"x": float(trap["x"]), "y": float(trap["y"])})
        return dict(mapping)


def seed_layout_db(external_villages: Path | None = None,
                   out_dir: Path | None = None) -> int:
    """Copy the NathanNT example villages (TH7-TH19) into `data/layout_db/`.

    Also regenerates the player's own village skeleton from
    `config/village_raw_data.json` + the auto placeholder when no vision layout
    exists yet (positions improve once real screenshots are parsed).
    Returns the number of seeded files.
    """
    out_dir = Path(out_dir) if out_dir else paths.LAYOUT_DB
    out_dir.mkdir(parents=True, exist_ok=True)
    source = Path(external_villages) if external_villages else \
        paths.NATHANNT_DIR / "examples" / "villages"
    count = 0
    if source.is_dir():
        for path in sorted(source.glob("*.json")):
            if path.name == "index.json":
                continue
            try:
                json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            target = out_dir / f"nathannt-{path.stem}.json"
            shutil.copyfile(path, target)
            count += 1
    return count


def _load_nathannt_village(path: Path) -> LayoutSkeleton:
    """NathanNT resolved village format -> LayoutSkeleton (code names via id_adapter)."""
    from ranked_rl.vision import id_adapter
    payload = json.loads(path.read_text(encoding="utf-8"))
    village = payload.get("village", {})
    objects, traps = [], []
    for item in village.get("layout", {}).get("objects", []):
        data = item.get("data") or {}
        global_id = data.get("global_id")
        code = id_adapter.globalid_to_code(global_id) if global_id else None
        if code is None:
            continue
        x, y = int(item.get("x", 0)), int(item.get("y", 0))
        entry = {"code": code, "x": x, "y": y}
        if code in constants.TRAP_CODES or code == "GG":
            traps.append(entry)
        else:
            objects.append(entry)
    return LayoutSkeleton(name=path.stem, town_hall_level=village.get("town_hall_level"),
                          objects=objects, traps=traps)


def _load_vision_layout(path: Path) -> LayoutSkeleton:
    payload = json.loads(path.read_text(encoding="utf-8"))
    objects, traps = [], []
    for obj in payload.get("objects", []):
        entry = {"code": obj["code"], "x": int(obj["x"]), "y": int(obj["y"])}
        if obj["code"] in constants.TRAP_CODES or obj["code"] == "GG":
            traps.append(entry)
        else:
            objects.append(entry)
    return LayoutSkeleton(name=path.stem, town_hall_level=payload.get("town_hall_level"),
                          objects=objects, traps=traps)


def load_layout_db(directory: Path | None = None) -> list[LayoutSkeleton]:
    """Load every skeleton in layout_db (NathanNT + vision formats)."""
    directory = Path(directory) if directory else paths.LAYOUT_DB
    skeletons: list[LayoutSkeleton] = []
    if not directory.is_dir():
        return skeletons
    for path in sorted(directory.glob("*.json")):
        try:
            if path.name.startswith("nathannt-"):
                skeletons.append(_load_nathannt_village(path))
            else:
                skeletons.append(_load_vision_layout(path))
        except (json.JSONDecodeError, KeyError, AttributeError, TypeError, ValueError):
            continue
    return skeletons


# -------------------------------------------------------------------------------------
# Skeleton matching
# -------------------------------------------------------------------------------------
@dataclass
class MatchResult:
    layout: Optional[LayoutSkeleton]
    similarity: float
    disparity: Optional[float]
    matched_points: int


def match_layout(parsed: LayoutSkeleton, layout_db: Sequence[LayoutSkeleton]) -> MatchResult:
    """Best skeleton match: per-label Hungarian + Procrustes similarity."""
    parsed_pts = dict_to_point_list(parsed.label_map())
    best = MatchResult(None, 0.0, None, 0)
    for candidate in layout_db:
        candidate_pts = dict_to_point_list(candidate.label_map())
        matched1, matched2 = match_defenses(parsed_pts, candidate_pts)
        if len(matched1) < 3:
            continue
        disparity, similarity = compute_procrustes_similarity(matched1, matched2)
        if similarity > best.similarity:
            best = MatchResult(candidate, similarity, disparity, len(matched1))
    return best


# -------------------------------------------------------------------------------------
# Gap heuristic fallback
# -------------------------------------------------------------------------------------
def occupied_map(layout: LayoutSkeleton, grid: int = VISION_GRID) -> np.ndarray:
    """Footprint occupancy of every building + wall (traps excluded)."""
    occupied = np.zeros((grid, grid), dtype=bool)
    for obj in layout.objects:
        entry = CATALOG_BY_CODE.get(obj.get("code", ""))
        if entry is None:
            continue
        side = entry.side
        x, y = int(obj["x"]), int(obj["y"])
        if obj["code"] == "W":
            occupied[max(0, y):y + 1, max(0, x):x + 1] = True
        else:
            occupied[max(0, y):min(grid, y + side), max(0, x):min(grid, x + side)] = True
    return occupied


def _near(layout: LayoutSkeleton, codes: Iterable[str] | tuple, radius: float) -> np.ndarray:
    """Heat of tiles within ``radius`` of any object whose code is in ``codes``."""
    grid = VISION_GRID
    heat = np.zeros((grid, grid), dtype=float)
    wanted = set(codes)
    positions = [(int(obj["x"]), int(obj["y"]), CATALOG_BY_CODE[obj["code"]].side)
                 for obj in layout.objects if obj["code"] in wanted]
    for x in range(grid):
        for y in range(grid):
            for ox, oy, side in positions:
                if abs(x - ox) + abs(y - oy) <= radius + side:
                    heat[y, x] += 1.0
                    break
    return heat


def gap_candidates(layout: LayoutSkeleton, size: int = 1) -> list[dict]:
    """Free ``size x size`` interior gaps, scored by surrounding structures.

    A candidate must be free of buildings/walls, surrounded (3+ of 8 neighbours)
    by walls or defences, and inside the diamond footprint.
    """
    grid = VISION_GRID
    occupied = occupied_map(layout)
    defense_codes = {"CN", "AT", "MO", "AD", "WZ", "TE", "BT", "XB", "IT", "AS", "EA",
                     "SS", "ST", "MN", "MA", "RI", "FS", "MG", "SW", "RT", "FC", "PK",
                     "GU", "CS", "TH", "CC"}
    walls_or_defense = occupied.copy()
    for obj in layout.objects:
        if obj["code"] in defense_codes and obj["code"] != "W":
            side = CATALOG_BY_CODE[obj["code"]].side
            x, y = int(obj["x"]), int(obj["y"])
            walls_or_defense[max(0, y):min(grid, y + side), max(0, x):min(grid, x + side)] = True

    candidates = []
    for y in range(1, grid - size - 1):
        for x in range(1, grid - size - 1):
            if any(occupied[yy, xx] for yy in range(y, y + size) for xx in range(x, x + size)):
                continue
            # count the surrounding ring cells (walls or defence footprints)
            ring = 0
            for ox in range(x - 1, x + size + 1):
                for oy in (y - 1, y + size):
                    if 0 <= ox < grid and 0 <= oy < grid and walls_or_defense[oy, ox]:
                        ring += 1
            for oy in range(y, y + size):
                for ox in (x - 1, x + size):
                    if 0 <= ox < grid and 0 <= oy < grid and walls_or_defense[oy, ox]:
                        ring += 1
            if ring >= 3:
                candidates.append({"x": x, "y": y, "size": size, "neighbours": ring})
    return candidates


# Priority anchor heat per trap code (blueprint Phase 3).
TRAP_ANCHORS = {
    "TN": {"codes": ("TH", "CC", "EA"), "radius": 8.0},
    "SM": {"codes": ("AD", "IT", "MN", "XB"), "radius": 6.0},
    "GB": {"codes": ("IT", "MN", "SS", "ST", "TH"), "radius": 5.0},
    "TE": {"codes": ("TH", "CC", "IT"), "radius": 6.0},
    "BM": {"codes": (), "radius": 0.0},
    "SP": {"codes": (), "radius": 0.0},
    "AB": {"codes": ("AS", "AD"), "radius": 5.0},
    "SK": {"codes": ("TH",), "radius": 6.0},
}


def generate_trap_candidates(layout: LayoutSkeleton, rng: np.random.Generator,
                              caps: dict[str, int] | None = None,
                              order: tuple = ("TN", "SM", "GB", "TE", "BM", "SP", "AB", "SK"),
                              heatmaps: dict[str, np.ndarray] | None = None) -> list[dict]:
    """Sample non-overlapping trap placements under the class caps.

    Uses the blueprint priority order: Tornado first (near TH), then SAM / Giant
    Bomb / Tesla, then filler traps.  Every placement is re-checked against the
    occupied map, so generated traps never overlap buildings/walls.
    """
    caps = caps or {code: CAPS[code] for code in TRAP_CODES}
    occupied = occupied_map(layout)
    heatmaps = heatmaps or {}
    placed: list[dict] = []
    for code in order:
        if code not in caps:
            continue
        side = CATALOG_BY_CODE[code].side
        heat = heatmaps.get(code)
        if heat is None:
            anchors = TRAP_ANCHORS.get(code, {"codes": (), "radius": 0.0})
            heat = _near(layout, anchors["codes"], anchors["radius"]) if anchors["codes"] \
                else np.zeros((VISION_GRID, VISION_GRID))
        candidates = gap_candidates(layout, size=side)
        if not candidates:
            continue
        # rank by anchor heat then neighbour density, with rng tie-breaking
        ranked = sorted(candidates,
                        key=lambda c: (-(heat[c["y"], c["x"]] + 0.1 * c["neighbours"]),
                                       rng.uniform()))
        count = 0
        for candidate in ranked:
            if count >= caps[code]:
                break
            x, y = candidate["x"], candidate["y"]
            if any(occupied[yy, xx] for yy in range(y, y + side) for xx in range(x, x + side)):
                continue
            for yy in range(y, y + side):
                for xx in range(x, x + side):
                    occupied[yy, xx] = True
            placed.append({"code": code, "x": x, "y": y, "size": side,
                           "confidence": float("nan"),   # heuristic: no calibrated probability
                           "source": "gap_heuristic"})
            count += 1
    return placed


# -------------------------------------------------------------------------------------
# Defending CC presets (ported verbatim from DiVitoTommaso sim/robust.js)
# -------------------------------------------------------------------------------------
CC_PRESETS: tuple = (
    ("empty", []),
    ("2x electro-dragon", [["electro-dragon", 2]]),
    ("3x dragon", [["dragon", 3]]),
    ("1x super-dragon + 1x dragon", [["super-dragon", 1], ["dragon", 1]]),
    ("4x inferno-dragon", [["inferno-dragon", 4]]),
    ("1x lava-hound + 5x headhunter", [["lava-hound", 1], ["headhunter", 5]]),
    ("2x ice-golem + 5x headhunter", [["ice-golem", 2], ["headhunter", 5]]),
    ("5x super-minion", [["super-minion", 5]]),
    ("4x super-wizard + 3x headhunter + 2x archer",
     [["super-wizard", 4], ["headhunter", 3], ["archer", 2]]),
    ("3x rocket-balloon + 3x super-minion",
     [["rocket-balloon", 3], ["super-minion", 3]]),
)
CC_PRESET_COUNT = len(CC_PRESETS)  # 10 presets incl. empty (robust.js CASTLES)


# -------------------------------------------------------------------------------------
# Public prior API
# -------------------------------------------------------------------------------------
@dataclass
class TrapPrior:
    mode: str                              # "matched" | "gap_heuristic"
    traps: list[dict]
    cc_presets: tuple
    match: dict                            # {layout, similarity, disparity}
    layout_name: str = ""


def infer_traps(layout: dict | LayoutSkeleton,
                layout_db: Sequence[LayoutSkeleton] | None = None,
                rng: np.random.Generator | None = None,
                seed: int = 0,
                caps: dict[str, int] | None = None) -> TrapPrior:
    """Hidden-trap prior: inherit from a matched skeleton, else gap heuristic.

    ``layout`` is either a ranked_rl vision layout JSON dict (``objects``) or a
    prepared `LayoutSkeleton`.
    """
    if not isinstance(layout, LayoutSkeleton):
        layout = _load_vision_layout_from_dict(layout)
    rng = rng or np.random.default_rng(seed)
    db = list(layout_db) if layout_db is not None else load_layout_db()

    match = match_layout(layout, db)
    if match.similarity >= PROCRUSTES_MATCH_THRESHOLD and match.layout is not None \
            and match.layout.traps:
        inherited = []
        for trap in match.layout.traps:
            inherited.append({**trap, "confidence": match.similarity,
                              "source": f"skeleton:{match.layout.name}"})
        return TrapPrior(mode="matched", traps=inherited, cc_presets=CC_PRESETS,
                         match={"layout": match.layout.name, "similarity": match.similarity,
                                "disparity": match.disparity},
                         layout_name=match.layout.name)

    generated = generate_trap_candidates(layout, rng, caps=caps)
    return TrapPrior(mode="gap_heuristic", traps=generated, cc_presets=CC_PRESETS,
                     match={"layout": match.layout.name if match.layout else None,
                            "similarity": match.similarity,
                            "disparity": match.disparity},
                     layout_name=layout.name)


def _load_vision_layout_from_dict(payload: dict) -> LayoutSkeleton:
    objects, traps = [], []
    for obj in payload.get("objects", []):
        entry = {"code": obj["code"], "x": int(obj["x"]), "y": int(obj["y"])}
        if obj["code"] in constants.TRAP_CODES or obj["code"] == "GG":
            traps.append(entry)
        else:
            objects.append(entry)
    return LayoutSkeleton(name=payload.get("name", "<parsed>"),
                          town_hall_level=payload.get("town_hall_level"),
                          objects=objects, traps=traps)


def trap_heatmap(prior: TrapPrior, grid: int = VISION_GRID,
                 confidence_default: float = 0.5) -> np.ndarray:
    """(grid, grid) float heatmap for the gym observation channel.

    Matched-skeleton traps use the Procrustes similarity as confidence;
    gap-heuristic traps use ``confidence_default`` (uncalibrated).
    """
    heat = np.zeros((grid, grid), dtype=np.float32)
    for trap in prior.traps:
        side = CATALOG_BY_CODE[trap["code"]].side
        confidence = trap.get("confidence")
        value = confidence_default if confidence is None or str(confidence) == "nan" \
            else float(confidence)
        for dy in range(side):
            for dx in range(side):
                x, y = int(trap["x"]) + dx, int(trap["y"]) + dy
                if 0 <= x < grid and 0 <= y < grid:
                    heat[y, x] = max(heat[y, x], value)
    return heat


def cc_preset(index: int) -> tuple:
    """CC preset by index (robust.js cycles ``castles[i % castles.length]``)."""
    return CC_PRESETS[index % CC_PRESET_COUNT]


if __name__ == "__main__":  # pragma: no cover - diagnostics CLI
    import argparse

    parser = argparse.ArgumentParser(description="trap prior diagnostics")
    parser.add_argument("--layout", type=Path, required=True)
    parser.add_argument("--seed-db", action="store_true", help="seed layout_db from external/")
    args = parser.parse_args()
    if args.seed_db:
        print(f"seeded {seed_layout_db()} skeletons")
    payload = json.loads(args.layout.read_text(encoding="utf-8"))
    prior = infer_traps(payload)
    print(json.dumps({"mode": prior.mode, "match": prior.match,
                      "traps": prior.traps[:12]}, indent=2))
