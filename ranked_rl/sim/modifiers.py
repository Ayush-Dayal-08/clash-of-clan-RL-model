"""Phase 4: Ranked/Legend battle modifier profiles.

Faithful port of the *consumer* side of `NathanNT/clash-battle-engine`
`tools/village-viewer/battle_modifiers.py`:

* profiles live as raw entity JSONs in ``ranked_rl/data/game_database/battle_modifiers/``
  (written there by ``data/sync_apk_db.py`` from the APK's ``battle_modifiers.csv``);
* entries sort by ``identity.record_start_csv_row`` (native table order);
* a profile matches when ``identity.name`` is ``"Hard Mode"``, ``"Minus One"``,
  ``"Minus Two"`` or ``"Minus Three"``;
* the four rows of each entry are, in order, defense / attacking-heroes /
  defending-heroes / guardians, and the multipliers read from each row's
  ``parsed_scalar_fields`` (``DamageMultiplier`` plus the equipment
  minus-level penalties);
* ``nativeId = 92_000_000 + index`` (NathanNT native table slot 91 note).

**No multiplier value is ever invented**: without the APK tables every profile
load raises `ModifierDataBlocked` with the exact sync step, and `available()`
stays ``False``.  Tests wire a synthetic database fixture and label it as such.
"""

from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import paths  # noqa: E402

PROFILE_IDS = {"Hard Mode": "hard_mode", "Minus One": "legend_one",
               "Minus Two": "legend_two", "Minus Three": "legend_three"}
NATIVE_BASE = 92_000_000
ALLOWED_PROFILES = ("none", "hard_mode", "legend_one", "legend_two", "legend_three")


class ModifierDataBlocked(RuntimeError):
    """Raised when ranked modifiers are requested but the APK tables are absent."""


def database_dir() -> Path:
    return paths.GAME_DATABASE / "battle_modifiers"


def available() -> bool:
    """True when the APK-derived battle modifier tables exist."""
    return database_dir().is_dir() and any(database_dir().glob("*.json"))


@lru_cache(maxsize=1)
def battle_modifiers() -> dict:
    """``{profile_id: {id, nativeId, defenseDamage, attackingHeroes, ...}}``.

    Exactly the NathanNT projection: sorted by ``record_start_csv_row``, matched
    by upstream display names, four ordered rows per profile.
    """
    directory = database_dir()
    entries = []
    for path in sorted(directory.glob("*.json")):
        try:
            entries.append(json.loads(path.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            continue
    entries.sort(key=lambda entry: entry.get("identity", {}).get("record_start_csv_row", 0))
    profiles = {}
    for index, entry in enumerate(entries):
        profile = PROFILE_IDS.get(entry.get("identity", {}).get("name"))
        if profile is None:
            continue
        rows = entry.get("rows", [])
        if len(rows) < 4:
            continue
        defense, attack_heroes, defense_heroes, guardians = rows[:4]
        d = defense.get("parsed_scalar_fields", {})
        profiles[profile] = {
            "id": profile,
            "nativeId": NATIVE_BASE + index,
            "defenseDamage": d.get("DamageMultiplier"),
            "attackingHeroes": attack_heroes.get("parsed_scalar_fields", {}).get("DamageMultiplier"),
            "defendingHeroes": defense_heroes.get("parsed_scalar_fields", {}).get("DamageMultiplier"),
            "guardians": guardians.get("parsed_scalar_fields", {}).get("DamageMultiplier"),
            "commonEquipmentPenalty": d.get("CommonEquipmentMinusLevels", 0),
            "epicEquipmentPenalty": d.get("EpicEquipmentMinusLevels", 0),
        }
        # A profile with missing multipliers is worse than no profile: refuse it.
        if profiles[profile]["defenseDamage"] is None:
            del profiles[profile]
    return profiles


def load_profile(profile_id: str | None) -> dict | None:
    """Resolve one profile id to its multipliers (None for ``"none"``).

    Raises `ModifierDataBlocked` when a Ranked modifier is requested but the
    APK-derived tables are missing — the ranked profile config is never
    silently simulated with invented numbers.
    """
    if profile_id in (None, "none", ""):
        return None
    if profile_id not in ALLOWED_PROFILES:
        raise ValueError(f"unknown battle modifier profile: {profile_id!r} "
                         f"(allowed: {ALLOWED_PROFILES})")
    profiles = battle_modifiers()
    if not profiles:
        raise ModifierDataBlocked(
            f"battle modifier '{profile_id}' requested but no APK-derived tables in "
            f"{database_dir()}. Run `python ranked_rl/data/sync_apk_db.py --apk ...` "
            "(pinned APK 19.32.4) — multipliers are never fabricated.")
    if profile_id not in profiles:
        raise ModifierDataBlocked(
            f"battle modifier '{profile_id}' not present in the APK tables "
            f"(found: {sorted(profiles)}).")
    return profiles[profile_id]


def active_from_config(config_path: Path | None = None) -> str:
    """The active modifier id from `configs/ranked_profile.json` (default none)."""
    path = Path(config_path) if config_path else paths.CONFIGS / "ranked_profile.json"
    if not path.is_file():
        return "none"
    profile = json.loads(path.read_text(encoding="utf-8"))
    return profile.get("battle_modifier", {}).get("active", "none")


def native_modifier(profile_id: str | None) -> int | None:
    """Profile id -> native table id (NathanNT `native_modifier` semantics)."""
    profile = load_profile(profile_id)
    if profile is None:
        return None
    return profile["nativeId"]


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - diagnostics CLI
    import argparse

    parser = argparse.ArgumentParser(description="inspect battle modifier profiles")
    parser.add_argument("--profile", help="e.g. legend_three")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(load_profile(args.profile), indent=2))
    except ModifierDataBlocked as error:
        print(f"BLOCKED: {error}")
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
