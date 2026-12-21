"""Phase 1 gates: LZMA1 CSV container parsing, CopyArmy link decoding, and
`village_raw_adapter.py` conversion of the real `config/village_raw_data.json`."""

from __future__ import annotations

import json
import lzma
import struct
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from ranked_rl.data import army_sync, sync_apk_db, village_raw_adapter  # noqa: E402
from ranked_rl import paths  # noqa: E402


# -------------------------------------------------------------------------------------
# LZMA1 container decode (Phase 1 gate: header parsing)
# -------------------------------------------------------------------------------------
def _make_container(payload: bytes, with_signature: bool = True) -> bytes:
    """Synthesize a Supercell-style LZMA1 container exactly like the APK tables."""
    filters = [{"id": lzma.FILTER_LZMA1, "dict_size": 1 << 16, "lc": 3, "lp": 0, "pb": 2}]
    compressor = lzma.LZMACompressor(format=lzma.FORMAT_RAW, filters=filters)
    compressed = compressor.compress(payload) + compressor.flush()
    # props byte encoding per upstream decode_logic.decode_properties: pb*45 + lp*9 + lc
    props = bytes([2 * 45 + 0 * 9 + 3]) + struct.pack("<I", 1 << 16)
    header = b"Sig:" + b"\x5a" * 64 if with_signature else b""
    return header + props + struct.pack("<I", len(payload)) + compressed


def _make_battle_modifiers_csv() -> str:
    # Mirrors the upstream layout: Name/GlobalID typed key + 4 modifier rows per profile.
    return (
        "Battle Modifiers\n"
        "Name,GlobalID,DamageMultiplier,CommonEquipmentMinusLevels,EpicEquipmentMinusLevels\n"
        "String,int,float,int,int\n"
        "Minus Three,92000003,1.25,1,1\n"
        ",,1.0,0,0\n"
        ",,1.0,0,0\n"
        ",,1.2,0,0\n"
        "Minus One,92000001,1.08,1,0\n"
        ",,1.0,0,0\n"
        ",,1.0,0,0\n"
        ",,1.1,0,0\n"
    )


def test_lzma1_container_decode_roundtrip():
    csv_text = _make_battle_modifiers_csv().encode("utf-8")
    for signed in (True, False):
        container = _make_container(csv_text, with_signature=signed)
        plaintext, meta = sync_apk_db.decode_container_bytes(container, "battle_modifiers.csv")
        assert plaintext == csv_text
        assert meta["decoded_size"] == len(csv_text)
        assert meta["signature_present"] is signed
        assert meta["lzma1"]["lc"] == 3 and meta["lzma1"]["pb"] == 2


def test_lzma1_decode_rejects_truncated_and_mismatched():
    csv_text = _make_battle_modifiers_csv().encode("utf-8")
    container = _make_container(csv_text)
    with pytest.raises(ValueError):
        sync_apk_db.decode_container_bytes(container[:-10], "truncated")
    bad = bytearray(container)
    # corrupt the declared size (4 bytes after Sig+64+5)
    bad[68 + 5:68 + 9] = struct.pack("<I", 12345)
    with pytest.raises(ValueError):
        sync_apk_db.decode_container_bytes(bytes(bad), "size-mismatch")


def test_typed_csv_schema_and_entity_projection():
    table = sync_apk_db.read_decoded_table(_make_battle_modifiers_csv(), "battle_modifiers.csv")
    assert table["key_index"] == table["columns"].index("Name")
    assert table["source_types"][0] == "String"
    entities = sync_apk_db.project_table(table)
    by_name = {entity["identity"]["name"]: entity for entity in entities}
    assert "Minus Three" in by_name and "Minus One" in by_name
    minus_three = by_name["Minus Three"]
    # continuation rows extend the entity -> 4 rows each with parsed scalars
    assert len(minus_three["rows"]) == 4
    assert minus_three["rows"][0]["parsed_scalar_fields"]["DamageMultiplier"] == 1.25
    assert minus_three["rows"][3]["parsed_scalar_fields"]["DamageMultiplier"] == 1.2
    assert minus_three["identity"]["global_id"] == 92000003


