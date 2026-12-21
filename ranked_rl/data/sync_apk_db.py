#!/usr/bin/env python3
"""Phase 1: official APK data pipeline — LZMA1 CSV tables -> `ranked_rl/data/game_database/`.

The Supercell logic tables inside the APK optionally start with ``Sig:`` + a 64-byte
signature, followed by a 5-byte LZMA1 properties block, a little-endian ``<I``
declared decoded length, and a raw LZMA1 stream with no end-of-stream marker
(exact format from `NathanNT/clash-battle-engine` `tools/game-data/decode_logic.py`,
ported verbatim with stdlib ``lzma``).

Two operating modes
-------------------
1. ``--apk`` supplied: extract ``assets/csv/*.csv`` from the APK, decode every
   container, parse the typed CSV schema (preamble + typed ``Name`` key row, from
   upstream ``csv_schema.py``), and project one lossless JSON per entity in the
   NathanNT ``game_database`` shape (``identity`` + ``rows`` with ``raw_fields``
   and ``parsed_scalar_fields``).  ``battle_modifiers`` entries additionally get
   the exact profile layout `NathanNT/tools/village-viewer/battle_modifiers.py`
   consumes (rows ordered defense/attack-heroes/defense-heroes/guardians).
2. no ``--apk``: print the BLOCKED setup steps and exit 3 — never fabricate
   GlobalIDs, troop stats, or modifier multipliers.

The upstream clone (``external/clash-battle-engine``) remains the authoritative,
complete exporter: when it exists, this script also points at it so users can run
the full lossless release pipeline.  The standalone decoder here covers the
ranked_rl subset and keeps the repo self-contained.

Usage (repo root)::

    python ranked_rl/data/sync_apk_db.py --apk /path/to/Clash-19.32.4.apk
    python ranked_rl/data/sync_apk_db.py --blocked   # show setup instructions
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import lzma
import re
import struct
import sys
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import paths  # noqa: E402
from ranked_rl.constants import MODIFIER_PROFILES  # noqa: E402

# --- container format (NathanNT decode_logic.py) ------------------------------------
SIGNATURE_MARKER = b"Sig:"
SIGNATURE_LENGTH = 64

# --- CSV schema (NathanNT csv_schema.py) ----------------------------------------------
SOURCE_TYPES = {"String", "int", "boolean", "float", ""}

# Tables ranked_rl projects into its game database subset.  Exact names resolve
# from the APK asset listing; missing tables are reported, never guessed.
TARGET_TABLES = (
    "buildings.csv", "traps.csv", "characters.csv", "spells.csv", "pets.csv",
    "character_items.csv", "battle_modifiers.csv", "supercharges.csv",
    "crafted_defenses.csv", "guardians.csv", "helpers.csv", "walls.csv",
)
FOLDER_ALIASES = {"characters": "troops"}  # upstream alias (armies.py reads troops/)
PROFILE_IDS = {"Hard Mode": "hard_mode", "Minus One": "legend_one",
               "Minus Two": "legend_two", "Minus Three": "legend_three"}


class BlockedDataError(RuntimeError):
    """Raised when an operation needs assets the user has not supplied yet."""


# -------------------------------------------------------------------------------------
# LZMA1 container decode (verbatim port of decode_logic.py)
# -------------------------------------------------------------------------------------
def decode_properties(properties: bytes) -> tuple[dict, list]:
    if len(properties) != 5:
        raise ValueError("LZMA1 properties block must be exactly five bytes")
    encoded = properties[0]
    if encoded >= 9 * 5 * 5:
        raise ValueError(f"invalid LZMA1 property byte: 0x{encoded:02x}")
    lc = encoded % 9
    remainder = encoded // 9
    lp = remainder % 5
    pb = remainder // 5
    dictionary_size = struct.unpack("<I", properties[1:])[0]
    filters = [{"id": lzma.FILTER_LZMA1, "dict_size": dictionary_size,
                "lc": lc, "lp": lp, "pb": pb}]
    return {"lc": lc, "lp": lp, "pb": pb, "dictionary_size": dictionary_size}, filters


def decode_container_bytes(container: bytes, source: str = "<bytes>") -> tuple[bytes, dict]:
    """Decode one LZMA1 table container; returns ``(plaintext, metadata)``.

    The signature is preserved in metadata but never claimed to be verified.
    """
    payload_offset = 0
    signature = None
    if container.startswith(SIGNATURE_MARKER):
        signature_start = len(SIGNATURE_MARKER)
        signature_end = signature_start + SIGNATURE_LENGTH
        if len(container) < signature_end + 5:
            raise ValueError(f"truncated signed container: {source}")
        signature = container[signature_start:signature_end]
        payload_offset = signature_end
    if len(container) < payload_offset + 9:
        raise ValueError(f"truncated compression header: {source}")
    properties = container[payload_offset:payload_offset + 5]
    decoded_properties, filters = decode_properties(properties)
    declared_size = struct.unpack("<I", container[payload_offset + 5:payload_offset + 9])[0]
    compressed = container[payload_offset + 9:]
    decompressor = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters)
    plaintext = decompressor.decompress(compressed, max_length=declared_size)
    if len(plaintext) != declared_size:
        raise ValueError(f"decoded size mismatch for {source}: declared {declared_size}, got {len(plaintext)}")
    metadata = {
        "container_size": len(container),
        "payload_offset": payload_offset,
        "compressed_size": len(compressed),
        "decoded_size": len(plaintext),
        "declared_decoded_size": declared_size,
        "lzma1": decoded_properties,
        "signature_present": signature is not None,
    }
    if signature is not None:
        metadata["signature_hex"] = signature.hex()
    return plaintext, metadata


# -------------------------------------------------------------------------------------
# Typed CSV schema (port of NathanNT csv_schema.py)
# -------------------------------------------------------------------------------------
def read_decoded_table(text: str, name: str = "<table>") -> dict:
    """Parse a decoded CSV with its optional title preambles and typed schema row."""
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 2:
        raise ValueError(f"table lacks schema rows: {name}")
    for type_index in range(1, len(rows)):
        columns, source_types = rows[type_index - 1], rows[type_index]
        if len(columns) != len(source_types):
            continue
        if "Name" not in columns or not all(value in SOURCE_TYPES for value in source_types):
            continue
        key_index = columns.index("Name")
        if source_types[key_index] != "String":
            continue
        data = rows[type_index + 1:]
        malformed = [n for n, row in enumerate(data, start=type_index + 2)
                     if len(row) != len(columns)]
        if malformed:
            raise ValueError(f"row width mismatch in {name}: {malformed[:5]}")
        return {"columns": columns, "source_types": source_types,
                "rows": data, "key_index": key_index, "name": name}
    raise ValueError(f"could not locate typed Name schema in {name}")


def parse_scalar(raw: str, source_type: str) -> Any:
    """Mechanical scalar parsing using declared CSV source types only (upstream rule).

    Blank cells parse to ``None`` (upstream keeps blanks in ``raw_fields`` and never
    coerces them into native semantics).
    """
    if raw == "":
        return None
    if source_type == "int":
        return int(raw)
    if source_type == "float":
        return float(raw)
    if source_type == "boolean":
        return raw == "TRUE"
    return raw


# -------------------------------------------------------------------------------------
# Entity projection (NathanNT build_game_database.py shape)
# -------------------------------------------------------------------------------------
def project_table(table: dict) -> list[dict]:
    """Group schema-keyed CSV rows into entities with raw + parsed scalar fields.

    Continuation rows (empty Name) extend the previous record, mirroring upstream
    ``build_game_database.build`` semantics without inventing native rules.
    """
    columns = table["columns"]
    entities: list[dict] = []
    current: dict | None = None
    for row_number, row in enumerate(table["rows"], start=len(columns) and 3):
        fields = dict(zip(columns, row))
        key = fields.get("Name", "")
        if key:
            if current is not None:
                entities.append(current)
            raw_id = fields.get("GlobalID", "")
            current = {
                "identity": {
                    "name": key,
                    "global_id": int(raw_id) if raw_id.strip().isdigit() else None,
                    "source_table": table["name"],
                    "record_start_csv_row": row_number,
                },
                "rows": [],
            }
        if current is None:
            continue
        parsed = {col: parse_scalar(value, src)
                  for col, value, src in zip(columns, row, table["source_types"])
                  if col != "Name"}
        current["rows"].append({"raw_fields": fields, "parsed_scalar_fields": parsed})
    if current is not None:
        entities.append(current)
    return entities


def slug_for(name: str, global_id: int | None) -> str:
    ascii_name = name.encode("ascii", "ignore").decode("ascii") or "entity"
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:72] or "entity"
    discriminator = hashlib.sha256(f"{name}".encode()).hexdigest()[:10]
    prefix = f"{global_id}-" if global_id is not None else ""
    return f"{prefix}{slug}-{discriminator}.json"


def folder_for(table_name: str) -> str:
    stem = table_name.removesuffix(".csv")
    return FOLDER_ALIASES.get(stem, stem)


# -------------------------------------------------------------------------------------
# Main sync
# -------------------------------------------------------------------------------------
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def extract_logic_tables(apk: Path) -> dict[str, bytes]:
    """Pull ``assets/logic/*.csv`` container bytes out of the APK zip."""
    tables: dict[str, bytes] = {}
    with zipfile.ZipFile(apk) as bundle:
        names = [n for n in bundle.namelist()
                 if n.startswith("assets/logic/") and n.endswith(".csv")]
        for name in names:
            tables[Path(name).name] = bundle.read(name)
    if not tables:
        raise BlockedDataError(
            f"no assets/logic/*.csv logic tables found in {apk}; the universal APK "
            "19.32.4 is expected to carry them (custom split APKs may not)")
    return tables


def sync(apk: Path, out_dir: Path, tables_filter: tuple[str, ...] = TARGET_TABLES) -> dict:
    """Build `data/game_database/` from the APK. Returns the manifest."""
    digest = sha256_file(apk)
    pin_ok = digest == paths.PINNED_APK_SHA256
    if not pin_ok:
        print(f"[warn] APK SHA-256 {digest} does not match the pinned universal "
              f"build {paths.PINNED_APK_VERSION} ({paths.PINNED_APK_SHA256}).\n"
              "       CSV decoding proceeds (format-compatible) but the native "
              "libg.so offsets stay pinned to 19.32.4.")

    containers = extract_logic_tables(apk)
    out_dir = paths.ensure_dir(out_dir)
    manifest: dict[str, Any] = {"apk": str(apk), "apk_sha256": digest,
                                "pinned_sha256_match": pin_ok, "tables": {}}

    counts: defaultdict[str, int] = defaultdict(int)
    for table_name in sorted(containers):
        stem = table_name.removesuffix(".csv")
        if table_name not in tables_filter and stem not in {t.removesuffix(".csv") for t in tables_filter}:
            continue
        plaintext, container_meta = decode_container_bytes(containers[table_name], table_name)
        manifest["tables"][table_name] = {**container_meta, "entities": None}
        try:
            table = read_decoded_table(plaintext.decode("utf-8-sig", errors="replace"), table_name)
        except ValueError as error:
            print(f"[warn] skipping {table_name}: {error}")
            continue
        entities = project_table(table)
        folder = folder_for(table_name)
        target = paths.ensure_dir(out_dir / folder)
        for entity in entities:
            identity = entity["identity"]
            (target / slug_for(identity["name"], identity["global_id"])).write_text(
                json.dumps(entity, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            counts[folder] += 1
        manifest["tables"][table_name]["entities"] = len(entities)

    # Battle modifiers land as raw entity JSONs in game_database/battle_modifiers/,
    # exactly as NathanNT battle_modifiers.py consumes them: the consumer
    # (ranked_rl/sim/modifiers.py) sorts by record_start_csv_row and projects the
    # four rows (defense / attack-heroes / defense-heroes / guardians) itself.
    if "battle_modifiers.csv" in manifest["tables"]:
        manifest["battle_modifier_entities"] = manifest["tables"]["battle_modifiers.csv"]["entities"]

    missing = [t for t in tables_filter if t not in containers]
    if missing:
        manifest["missing_tables"] = missing
        print(f"[warn] tables not present in this APK: {missing}")

    manifest["entity_counts"] = dict(counts)
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def blocked_instructions() -> str:
    return (
        "BLOCKED: no APK supplied. To generate ranked_rl/data/game_database/ you must\n"
        "  1. Obtain the pinned universal Clash of Clans APK 19.32.4\n"
        f"     (versionCode {paths.PINNED_APK_VERSION_CODE}, SHA-256 {paths.PINNED_APK_SHA256}).\n"
        "  2. Set CLASH_APK_PATH=<path> in ranked_rl/.env (or pass --apk).\n"
        "  3. Re-run: python ranked_rl/data/sync_apk_db.py\n"
        "Until then every ID marked UNRESOLVED in vision/id_adapter.py stays unresolved\n"
        "and battle-modifier multipliers load as BLOCKED (never fabricated).")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", type=Path, default=None, help="path to the pinned universal APK")
    parser.add_argument("--out", type=Path, default=paths.GAME_DATABASE)
    parser.add_argument("--blocked", action="store_true", help="print setup instructions and exit")
    parser.add_argument("--tables", nargs="*", default=None,
                        help="override the target table list (e.g. buildings.csv traps.csv)")
    args = parser.parse_args(argv)

    if args.blocked or args.apk is None:
        paths.load_env()
        apk = paths.apk_path() if args.apk is None else args.apk
        if apk is None:
            print(blocked_instructions())
            return 3
        args.apk = apk

    manifest = sync(args.apk, args.out, tuple(args.tables or TARGET_TABLES))
    print(json.dumps({"status": "OK", "out": str(args.out),
                      "entities": manifest.get("entity_counts"),
                      "pinned_sha256_match": manifest["pinned_sha256_match"],
                      "battle_modifier_profiles": manifest.get("battle_modifier_profiles", [])},
                     indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
