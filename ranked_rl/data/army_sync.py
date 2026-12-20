#!/usr/bin/env python3
"""Phase 1: army sync — CopyArmy link decoding + optional live player level fetch.

The CopyArmy decoder is a faithful port of `NathanNT/clash-battle-engine`
`tools/village-viewer/armies.py::import_army_link`:
  * only ``https://link.clashofclans.com/?action=CopyArmy&army=<encoded>`` is valid;
  * the army section must match ``u([0-9]{1,3}x[0-9]{1,5}(-...)*)`` (count x data-index);
  * unit GlobalID = ``4_000_000 + data_index``;
  * non-camp sections (spells/heroes rendered as extra letters) set ``hasExtras``;
  * without the APK game database, names resolve to ``None`` and are reported as
    ``BLOCKED`` instead of being guessed.

Live level sync (optional) goes through the Supercell REST API wrapper
(``coc.py`` / ``clashy.py``) when ``COC_API_TOKEN`` and ``COC_PLAYER_TAG`` are set;
it only *reads* the player's own Hero/Troop/Spell/Siege/Pet/Equipment levels.
Never commit the token.

Usage (repo root)::

    python ranked_rl/data/army_sync.py --link "https://link.clashofclans.com/?action=CopyArmy&army=u8x110-..."
    python ranked_rl/data/army_sync.py --levels-from-raw       # use config/village_raw_data.json
    python ranked_rl/data/army_sync.py --live                  # needs coc.py + COC_API_TOKEN
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import paths  # noqa: E402
from ranked_rl.constants import MAX_UNITS  # noqa: E402

TROOP_BASE = 4_000_000
TROOP_SECTION = re.compile(r"u([0-9]{1,3}x[0-9]{1,5}(?:-[0-9]{1,3}x[0-9]{1,5})*)(?=[a-z]|$)")
CAMP_BUILDINGS = {"Barracks", "Dark Barracks"}


class ArmyLinkError(ValueError):
    """Invalid CopyArmy link."""


# -------------------------------------------------------------------------------------
# game database access (names resolve only when the APK tables exist)
# -------------------------------------------------------------------------------------
@lru_cache(maxsize=1024)
def troop_info(source_id: int) -> dict | None:
    """Look one troop up in the APK-derived database: name, max level, is-camp.

    Returns ``None`` when the game database is absent (BLOCKED, never guessed) or
    the ID is unknown there.
    """
    troops_dir = paths.GAME_DATABASE / "troops"
    if not troops_dir.is_dir():
        return None
    matches = sorted(troops_dir.glob(f"{source_id}-*.json"))
    if len(matches) != 1:
        return None
    try:
        entity = json.loads(matches[0].read_text(encoding="utf-8"))
        first = entity["rows"][0]["raw_fields"]
        housing = first.get("HousingSpace", "")
        is_camp = (first.get("VillageType", "") in ("", "0")
                   and first.get("ProductionBuilding", "") in CAMP_BUILDINGS
                   and housing.isdecimal() and int(housing) > 0
                   and first.get("DisableProduction", "") != "TRUE")
        return {"name": entity["identity"]["name"], "max_level": len(entity["rows"]),
                "is_camp_troop": is_camp}
    except (KeyError, IndexError, ValueError):
        return None


def database_available() -> bool:
    return (paths.GAME_DATABASE / "troops").is_dir()


# -------------------------------------------------------------------------------------
# CopyArmy link decoding (port of NathanNT armies.import_army_link)
# -------------------------------------------------------------------------------------
def import_army_link(value: str) -> dict:
    """Decode an official CopyArmy link into a normalized composition.

    Returns ``{"composition": {format_version, units}, "lead", "hasExtras", "names"}``.
    ``names`` is ``None`` per unit while the APK database is missing (BLOCKED).
    """
    if not isinstance(value, str) or len(value) > 4096:
        raise ArmyLinkError("army_link_invalid")
    try:
        url = urlsplit(value.strip())
        query = parse_qs(url.query, max_num_fields=16)
    except ValueError as error:
        raise ArmyLinkError("army_link_invalid") from error
    sections = query.get("army", [])
    if (url.scheme != "https" or url.netloc != "link.clashofclans.com"
            or query.get("action") != ["CopyArmy"] or len(sections) != 1):
        raise ArmyLinkError("army_link_invalid")
    encoded = sections[0]
    matches = list(TROOP_SECTION.finditer(encoded))
    if not re.fullmatch(r"[a-z0-9_-]+", encoded) or len(matches) != 1:
        raise ArmyLinkError("army_link_invalid")
    field = matches[0]
    troops: dict[int, tuple] = {}
    names: dict[int, str | None] = {}
    has_extras = field[0] != encoded
    for entry in field[1].split("-"):
        count, data_index = map(int, entry.split("x"))
        source = TROOP_BASE + data_index
        info = troop_info(source)
        if not count:
            raise ArmyLinkError(f"army_link_unknown_unit (index {data_index})")
        if info is None:
            # Without the APK database we still validate the structure and the ID,
            # but we never invent a name or a level cap.
            names[source] = None
            has_extras = has_extras or not database_available()
            troops[source] = ("?", 1, count)
            continue
        name, level, camp_troop = info["name"], info["max_level"], info["is_camp_troop"]
        if not camp_troop:
            has_extras = True
            continue
        if source in troops:
            raise ArmyLinkError("army_link_invalid")
        troops[source] = (name, level, count)
        names[source] = name
    if not troops:
        raise ArmyLinkError("army_link_no_camp")
    if sum(count for *_, count in troops.values()) > MAX_UNITS:
        raise ArmyLinkError(f"troop_count_limit (max_units={MAX_UNITS})")
    composition = {
        "format_version": 1,
        "units": [{"source_id": source, "level": min(meta[1], 1 if meta[1] < 1 else meta[1]),
                   "count": meta[2]} for source, meta in troops.items()],
    }
    lead = max(troops.values(), key=lambda unit: unit[2])[0]
    return {"composition": composition, "lead": lead, "hasExtras": has_extras,
            "names": names, "names_blocked": any(name is None for name in names.values())}


# -------------------------------------------------------------------------------------
# Player level sync
# -------------------------------------------------------------------------------------
def levels_from_raw(raw_path: Path | None = None) -> dict:
    """Extract the player's own levels from `config/village_raw_data.json` (real data).

    Returns ``{"units": {id: lvl}, "spells": {...}, "heroes": {...},
    "siege_machines": {...}, "pets": {...}, "equipment": {...}, "th_level": int}``.
    """
    path = Path(raw_path) if raw_path else paths.ROOT_VILLAGE_RAW
    if not path.is_file():
        raise FileNotFoundError(f"village raw data missing: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))

    def collect(key: str) -> dict[int, int]:
        entries: dict[int, int] = {}
        for row in raw.get(key, []):
            if isinstance(row, dict) and isinstance(row.get("data"), int):
                entries[row["data"]] = row.get("lvl", 0)
        return entries

    buildings = raw.get("buildings", [])
    th_level = max((b.get("lvl", 0) for b in buildings if b.get("data") == 1_000_001), default=0)
    return {"units": collect("units"), "spells": collect("spells"), "heroes": collect("heroes"),
            "siege_machines": collect("siege_machines"), "pets": collect("pets"),
            "equipment": collect("equipment"), "th_level": th_level}


def fetch_live_levels(player_tag: str | None = None, token: str | None = None) -> dict:
    """Optional coc.py live lookup of the player's own levels (read-only).

    Requires the ``coc`` package (``pip install coc.py``) plus a Supercell
    Developer Portal key whitelisted for the host IP.  Raises BlockedDataError with
    exact instructions when unavailable — no silent offline fallback.
    """
    import os

    class BlockedDataError(RuntimeError):
        pass

    token = token or os.environ.get("COC_API_TOKEN", "")
    tag = player_tag or os.environ.get("COC_PLAYER_TAG", "")
    if not token or not tag:
        raise BlockedDataError(
            "BLOCKED: live level sync needs COC_API_TOKEN and COC_PLAYER_TAG in "
            "ranked_rl/.env plus `pip install coc.py` (Supercell Developer Portal key, "
            "IP-whitelisted). Until then use --levels-from-raw (village_raw_data.json).")
    try:
        import coc  # noqa: PLC0415 - deliberately lazy
    except ImportError as error:
        raise BlockedDataError("BLOCKED: `pip install coc.py` first (live sync optional).") from error

    async def _pull() -> dict:
        client = coc.Client(token)
        try:
            player = await client.get_player(tag)
            return {
                "units": {int(u.id): u.level for u in player.home_troops},
                "spells": {int(s.id): s.level for s in player.home_spell_items},
                "heroes": {int(h.id): h.level for h in player.heroes},
                "siege_machines": {int(s.id): s.level for s in player.siege_machines},
                "pets": {int(p.id): p.level for p in (player.pets or [])},
                "equipment": {int(e.id): e.level for e in (player.hero_equipment_items or [])},
                "th_level": player.town_hall,
            }
        finally:
            await client.close()

    import asyncio
    return asyncio.run(_pull())


def build_locked_army(levels: dict, out_path: Path | None = None) -> dict:
    """Merge the locked composition (`configs/locked_army.json`) with real levels.

    Only levels for IDs present in the player's data are written; missing ones keep
    the composition's declared level and gain ``"level_source": "composition"``.
    """
    composition_path = paths.CONFIGS / "locked_army.json"
    composition = json.loads(composition_path.read_text(encoding="utf-8"))
    merged = json.loads(json.dumps(composition))  # deep copy

    def apply(section: str, levels_key: str) -> None:
        known = levels.get(levels_key, {})
        rows = merged.get(section, [])
        if isinstance(rows, dict):  # `siege` is a single-object section
            rows = [rows]
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("id"), int):
                continue
            level = known.get(row["id"])
            if level is not None:
                row["level"] = level
                row["level_source"] = "player_raw"
            else:
                row.setdefault("level_source", "composition")

    apply("units", "units")
    apply("spells", "spells")
    apply("heroes", "heroes")
    apply("siege", "siege_machines")
    merged["player_levels_source"] = levels.get("source", "config/village_raw_data.json")
    merged["town_hall_level"] = levels.get("th_level", merged.get("town_hall_level"))
    out_path = Path(out_path) if out_path else paths.CONFIGS / "locked_army.json"
    out_path.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return merged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--link", help="official CopyArmy link to decode")
    parser.add_argument("--levels-from-raw", action="store_true",
                        help="merge player levels from config/village_raw_data.json into locked_army.json")
    parser.add_argument("--live", action="store_true", help="optional Supercell API level sync")
    args = parser.parse_args(argv)

    if not (args.link or args.levels_from_raw or args.live):
        parser.print_help()
        return 2
    if args.link:
        result = import_army_link(args.link)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if result.get("names_blocked"):
            print("[note] names BLOCKED until the APK game database is synced "
                  "(ranked_rl/data/sync_apk_db.py).", file=sys.stderr)
    if args.levels_from_raw:
        merged = build_locked_army(levels_from_raw())
        print(f"[ok] locked army updated with player levels: {list(merged['units'])[:3]} ...")
    if args.live:
        merged = build_locked_army(fetch_live_levels())
        print("[ok] locked army updated with live API levels")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
