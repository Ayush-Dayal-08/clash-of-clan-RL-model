#!/usr/bin/env python3
"""Phase 0 runtime check: headless Python deps, external clones, pinned assets.

Runs everywhere (Linux CI sandbox, Windows host, WSL2).  Reports each item as
``OK`` / ``WARN`` / ``MISSING`` and prints the exact BLOCKED setup steps for the
native simulation gate (G0).  Exit code 0 always: this is a diagnostic, not a gate.

Usage (repo root)::

    python ranked_rl/scripts/check_runtime.py
    python ranked_rl/scripts/check_runtime.py --json     # machine-readable
"""

from __future__ import annotations

import argparse
import importlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import paths  # noqa: E402  (repo-root import)

STATUS_ORDER = {"OK": 0, "WARN": 1, "MISSING": 2, "BLOCKED": 3}


def _check_python() -> tuple[str, str]:
    if sys.version_info >= (3, 11):
        return "OK", f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    return "MISSING", f"Python 3.11+ required, found {sys.version}"


def _check_module(name: str, min_hint: str = "") -> tuple[str, str]:
    try:
        module = importlib.import_module(name)
        version = getattr(module, "__version__", "unknown")
        return "OK", f"{name} {version}"
    except Exception as error:  # noqa: BLE001 - report, never crash
        return "MISSING", f"{name} import failed ({error.__class__.__name__}). pip install {min_hint or name}"


def _check_path(label: str, path: Path, expect_dir: bool = True) -> tuple[str, str]:
    exists = path.is_dir() if expect_dir else path.is_file()
    if exists:
        return "OK", f"{label}: {path}"
    return "MISSING", f"{label}: {path} not found"


def _check_command(cmd: str) -> tuple[str, str]:
    found = shutil.which(cmd)
    if found:
        return "OK", f"{cmd} -> {found}"
    return "WARN", f"{cmd} not on PATH (only needed for the native WSL2/Docker runtime)"


def _check_wsl2_docker() -> tuple[str, str]:
    """Native runtime helpers; BLOCKED-style wording when absent."""
    if sys.platform != "linux":
        return "WARN", "WSL2/Docker runtime checks only apply inside Linux/WSL2"
    docker = shutil.which("docker")
    if docker:
        try:
            proc = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"],
                                  capture_output=True, text=True, timeout=10)
            if proc.returncode == 0:
                return "OK", f"docker daemon {proc.stdout.strip()}"
            return "WARN", "docker CLI present but daemon unreachable (start dockerd)"
        except Exception:
            return "WARN", "docker check failed"
    return "MISSING", "docker not installed (required only for NathanNT libg.so workers)"


def collect() -> dict:
    paths.load_env()
    checks: list[dict] = []

    def add(section: str, status: str, detail: str) -> None:
        checks.append({"section": section, "status": status, "detail": detail})

    status, detail = _check_python()
    add("python", status, detail)

    for module, hint in (("numpy", "numpy>=2.0"), ("cv2", "opencv-python-headless>=4.10"),
                         ("scipy", "scipy>=1.14"), ("PIL", "pillow>=10"),
                         ("jsonschema", "jsonschema==4.25.1"), ("gymnasium", "gymnasium>=1.0"),
                         ("torch", "torch --index-url https://download.pytorch.org/whl/cpu")):
        status, detail = _check_module(module, hint)
        add("python-deps", status, detail)

    # Root repo seams (read-only reuse).
    for label, path, is_dir in (
        ("root village raw data", paths.ROOT_VILLAGE_RAW, False),
        ("root coc_game_data.json", paths.ROOT_COC_GAME_DATA, False),
        ("root human_mouse.py", paths.ROOT_HUMAN_MOUSE, False),
        ("root input_sender.py", paths.ROOT_INPUT_SENDER, False),
        ("root anomaly_detector.py", paths.ROOT_ANOMALY_DETECTOR, False),
        ("root resource_tracker.py", paths.ROOT_RESOURCE_TRACKER, False),
    ):
        status, detail = _check_path(label, path, is_dir)
        add("root-seams", status, detail)

    # External reference clones (gitignored external/).
    for label, path in (
        ("NathanNT/clash-battle-engine", paths.NATHANNT_DIR),
        ("DiVitoTommaso/Clash-Of-Clans-Ai", paths.DIVITO_DIR),
        ("JawadAhmadKhan04/COC", paths.COC_PROCRUSTES_DIR),
        ("Matiky/coc-attack-planner", paths.MATIKY_DIR),
        ("Klaussss27/Computer-Vision-in-Clash-of-Clans", paths.KLAUS_DIR),
    ):
        status, detail = _check_path(label, path, True)
        add("external-clones", status, detail)

    # Pinned native simulation assets -> BLOCKED with exact steps when missing.
    apk = paths.apk_path()
    if apk is None:
        add("native-assets", "BLOCKED",
            "CLASH_APK_PATH not set or file missing. Supply the universal APK "
            f"{paths.PINNED_APK_VERSION} (versionCode {paths.PINNED_APK_VERSION_CODE}, "
            f"SHA-256 {paths.PINNED_APK_SHA256}) in ranked_rl/.env, then re-run.")
    else:
        add("native-assets", "OK", f"APK configured: {apk}")
    bionic = paths.bionic_tar_path()
    if bionic is None:
        add("native-assets", "BLOCKED",
            "BIONIC_TAR not set or file missing. In WSL2 (Ubuntu) run NathanNT "
            "tools/clash-replay/export_bionic.py against an Android 14 API 34 x86-64 "
            "image to produce android-api34-x86_64.tar, set BIONIC_TAR in .env.")
    else:
        add("native-assets", "OK", f"Bionic rootfs configured: {bionic}")

    # Detector weights (gitignored external_weights/).
    rilevatore = paths.EXTERNAL_WEIGHTS / "rilevatore.pt"
    muri = paths.EXTERNAL_WEIGHTS / "muri.pt"
    if rilevatore.is_file() and muri.is_file():
        add("vision-weights", "OK", f"rilevatore.pt + muri.pt present in {paths.EXTERNAL_WEIGHTS}")
    else:
        add("vision-weights", "BLOCKED",
            f"copy DiVitoTommaso ml/weights/rilevatore.pt and ml/weights/muri.pt into "
            f"{paths.EXTERNAL_WEIGHTS}/ (gitignored). parse_base.py falls back to the "
            "synthetic backend until then.")

    # Native runtime helpers (only meaningful on Linux/WSL2).
    status, detail = _check_wsl2_docker()
    add("native-runtime", status, detail)
    for cmd in ("adb",):
        status, detail = _check_command(cmd)
        add("native-runtime", status, detail)

    worst = "OK"
    for entry in checks:
        if STATUS_ORDER[entry["status"]] > STATUS_ORDER[worst]:
            worst = entry["status"]
    return {"status": worst, "checks": checks}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args()
    report = collect()
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"ranked_rl runtime check -- overall: {report['status']}\n")
        for entry in report["checks"]:
            print(f"[{entry['status']:<7}] {entry['section']:<16} {entry['detail']}")
        print("\nBLOCKED items only gate the native libg.so pipeline (G0) and the YOLO")
        print("vision weights; all mock-safe unit tests run without them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
