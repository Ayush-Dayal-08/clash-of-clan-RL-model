"""Phase 2: `id_adapter.py` — DiVitoTommaso's 55 Italian detector codes -> canonical
English -> official Supercell GlobalID.

Resolution rules (blueprint §7: *never guess a GlobalID*):
  1. ``ranked_rl/data/game_database/`` (APK 19.32.4 tables via ``data/sync_apk_db.py``)
     — the only authoritative source, matched by canonical name;
  2. blueprint-verified GlobalIDs (24 IDs listed in
     ``docs/RANKED_RL_AI_MASTER_BLUEPRINT.md`` §7, sanity-asserted in the tests);
  3. the existing root ``coc_game_data.json`` (199-entity repo DB), matched by
     canonical name — repo data, loaded programmatically, never hardcoded;
  4. anything else stays ``None`` with an explicit ``UNRESOLVED`` marker and a BLOCKED
     note pointing at the APK sync step.

Every resolution is tagged with its source so downstream tools can distinguish
``verified`` from ``inferred`` IDs.
"""

from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.constants import CATALOG_BY_CODE  # noqa: E402

# Blueprint-verified GlobalIDs (docs/RANKED_RL_AI_MASTER_BLUEPRINT.md §7 table).
BLUEPRINT_VERIFIED: Dict[str, int] = {
    "TH": 1_000_001,   # Town Hall
    "CC": 1_000_014,   # Clan Castle
    "XB": 1_000_021,   # X-Bow
    "IT": 1_000_027,   # Inferno Tower
    "AS": 1_000_028,   # Air Sweeper
    "EA": 1_000_031,   # Eagle Artillery
    "SS": 1_000_067,   # Scattershot
    "ST": 1_000_072,   # Spell Tower
    "FS": 1_000_089,   # Firespitter
    "MG": 1_000_079,   # Multi-Gear Tower
    "CS": 1_000_097,   # Crafted Defense (verified in local raw data)
    "BK": 1_000_006,   # Barracks
    "DB": 1_000_026,   # Dark Barracks
    "LB": 1_000_007,   # Laboratory
    "SF": 1_000_020,   # Spell Factory
    "DF": 1_000_029,   # Dark Spell Factory
    "WS": 1_000_059,   # Siege Workshop
    "PH": 1_000_068,   # Pet House
    "BS": 1_000_070,   # Blacksmith
    "HH": 1_000_071,   # Hero Hall
    "HB": 94_000_000,  # Hero Banner
    "BH": 1_000_015,   # Builder's Hut
    "SK": 12_000_008,  # Skeleton Trap
    "GU": 1_000_105,   # Guardian Shrine
}

# Canonical-name aliases for the root coc_game_data.json name column.
CANONICAL_ALIASES = {
    "Siege Workshop": "Workshop",       # coc_game_data name is "Workshop" (1000059)
}

RESOLUTION_BLOCKED_NOTE = (
    "UNRESOLVED until the APK 19.32.4 game database is synced "
    "(python ranked_rl/data/sync_apk_db.py --apk ...). No guessed GlobalIDs.")


# -------------------------------------------------------------------------------------
# Source loaders (all programmatic; nothing hardcoded beyond the blueprint table)
# -------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _root_db_names() -> Dict[str, int]:
    """Canonical-name -> GlobalID map from the existing root ``coc_game_data.json``."""
    mapping: Dict[str, int] = {}
    if not paths.ROOT_COC_GAME_DATA.is_file():
        return mapping
    db = json.loads(paths.ROOT_COC_GAME_DATA.read_text(encoding="utf-8"))
    for key, entry in db.get("by_name", {}).items():
        data_id = entry.get("dataId")
        if isinstance(data_id, int):
            # by_name keys are lowercase ("wall", "town hall"); match canonically.
            mapping.setdefault(key.strip().lower(), data_id)
    return mapping


