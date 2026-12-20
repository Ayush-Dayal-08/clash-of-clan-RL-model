#!/usr/bin/env python3
"""Phase 1: `config/village_raw_data.json` -> NathanNT replay defender document.

The player's exported village JSON carries **inventory + levels only** (entries like
``{"data": 1000001, "lvl": 17, "weapon": 1}`` have no tile coordinates), so this
adapter merges three real sources into one defender document in the
``examples/reference-19.32.4/attack.json`` schema:

  1. **inventory/levels** — always from `config/village_raw_data.json`;
  2. **positions** — from a layout JSON (``--layout``): either a `vision/parse_base.py`
     result (``objects: [{code, x, y}, ...]``) or a NathanNT village layout
     (``objects: [{kind, data:{global_id,...}, x, y}, ...]``);
     without positions the run is **BLOCKED** unless ``--auto-place`` is requested
     (deterministic packing used only for structural/schema tests, marked as such);
  3. **native level indices** — the raw ``lvl`` is the 1-based display level;
     NathanNT native indices are 0-based (verified in NathanNT README: TH19 Archer
     Town Hall uses ``"lvl": 18``; a qualifying Lab lvl 17 uses index ``16``), so the
     conversion is ``native = display - 1``.

Fields with no verified native encoding (e.g. the TH17 ``weapon`` level, ``gear_up``,
``helper_cooldown``) are preserved in a sidecar ``raw_preserved`` block instead of
being guessed into the native doc; their exact wiring is confirmed at gate G0.

Usage (repo root)::

    python ranked_rl/data/village_raw_adapter.py                      # BLOCKED (no positions)
    python ranked_rl/data/village_raw_adapter.py --auto-place         # structural test doc
    python ranked_rl/data/village_raw_adapter.py --layout layout.json --out defender.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import deque
from pathlib import Path

import jsonschema

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402

# --- instance id ranges (unique per document; native loader contract is uniqueness) --
BUILDING_ID_BASE = 500_000_000        # matches the NathanNT reference attack.json first id
TRAP_ID_BASE = 505_000_000
OBSTACLE_ID_BASE = 506_000_000
DECO_ID_BASE = 507_000_000
HELPER_ID_BASE = 508_000_000

TH19_ARCHER_VARIANT_ID = 119_000_001  # NathanNT tools/clash-replay/README.md (TH19 Archer TH)

# Distilled from examples/reference-19.32.4/attack.json (level.buildings/traps rows).
DEFENDER_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["position_source", "level"],
    "properties": {
        "position_source": {"enum": ["layout_json", "auto_placeholder"]},
        "level": {
            "type": "object",
            "required": ["wave_num", "active_layout", "buildings", "traps", "obstacles", "decos",
                         "heroFlags", "vobjs"],
            "properties": {
                "wave_num": {"type": "integer", "minimum": 1},
                "active_layout": {"type": "integer", "minimum": 0},
                "buildings": {"type": "array", "items": {
                    "type": "object",
                    "required": ["data", "id", "lvl", "x", "y"],
                    "properties": {"data": {"type": "integer"}, "id": {"type": "integer"},
                                   "lvl": {"type": "integer", "minimum": 0},
                                   "x": {"type": "integer", "minimum": 0, "maximum": 49},
                                   "y": {"type": "integer", "minimum": 0, "maximum": 49}}}},
                "traps": {"type": "array", "items": {
                    "type": "object", "required": ["data", "id", "lvl", "x", "y"],
                    "properties": {"data": {"type": "integer"}, "id": {"type": "integer"},
                                   "lvl": {"type": "integer", "minimum": 0},
                                   "x": {"type": "integer"}, "y": {"type": "integer"}}}},
                "obstacles": {"type": "array"},
                "decos": {"type": "array"},
                "heroFlags": {"type": "array"},
                "vobjs": {"type": "array"},
            },
        },
        "defender": {"type": "object"},
        "raw_preserved": {"type": "object"},
    },
}


class BlockedPositions(RuntimeError):
    """Raised when tile positions are required but not supplied."""


def load_raw(raw_path: Path | None = None) -> dict:
    path = Path(raw_path) if raw_path else paths.ROOT_VILLAGE_RAW
    if not path.is_file():
        raise FileNotFoundError(f"village raw data missing: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def display_to_native(display_level: int) -> int:
    """1-based display level -> 0-based native index (NathanNT README evidence)."""
    return max(0, int(display_level) - 1)


def expand_entries(rows: list[dict]) -> list[dict]:
    """Expand ``cnt`` aggregated rows (traps arrive as ``{"data":..., "cnt": 6}``)."""
    expanded: list[dict] = []
    for row in rows:
        count = int(row.get("cnt", 1) or 1)
        expanded.extend({**row, "cnt": 1} for _ in range(count))
    return expanded


# -------------------------------------------------------------------------------------
# Position sources
# -------------------------------------------------------------------------------------
def _code_to_globalid(code: str) -> int | None:
    from ranked_rl.vision import id_adapter  # lazy: vision subpackage pulls catalog only
    return id_adapter.resolve_global_id(code)


def positions_from_layout(layout_path: Path) -> dict[int, deque]:
    """Parse a layout JSON into ``{global_id: deque[(x, y), ...]}`` (native coords).

    Accepts both ranked_rl vision format (``objects: [{code, x, y}]``) and the
    NathanNT village layout format (``objects: [{kind, data: {global_id}, x, y}]``).
    Vision-grid tiles get the +3 border offset; native layout coords pass through.
    Multiple instances of one building type queue positions in file order.
    """
    layout = json.loads(Path(layout_path).read_text(encoding="utf-8"))
    objects = layout.get("objects", layout if isinstance(layout, list) else [])
    placements: dict[tuple[int, int], tuple[int, int]] = {}
    for item in objects:
        x, y = item.get("x"), item.get("y")
        if x is None or y is None:
            continue
        data = item.get("data")
        global_id = None
        if isinstance(data, dict):
            global_id = data.get("global_id")
            native = True  # NathanNT layouts are already in native diamond coords
        elif isinstance(data, int):
            global_id = data
            native = False
        elif item.get("code"):
            global_id = _code_to_globalid(item["code"])
            native = False
        if global_id is None:
            continue
        if not native:
            x, y = constants.grid_to_native_tile(int(x), int(y))
        placements.setdefault(int(global_id), deque()).append((int(x), int(y)))
    return placements


def positions_auto_placeholder(raw: dict, size_by_id: dict[int, int]) -> dict[int, deque]:
    """Deterministic first-fit packing inside the 44x44 diamond (structural tests ONLY).

    Not a real base layout: every inventory instance (buildings then traps, after
    ``cnt`` expansion) is placed on a 44x44 occupancy grid by first-fit scan,
    then offset to native 50x50 coords.  Each instance gets its own position, so
    duplicate building types (294 walls sharing one GlobalID) do not collapse.
    """
    occupied = [[False] * constants.VISION_GRID for _ in range(constants.VISION_GRID)]
    placements: dict[int, deque] = {}

    def first_fit(side: int) -> tuple[int, int] | None:
        for y in range(constants.VISION_GRID - side + 1):
            for x in range(constants.VISION_GRID - side + 1):
                if all(not occupied[yy][xx]
                       for yy in range(y, y + side) for xx in range(x, x + side)):
                    for yy in range(y, y + side):
                        for xx in range(x, x + side):
                            occupied[yy][xx] = True
                    return x, y
        return None

    def pack(section: str, default_side: int) -> None:
        for row in sorted(raw.get(section, []), key=lambda b: b.get("data", 0)):
            for _ in range(int(row.get("cnt", 1) or 1)):
                global_id = int(row["data"])
                side = size_by_id.get(global_id, default_side)
                position = first_fit(side)
                if position is None:
                    return  # grid full
                placements.setdefault(global_id, deque()).append(
                    constants.grid_to_native_tile(position[0], position[1]))

    pack("buildings", 2)
    pack("traps", 1)
    return placements


# -------------------------------------------------------------------------------------
# Defender document assembly
# -------------------------------------------------------------------------------------
def build_defender_document(raw: dict, positions: dict[int, deque],
                            position_source: str, size_by_id: dict[int, int] | None = None) -> dict:
    """Assemble the NathanNT-schema defender document from raw data + positions.

    ``positions`` queues per-GlobalID instance positions; each expanded inventory
    row (after ``cnt`` expansion) consumes the next position of its type.
    """
    size_by_id = size_by_id or {}
    preserved: dict[str, dict] = {}
    buildings: list[dict] = []
    next_id = BUILDING_ID_BASE

    for row in expand_entries(raw.get("buildings", [])):
        global_id = int(row["data"])
        queue = positions.get(global_id)
        if not queue:
            continue  # inventory row without placement: recorded in inventory_summary
        position = queue.popleft()
        extras = {k: v for k, v in row.items()
                  if k not in {"data", "lvl", "cnt", "x", "y"} and k != "id"}
        if extras:
            preserved[str(next_id)] = {"data": global_id, **extras}
        buildings.append({"data": global_id, "id": next_id,
                          "lvl": display_to_native(row.get("lvl", 1)),
                          "x": position[0], "y": position[1]})
        next_id += 1

    traps: list[dict] = []
    next_trap = TRAP_ID_BASE
    for row in expand_entries(raw.get("traps", [])):
        global_id = int(row["data"])
        queue = positions.get(global_id)
        if not queue:
            continue
        position = queue.popleft()
        traps.append({"data": global_id, "id": next_trap,
                      "lvl": display_to_native(row.get("lvl", 1)),
                      "x": position[0], "y": position[1]})
        next_trap += 1

    helpers = [{"data": int(row["data"]), "id": HELPER_ID_BASE + index,
                "lvl": display_to_native(row.get("lvl", 1))}
               for index, row in enumerate(raw.get("helpers", []))]

    def upgrades(section: str) -> list[dict]:
        return [{"id": int(row["data"]), "cnt": display_to_native(row.get("lvl", 1))}
                for row in raw.get(section, [])]

    document = {
        "schema": "nathannt-replay-defender/1",
        "position_source": position_source,
        "notes": [
            "Levels converted display->native with display_to_native(lvl-1) per NathanNT README.",
            "raw_preserved carries fields with no verified native encoding (weapon, gear_up, "
            "helper_cooldown); confirm their wiring against the native loader at gate G0.",
            "Native ReplayPool loading of this document is gated by G0 (needs APK 19.32.4 + "
            "Bionic rootfs); structural validation below runs headlessly.",
        ],
        "level": {
            "wave_num": 1,
            "npc_maps_seen": {"bits": [0, 0, 0, 0, 0, 0, 0]},
            "unlocked_gem_layouts": 0,
            "active_layout": 0,
            "act_l2": 0,
            "layout_state": [0] * 14,
            "layout_state2": [0] * 14,
            "layout_cooldown": [0] * 14,
            "buildings": buildings,
            "obstacles": [],
            "traps": traps,
            "decos": [],
            "heroFlags": [],
            "vobjs": [],
            "respawnVars": {"secondsFromLastRespawn": 0, "respawnSeed": 112,
                            "obstacleClearCounter": 0, "time_to_gembox_drop": 604800,
                            "time_in_gembox_period": 0},
            "units": {"unit_prod": {}},
            "spells": {"unit_prod": {}},
            "siege_machines": {"unit_prod": {}},
            "buildings2": [], "obstacles2": [], "traps2": [], "decos2": [],
            "heroFlags2": [], "vobjs2": [],
            "v2rs": 0, "v2rseed": 112, "v2ccounter": 0, "tgsec": 0, "tgseed": 0,
            "cooldowns": [],
        },
        "defender": {
            "name": "defender",
            "units": [{"id": int(row["data"]), "cnt": 1} for row in raw.get("units", [])],
            "unit_upgrades": upgrades("units"),
            "spells": [{"id": int(row["data"]), "cnt": 1} for row in raw.get("spells", [])],
            "spell_upgrades": upgrades("spells"),
            "hero_upgrade": upgrades("heroes"),
            "pets": [{"id": int(row["data"]), "cnt": 1} for row in raw.get("pets", [])],
            "pet_upgrades": upgrades("pets"),
            "character_item_claimed": [int(row["data"]) for row in raw.get("equipment", [])],
            "character_item_upgrades": upgrades("equipment"),
            "helpers": helpers,
        },
        "raw_preserved": preserved,
    }

    # TH19 Archer Town Hall variant (per-layout dict, NathanNT README) when requested
    # via raw building_variants or an explicit flag at call time.
    variants = raw.get("building_variants", [])
    if variants:
        for variant in variants:
            if isinstance(variant, dict) and variant.get("data") == 1_000_001:
                for building in document["level"]["buildings"]:
                    if building["data"] == 1_000_001:
                        building["building_variant"] = {"0": TH19_ARCHER_VARIANT_ID}
    return document


def validate(document: dict) -> None:
    jsonschema.validate(instance=document, schema=DEFENDER_SCHEMA)


def default_size_map() -> dict[int, int]:
    """GlobalID -> catalog footprint side (via id_adapter reverse lookup)."""
    from ranked_rl.vision import id_adapter  # lazy import: no cycle (vision doesn't import data)
    sizes: dict[int, int] = {}
    for record in id_adapter.resolve_all().values():
        if record["global_id"] is not None:
            sizes[record["global_id"]] = constants.CATALOG_BY_CODE[record["code"]].side
    return sizes


def convert(raw_path: Path | None = None, layout_path: Path | None = None,
            auto_place: bool = False, size_by_id: dict[int, int] | None = None) -> dict:
    """Full conversion with position resolution and validation."""
    raw = load_raw(raw_path)
    size_by_id = size_by_id if size_by_id is not None else default_size_map()
    if layout_path is not None:
        positions = positions_from_layout(layout_path)
        source = "layout_json"
    elif auto_place:
        positions = positions_auto_placeholder(raw, size_by_id or {})
        source = "auto_placeholder"
    else:
        missing = len(raw.get("buildings", []))
        raise BlockedPositions(
            f"BLOCKED: {missing} inventory rows need tile positions. Provide --layout "
            "(vision/parse_base.py output or NathanNT village layout) or use --auto-place "
            "for a structural placeholder used by schema tests only.")
    document = build_defender_document(raw, positions, source)
    validate(document)
    return document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=None, help="defaults to config/village_raw_data.json")
    parser.add_argument("--layout", type=Path, help="layout JSON with positions")
    parser.add_argument("--auto-place", action="store_true",
                        help="deterministic placeholder packing (structural tests only)")
    parser.add_argument("--out", type=Path, default=paths.DATA / "defender_doc.json")
    args = parser.parse_args(argv)

    try:
        document = convert(args.raw, args.layout, args.auto_place)
    except BlockedPositions as error:
        print(error, file=sys.stderr)
        return 3
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    stats = {"buildings": len(document["level"]["buildings"]),
             "traps": len(document["level"]["traps"]),
             "position_source": document["position_source"]}
    print(json.dumps({"status": "OK", "out": str(args.out), **stats}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
