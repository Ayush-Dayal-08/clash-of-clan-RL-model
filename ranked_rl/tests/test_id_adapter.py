"""Phase 2 gate: the 55-class id_adapter resolves every class from verified
sources only, flags the rest UNRESOLVED, and never fabricates a GlobalID."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from ranked_rl import constants  # noqa: E402
from ranked_rl.vision import id_adapter  # noqa: E402


def test_all_55_classes_have_entries():
    records = id_adapter.resolve_all()
    assert len(records) == 55
    assert set(records) == set(constants.CATALOG_BY_CODE)


def test_blueprint_verified_ids_match_exactly():
    """The 24 blueprint-listed GlobalIDs are sanity assertions, not guesses."""
    for code, expected in id_adapter.BLUEPRINT_VERIFIED.items():
        record = id_adapter.resolve_all()[code]
        assert record["global_id"] == expected, code
        assert record["source"] in ("blueprint_verified", "game_database"), record


def test_resolution_sources_are_never_fabricated():
    for record in id_adapter.resolve_all().values():
        assert record["source"] in ("game_database", "blueprint_verified", "coc_game_data", "UNRESOLVED")
        if record["source"] == "UNRESOLVED":
            assert record["global_id"] is None
            assert "blocked" in record
        else:
            assert isinstance(record["global_id"], int) and record["global_id"] > 0


def test_expected_unresolved_set_without_apk():
    """Without the APK database exactly these classes stay UNRESOLVED.

    (They exist only in TH18/TH19 content the Fandom-scraped root DB never
    covered: Super Wizard Tower, Revenge Tower, Firecracker/Spiky Tower, Squad
    Barracks, Giga Bomb -- plus nothing else.)
    """
    if id_adapter.apk_database_available():
        pytest.skip("APK game database present -- all classes resolved")
    unresolved = set(id_adapter.unresolved_codes())
    assert unresolved == {"SW", "RT", "FC", "PK", "SB", "GG"}


def test_resolved_via_root_db_cover_core_defenses():
    """Cannon/Archer Tower/Wall & friends resolve from the existing repo DB."""
    for code, expected in {"CN": 1_000_008, "AT": 1_000_009, "W": 1_000_010,
                           "MO": 1_000_013, "AD": 1_000_012, "WZ": 1_000_011,
                           "TE": 1_000_019, "BT": 1_000_032, "TN": 12_000_016,
                           "MN": 1_000_077, "AC": 1_000_000}.items():
        record = id_adapter.resolve_all()[code]
        assert record["global_id"] == expected, (code, record)
        assert record["source"] in ("coc_game_data", "game_database")


def test_reverse_lookup():
    assert id_adapter.globalid_to_code(1_000_001) == "TH"
    assert id_adapter.globalid_to_code(94_000_000) == "HB"
    assert id_adapter.globalid_to_code(999_999_999) is None


def test_unknown_code_raises():
    with pytest.raises(KeyError):
        id_adapter.resolve_global_id("XX")


def test_italian_to_canonical_table_complete():
    """Every Italian catalog name maps to a canonical English name."""
    for entry in constants.CATALOG:
        record = id_adapter.resolve_all()[entry.code]
        assert record["italian"] == entry.italian
        assert record["canonical"] == entry.canonical


def test_layout_resolution_through_id_adapter(tmp_path):
    """vision codes -> GlobalIDs -> village_raw_adapter positions (integration)."""
    from ranked_rl.data import village_raw_adapter
    layout = tmp_path / "layout.json"
    layout.write_text('{"objects": [{"code": "TH", "x": 10, "y": 12}]}', encoding="utf-8")
    positions = village_raw_adapter.positions_from_layout(layout)
    assert 1_000_001 in positions
    # vision grid (10, 12) -> native battle map (13, 15) via the 3-tile border
    assert positions[1_000_001].popleft() == (13, 15)


def test_unresolved_report_mentions_sync_command():
    report = id_adapter.unresolved_report()
    if "All 55" in report:
        assert "APK game database present" in report
    else:
        assert "UNRESOLVED" in report and "sync_apk_db.py" in report