@lru_cache(maxsize=1)
def _apk_db_names() -> Dict[str, int]:
    """Canonical-name -> GlobalID map from the APK-derived game database."""
    mapping: Dict[str, int] = {}
    for folder in ("buildings", "traps"):
        directory = paths.GAME_DATABASE / folder
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.json")):
            try:
                entity = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            global_id = entity.get("identity", {}).get("global_id")
            name = entity.get("identity", {}).get("name")
            if isinstance(global_id, int) and isinstance(name, str):
                mapping.setdefault(name, global_id)
    return mapping


def apk_database_available() -> bool:
    return bool(_apk_db_names())


# -------------------------------------------------------------------------------------
# Public API
# -------------------------------------------------------------------------------------
def resolve_global_id(code: str) -> Optional[int]:
    """Resolve one detector code (e.g. ``"TH"``) to a verified Supercell GlobalID.

    Returns ``None`` when unresolvable -- callers must treat that as BLOCKED and
    never invent a value.
    """
    return resolution(code)["global_id"]


def resolution(code: str) -> dict:
    """Full resolution record for one code: ``{code, canonical, global_id, source}``."""
    entry = CATALOG_BY_CODE.get(code)
    if entry is None:
        raise KeyError(f"unknown detector code: {code!r} (not in the 55-class taxonomy)")
    canonical = CANONICAL_ALIASES.get(entry.canonical, entry.canonical)

    # 1. APK-derived game database (authoritative).
    apk_names = _apk_db_names()
    if canonical in apk_names:
        return {"code": code, "canonical": entry.canonical, "italian": entry.italian,
                "global_id": apk_names[canonical], "source": "game_database"}
    # 2. Blueprint-verified IDs.
    if code in BLUEPRINT_VERIFIED:
        return {"code": code, "canonical": entry.canonical, "italian": entry.italian,
                "global_id": BLUEPRINT_VERIFIED[code], "source": "blueprint_verified"}
    # 3. Existing root coc_game_data.json (repo data, loaded programmatically).
    root_names = _root_db_names()
    root_key = canonical.strip().lower()
    if root_key in root_names:
        return {"code": code, "canonical": entry.canonical, "italian": entry.italian,
                "global_id": root_names[root_key], "source": "coc_game_data"}
    # 4. Unresolvable -> None (BLOCKED).
    return {"code": code, "canonical": entry.canonical, "italian": entry.italian,
            "global_id": None, "source": "UNRESOLVED",
            "blocked": RESOLUTION_BLOCKED_NOTE}


def resolve_all() -> Dict[str, dict]:
    """Resolution records for all 55 codes."""
    return {entry.code: resolution(entry.code) for entry in constants.CATALOG}


def unresolved_codes() -> list[str]:
    return sorted(code for code, record in resolve_all().items()
                  if record["global_id"] is None)


def unresolved_report() -> str:
    codes = unresolved_codes()
    if not codes:
        return "All 55 classes resolved (APK game database present)."
    names = ", ".join(f"{code} ({CATALOG_BY_CODE[code].canonical})" for code in codes)
    return f"{len(codes)}/55 UNRESOLVED: {names}. {RESOLUTION_BLOCKED_NOTE}"


def globalid_to_code(global_id: int) -> Optional[str]:
    """Reverse lookup: official GlobalID -> detector code (None when unknown)."""
    for code, record in resolve_all().items():
        if record["global_id"] == global_id:
            return code
    return None


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Resolve the 55-class taxonomy.")
    parser.add_argument("--code", help="resolve a single code, e.g. TH")
    parser.add_argument("--all", action="store_true", help="print the full table")
    args = parser.parse_args(argv)
    if args.code:
        print(json.dumps(resolution(args.code), indent=2))
        return 0
    table = resolve_all()
    for code in sorted(table):
        record = table[code]
        gid = record["global_id"]
        print(f"{code:>3}  {record['canonical']:<22} "
              f"{'=' + str(gid) if gid is not None else 'UNRESOLVED':<14} {record['source']}")
    print()
    print(unresolved_report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