def test_sync_without_apk_is_blocked(tmp_path, monkeypatch):
    import os
    import subprocess
    monkeypatch.setenv("CLASH_APK_PATH", "")
    proc_result = sync_apk_db.main(["--blocked"])
    assert proc_result == 3
    out = subprocess.run([sys.executable, str(paths.PACKAGE_ROOT / "data" / "sync_apk_db.py")],
                         capture_output=True, text=True, timeout=60, cwd=str(REPO_ROOT),
                         env={**os.environ, "CLASH_APK_PATH": ""})
    assert out.returncode == 3 and "BLOCKED" in out.stdout


def test_sync_end_to_end_on_synthetic_apk(tmp_path, monkeypatch):
    """Zip a fake APK carrying the LZMA1 CSVs; sync must build the database."""
    import zipfile
    csv_text = _make_battle_modifiers_csv()
    buildings_csv = ("Buildings\nName,GlobalID,HousingSpace\nString,int,int\n"
                     "Town Hall,1000001,0\nCannon,1000008,0\n")
    apk = tmp_path / "Clash-test.apk"
    with zipfile.ZipFile(apk, "w") as bundle:
        for name, text in (("assets/logic/battle_modifiers.csv", csv_text),
                           ("assets/logic/buildings.csv", buildings_csv)):
            bundle.writestr(name, _make_container(text.encode("utf-8")))
    out_dir = tmp_path / "game_database"
    manifest = sync_apk_db.sync(apk, out_dir, tables_filter=("buildings.csv", "battle_modifiers.csv"))
    assert manifest["pinned_sha256_match"] is False  # synthetic APK differs from the pin
    assert manifest["tables"]["battle_modifiers.csv"]["entities"] == 2
    assert manifest["tables"]["buildings.csv"]["entities"] == 2
    profiles = sorted(path.name for path in (out_dir / "battle_modifiers").glob("*.json"))
    assert len(profiles) == 2
    entity = json.loads((out_dir / "battle_modifiers" / profiles[0]).read_text())
    assert {"identity", "rows"} <= entity.keys()
    assert (out_dir / "manifest.json").is_file()


# -------------------------------------------------------------------------------------
# CopyArmy link decoding (Phase 1 gate)
# -------------------------------------------------------------------------------------
def test_copyarmy_valid_link_decodes():
    # 8x unit index 110 (Root Rider = 4000110), 4x index 10 (Minion = 4000010),
    # trailing 's' section (spells) counts as extras.
    link = "https://link.clashofclans.com/?action=CopyArmy&army=u8x110-4x10s2x11-1x5"
    result = army_sync.import_army_link(link)
    composition = result["composition"]
    units = {row["source_id"]: row["count"] for row in composition["units"]}
    assert units[4_000_110] == 8
    assert units[4_000_010] == 4
    assert composition["format_version"] == 1
    assert result["hasExtras"] is True
    # names stay unresolved (BLOCKED) while no APK database exists
    if not army_sync.database_available():
        assert result["names_blocked"] is True
        assert all(name is None for name in result["names"].values())


def test_copyarmy_rejects_invalid_links():
    for bad in (
        "http://link.clashofclans.com/?action=CopyArmy&army=u8x110",          # not https
        "https://evil.example/?action=CopyArmy&army=u8x110",                  # wrong host
        "https://link.clashofclans.com/?action=Open&army=u8x110",              # wrong action
        "https://link.clashofclans.com/?action=CopyArmy&army=zzz",             # bad encoding
        "https://link.clashofclans.com/?action=CopyArmy&army=s8x110",          # spell-only link
        "",                                                                     # empty
    ):
        with pytest.raises(army_sync.ArmyLinkError):
            army_sync.import_army_link(bad)


