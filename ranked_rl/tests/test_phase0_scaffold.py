"""Phase 0 gate: the scaffold compiles headlessly, constants trace upstream, and
the runtime/verify-reference scripts behave without Windows or the native runtime.

None of these tests may import a Windows-only module (pywin32, ctypes.windll, ...)
at import time -- the blueprint requires every offline pipeline to run on Linux CI.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from ranked_rl import constants, paths  # noqa: E402


def test_package_imports_headlessly():
    """Importing every ranked_rl subpackage must not require Windows/Win32."""
    for module in ("ranked_rl", "ranked_rl.paths", "ranked_rl.constants"):
        assert sys.modules[module] or __import__(module)
    assert paths.REPO_ROOT.name == "coc-rl-repo" or paths.REPO_ROOT.is_dir()
    # The package must never import root Win32 modules at import time.
    assert "human_mouse" not in sys.modules
    assert "input_sender" not in sys.modules
    assert "pywin32" not in sys.modules


def test_catalog_matches_upstream_blueprint():
    """55 classes, exact blueprint-verified sizes/caps/flags."""
    assert len(constants.CATALOG) == 55
    assert len(constants.CATALOG_BY_CODE) == 55
    # Spot-check the blueprint table rows (code -> side, cap, unique).
    expected = {"TH": (4, 1, True), "CC": (3, 1, True), "W": (1, 350, False),
                "CN": (3, 7, False), "AT": (3, 9, False), "TE": (2, 5, False),
                "EA": (4, 1, True), "ST": (2, 2, False), "BM": (1, 9, False),
                "TN": (1, 1, True), "SB": (4, 1, True), "HB": (2, 4, False)}
    for code, (side, cap, unique) in expected.items():
        entry = constants.CATALOG_BY_CODE[code]
        assert (entry.side, entry.cap, entry.unique) == (side, cap, unique)
    # Hidden traps per blueprint (BM..TN hidden; GG visible on attack).
    assert constants.HIDDEN_TRAPS == {"BM", "SP", "GB", "AB", "SM", "SK", "TN", "TE"}
    assert "GG" not in constants.HIDDEN_TRAPS


def test_native_engine_constants_match_nathannt():
    """TICK_MS/TILE_UNITS/MAX_TICKS/action codes == NathanNT attack_plan.py."""
    assert constants.TICK_MS == 16
    assert constants.TILE_UNITS == 512
    assert constants.MAX_TICKS == 11_250
    assert constants.PLACE_ATTACKER == 0x1F1A
    assert constants.PLACE_HERO == 0x1E33
    assert constants.CAST_SPELL == 0x1D47
    assert constants.HERO_ABILITY == 0x1B94
    assert constants.SIEGE_RELEASE == 0x1EAF
    assert constants.REDEPLOY_RECALL == 0x1E50
    assert constants.CASTLE_PORTAL == 0x1EA0
    assert constants.CASTLE_DATA == 16_000_000
    assert constants.RECALL_SPELL == 26_000_053
    assert constants.tick_at_second(180) == 11_250
    assert constants.tile_to_native(10, 22) == (10 * 512 + 256, 22 * 512 + 256)


def test_landing_zones_port_plan_js():
    """24 zones around the map edge, exact buildZones(6) layout."""
    assert len(constants.ZONES) == 24
    assert (constants.ZONES[0].x, constants.ZONES[0].y, constants.ZONES[0].nx,
            constants.ZONES[0].ny) == (-2 + 48 * 0.5 / 6, -2, 0, 1)
    assert constants.WAVE_COUNT == 4 and constants.WAVE_GAP == 4
    # top edge y == -2 fixed; right edge x == 46 fixed; inward normals.
    assert all(z.y == -2 for z in constants.ZONES[:6])
    assert all(z.x == 46 for z in constants.ZONES[6:12])
    assert all(z.nx == 0 and z.ny == 1 for z in constants.ZONES[:6])


def test_grid_border_offset_consistency():
    """44x44 playfield embeds centred in the 50x50 native battle map."""
    x, y = constants.grid_to_native_tile(0, 0)
    assert (x, y) == (3, 3)
    assert constants.grid_to_native_tile(43, 43) == (46, 46)
    assert constants.native_tile_to_grid(3, 3) == (0, 0)
    assert constants.native_tile_to_grid(49, 49) == (43, 43)


def test_check_runtime_script_runs_headless():
    script = paths.SCRIPTS / "check_runtime.py"
    assert script.is_file()
    proc = subprocess.run([sys.executable, str(script), "--json"],
                          capture_output=True, text=True, timeout=120, cwd=str(REPO_ROOT))
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert {"status", "checks"} <= report.keys()
    assert report["status"] in {"OK", "WARN", "MISSING", "BLOCKED"}


def test_verify_reference_wrapper_blocks_without_assets(monkeypatch):
    """Without the APK/Bionic tar the G0 wrapper must print BLOCKED and exit 3."""
    monkeypatch.delenv("CLASH_APK_PATH", raising=False)
    monkeypatch.delenv("BIONIC_TAR", raising=False)
    script = paths.SCRIPTS / "verify_reference_wrapper.py"
    proc = subprocess.run([sys.executable, str(script)],
                          capture_output=True, text=True, timeout=60, cwd=str(REPO_ROOT))
    assert proc.returncode == 3, "G0 wrapper must refuse to fake a pass without assets"
    assert "BLOCKED" in proc.stdout


def test_env_example_documented():
    example = paths.PACKAGE_ROOT / ".env.example"
    assert example.is_file()
    text = example.read_text(encoding="utf-8")
    for key in ("CLASH_APK_PATH", "BIONIC_TAR", "COC_API_TOKEN", "COC_PLAYER_TAG"):
        assert key in text


if __name__ == "__main__":  # pragma: no cover
    sys.exit(pytest.main([__file__, "-q"]))
