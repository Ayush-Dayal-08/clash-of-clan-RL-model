"""Lazy loaders for the root repo's Windows-only helper modules.

The blueprint reuses, read-only:
  * ``human_mouse.py``      — ``wind_mouse_path, move_human, move_with_overshoot,
    fitts_law_duration, lognormal_delay, gaussian_jitter, drag_with_curve``
  * ``input_sender.py``     — ``send_click, get_screen_size, ...`` (Win32 SendInput)
  * ``anomaly_detector.py`` — window rect / focus / bounds / pixel probes / beeps
  * ``resource_tracker.py`` — ``capture_screen_rect, read_resource_numbers``

These modules import Win32 machinery at import time, so they can only load on
the Windows execution host.  On headless Linux every accessor raises
`RootModuleUnavailable` with the exact reason, and all ranked_rl callers either
inject fakes (tests) or run in dry-run mode.  Nothing in ranked_rl imports these
modules eagerly — this file is the single seam.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[1]

ROOT_MODULES = ("human_mouse", "input_sender", "anomaly_detector", "resource_tracker")
LAZY_INTERFACES = {
    "human_mouse": ("wind_mouse_path", "move_human", "move_with_overshoot",
                    "fitts_law_duration", "lognormal_delay", "gaussian_jitter",
                    "drag_with_curve"),
    "input_sender": ("get_screen_size", "get_cursor_pos", "set_cursor_pos",
                     "mouse_down", "mouse_up", "send_click", "send_double_click",
                     "send_right_click", "send_key_esc", "send_hotkey_ctrl_minus",
                     "send_hotkey_ctrl_plus", "send_mouse_wheel", "send_custom_hotkey"),
    "anomaly_detector": ("find_bluestacks_window", "get_window_rect", "get_bluestacks_rect",
                         "is_bluestacks_running", "check_bluestacks_focus",
                         "focus_bluestacks_window", "check_screen_bounds",
                         "get_pixel_color", "rgb_to_hsv", "sample_patch_dominant_color",
                         "beep_warning", "beep_critical", "beep_info", "beep_success"),
    "resource_tracker": ("capture_screen_rect", "read_resource_numbers"),
}


class RootModuleUnavailable(RuntimeError):
    """A root Windows helper cannot load on this machine (headless CI, Linux)."""


def load(module_name: str) -> ModuleType:
    """Import one root helper module by name (Windows host only, lazy)."""
    if module_name not in ROOT_MODULES:
        raise RootModuleUnavailable(f"unknown root module: {module_name!r}")
    if sys.platform != "win32":
        raise RootModuleUnavailable(
            f"root module `{module_name}` is Windows-only (imports Win32/ctypes); "
            f"current platform is {sys.platform}. Use injected adapters or dry-run mode.")
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    try:
        return importlib.import_module(module_name)
    except Exception as error:  # noqa: BLE001 - report the real cause
        raise RootModuleUnavailable(
            f"failed to import root module `{module_name}`: {error}") from error


def human_mouse() -> ModuleType:
    return load("human_mouse")


def input_sender() -> ModuleType:
    return load("input_sender")


def anomaly_detector() -> ModuleType:
    return load("anomaly_detector")


def resource_tracker() -> ModuleType:
    return load("resource_tracker")


def verify_interfaces() -> dict:
    """Static check that the root files expose the interfaces ranked_rl reuses.

    Never imports the modules — parses their source with ``ast`` so it runs
    headlessly.  Used by Phase 0 diagnostics and the dry-run tests.
    """
    import ast

    report = {}
    for module_name, names in LAZY_INTERFACES.items():
        path = REPO_ROOT / f"{module_name}.py"
        defined = set()
        if path.is_file():
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
                for node in tree.body:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        defined.add(node.name)
            except SyntaxError:
                pass
        missing = [name for name in names if name not in defined]
        report[module_name] = {"file_present": path.is_file(),
                               "missing_interfaces": missing,
                               "verified_count": len(names) - len(missing)}
    return report
