"""Repo-relative path resolution for `ranked_rl/`.

Every path is derived from this file's location so nothing depends on the machine
(`C:\\Users\\...` style absolute paths are forbidden).  Optional overrides can be
supplied through a `ranked_rl/.env` file (never committed; see `.env.example`).

Supported environment variables
------------------------------
``RANKED_RL_EXTERNAL_DIR``    Where external reference clones live (default ``<repo>/external/``).
``CLASH_APK_PATH``           Path to the pinned universal APK 19.32.4 (required for G0 / Phase 1 sync).
``BIONIC_TAR``               Path to the Android 14 API 34 x86-64 Bionic rootfs tar (required for G0).
``COC_API_TOKEN``            Supercell developer API token (optional, for `data/army_sync.py`).
``COC_PLAYER_TAG``           Player tag, e.g. ``#L80L2C2YQ`` (optional, for `data/army_sync.py`).
"""

from __future__ import annotations

import os
from pathlib import Path

# Repository root (the folder that contains `autoclicker.py`); strictly repo-relative.
REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = REPO_ROOT / "ranked_rl"

# --- locations inside the package -------------------------------------------------
CONFIGS = PACKAGE_ROOT / "configs"
DATA = PACKAGE_ROOT / "data"
GAME_DATABASE = DATA / "game_database"       # produced by data/sync_apk_db.py from the APK
LAYOUT_DB = DATA / "layout_db"                # seeded base skeletons for trap priors
EXTERNAL_WEIGHTS = DATA / "external_weights"  # gitignored: rilevatore.pt, muri.pt, optional ONNX
BRAIN = PACKAGE_ROOT / "brain"
CHECKPOINTS = BRAIN / "checkpoints"           # gitignored atomic checkpoints
SCRIPTS = PACKAGE_ROOT / "scripts"
LOGS = PACKAGE_ROOT / "logs"                  # gitignored runtime logs
TESTS = PACKAGE_ROOT / "tests"

# --- read-only root repo seams -----------------------------------------------------
ROOT_VILLAGE_RAW = REPO_ROOT / "config" / "village_raw_data.json"
ROOT_COC_GAME_DATA = REPO_ROOT / "coc_game_data.json"
ROOT_HUMAN_MOUSE = REPO_ROOT / "human_mouse.py"
ROOT_INPUT_SENDER = REPO_ROOT / "input_sender.py"
ROOT_ANOMALY_DETECTOR = REPO_ROOT / "anomaly_detector.py"
ROOT_RESOURCE_TRACKER = REPO_ROOT / "resource_tracker.py"

# --- saved calibration artefacts ---------------------------------------------------
DIAMOND_CALIBRATION = CONFIGS / "diamond_calibration.json"
BUTTON_CALIBRATION = CONFIGS / "button_calibration.json"

# --- external workspace (gitignored; user clones reference repos here) -------------
EXTERNAL_DIR = Path(os.environ.get("RANKED_RL_EXTERNAL_DIR", REPO_ROOT / "external"))

# Paths of the pinned external reference repos inside the external workspace.
NATHANNT_DIR = EXTERNAL_DIR / "clash-battle-engine"
DIVITO_DIR = EXTERNAL_DIR / "Clash-Of-Clans-Ai"
COC_PROCRUSTES_DIR = EXTERNAL_DIR / "COC"
MATIKY_DIR = EXTERNAL_DIR / "coc-attack-planner"
KLAUS_DIR = EXTERNAL_DIR / "Computer-Vision-in-Clash-of-Clans"

# Paths of the pinned upstream artefacts that the user must supply locally (never committed).
PINNED_APK_VERSION = "19.32.4"
PINNED_APK_VERSION_CODE = 190032005
PINNED_APK_SHA256 = "99b5441d2a85602801d3eedb14f37240641716f6e295c1c8a8dac5809d210bb0"


def load_env(env_file: Path | None = None) -> dict:
    """Load a `.env` file into `os.environ` without overwriting existing values.

    A tiny stdlib-only parser (the root project must stay dependency-neutral).
    Returns the parsed key/value mapping for inspection by `scripts/check_runtime.py`.
    """
    path = Path(env_file) if env_file is not None else PACKAGE_ROOT / ".env"
    parsed = {}
    if not path.is_file():
        return parsed
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("'\"")
        parsed[key] = value
        os.environ.setdefault(key, value)
    return parsed


def apk_path() -> Path | None:
    """Path of the pinned universal APK if `CLASH_APK_PATH` points at an existing file."""
    raw = os.environ.get("CLASH_APK_PATH", "").strip()
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_file() else None


def bionic_tar_path() -> Path | None:
    """Path of the exported Android 14 x86-64 Bionic rootfs tar if configured."""
    raw = os.environ.get("BIONIC_TAR", "").strip()
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_file() else None


def ensure_dir(path: Path) -> Path:
    """Create a directory (and parents) if missing; return it."""
    path.mkdir(parents=True, exist_ok=True)
    return path