def test_copyarmy_troop_count_limit():
    with pytest.raises(army_sync.ArmyLinkError):
        army_sync.import_army_link(
            "https://link.clashofclans.com/?action=CopyArmy&army=u300x110-250x10")


# -------------------------------------------------------------------------------------
# village_raw_adapter (Phase 1 gate: raw -> defender doc)
# -------------------------------------------------------------------------------------
def _load_real_raw():
    if not paths.ROOT_VILLAGE_RAW.is_file():
        pytest.skip("config/village_raw_data.json not present")
    return village_raw_adapter.load_raw()


def test_adapter_blocks_without_positions():
    raw = _load_real_raw()
    with pytest.raises(village_raw_adapter.BlockedPositions):
        village_raw_adapter.convert(auto_place=False)


def test_adapter_auto_place_document_validates():
    document = village_raw_adapter.convert(auto_place=True)
    village_raw_adapter.validate(document)
    assert document["position_source"] == "auto_placeholder"
    raw = village_raw_adapter.load_raw()
    # every inventory building instance (rows aggregate via `cnt`, incl. ~325 walls)
    # gets its own placement row in auto mode
    total_buildings = sum(int(row.get("cnt", 1) or 1) for row in raw["buildings"])
    assert len(document["level"]["buildings"]) == total_buildings
    # traps expand by cnt: 20 aggregated rows -> 47 instances
    total_traps = sum(int(row.get("cnt", 1) or 1) for row in raw["traps"])
    assert len(document["level"]["traps"]) == total_traps == 47
    # display level 17 TH -> native index 16 (NathanNT README conversion)
    th = next(b for b in document["level"]["buildings"] if b["data"] == 1_000_001)
    raw_th = next(b for b in raw["buildings"] if b["data"] == 1_000_001)
    assert raw_th["lvl"] == 17 and th["lvl"] == 16
    # weapon/gear_up extras preserved in the sidecar, never guessed into the doc
    assert "raw_preserved" in document and document["raw_preserved"]
    assert all("weapon" not in b for b in document["level"]["buildings"])
    # defender upgrade context mirrors raw levels (native indices)
    assert {"unit_upgrades", "spell_upgrades", "hero_upgrade", "pets"} <= set(document["defender"])


def test_adapter_layout_positions():
    raw = village_raw_adapter.load_raw()
    layout = {
        "objects": [
            {"code": "TH", "x": 20, "y": 20, "score": 0.9},
            {"code": "CC", "x": 30, "y": 18, "score": 0.9},
        ]
    }
    from ranked_rl.vision import id_adapter  # resolve through the adapter chain
    th_id = id_adapter.resolve_global_id("TH")
    cc_id = id_adapter.resolve_global_id("CC")
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
        json.dump(layout, handle)
        layout_path = Path(handle.name)
    document = village_raw_adapter.convert(layout_path=layout_path)
    village_raw_adapter.validate(document)
    assert document["position_source"] == "layout_json"
    placed_ids = {b["data"] for b in document["level"]["buildings"]}
    assert th_id in placed_ids and cc_id in placed_ids
    # vision grid (20,20) -> native (23,23) border offset
    th = next(b for b in document["level"]["buildings"] if b["data"] == th_id)
    assert (th["x"], th["y"]) == (23, 23)
    # only placed buildings are in the doc (rest of the inventory stays unplaced)
    assert len(document["level"]["buildings"]) == 2


def test_levels_from_raw_player_data(tmp_path):
    levels = army_sync.levels_from_raw()
    assert levels["units"][4_000_110] == 3     # Root Rider lvl 3 (player)
    assert levels["heroes"][2_800_0001] == 65  # Archer Queen lvl 65 (player)
    assert levels["spells"][2_600_0005] == 6    # Freeze lvl 6 (player)
    assert levels["th_level"] == 17
    merged = army_sync.build_locked_army(levels, out_path=tmp_path / "locked_army.json")
    root_rider = next(u for u in merged["units"] if u["id"] == 4_000_110)
    assert root_rider["level"] == 3 and root_rider["level_source"] == "player_raw"
