"""Phase 2: deployable-tile mask — NathanNT halo rule ∩ Klaussss27 red-edge flood fill.

Two independent deployability sources intersect into the **safe deployable tiles**:

1. ``deployable(scene, x, y)`` — exact port of NathanNT
   `tools/village-viewer/attack_plan.py`: a tile is blocked when any
   deployment-blocking object covers it with a **1-tile exclusion halo**
   (``x - 1 <= px < x + width + 1``).
2. The Klaussss27 `deployment_map.py` observed-red-edge exterior flood fill:
   the red boundary line around the playable area is detected via HSV masks +
   Hough staircases, free space is flood-filled from the image corners, and the
   component containing the corners is the *exterior* (legal drop zone).

A tile is **safe** only when both agree — zero illegal deployable tiles is the
Phase 2 gate, enforced in `tests/test_homography_and_mask.py`.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants  # noqa: E402

GridXY = tuple[float, float]


@dataclass
class SceneObject:
    """One layout object in vision-grid tile coordinates (top-left corner)."""
    code: str
    x: int
    y: int
    width: int = 1
    height: int = 1
    blocks_deployment: bool = True

    @classmethod
    def from_code(cls, code: str, x: int, y: int) -> "SceneObject":
        entry = constants.CATALOG_BY_CODE[code]
        # Traps never block deployment in-game (hidden or visible alike);
        # buildings, walls and the Town Hall do.
        blocks = code not in constants.TRAP_CODES and code != "GG"
        return cls(code, int(x), int(y), entry.side, entry.side, blocks)


def build_scene(objects: Iterable[SceneObject]) -> dict:
    """NathanNT attack_plan scene format: ``{"objects": [...]}`` with halo fields."""
    rows = []
    for item in objects:
        rows.append({"code": item.code, "x": item.x, "y": item.y,
                     "width": item.width, "height": item.height,
                     "blocksDeployment": item.blocks_deployment})
    return {"objects": rows}


def deployable(scene: dict, x: float, y: float) -> bool:
    """Exact NathanNT rule: no blocking object covers (x, y) with its 1-tile halo."""
    return not any(
        item["blocksDeployment"] and item["x"] - 1 <= x < item["x"] + (item["width"] or 1) + 1
        and item["y"] - 1 <= y < item["y"] + (item["height"] or 1) + 1
        for item in scene["objects"]
    )


def grid_deploy_mask(objects: Sequence[SceneObject],
                     grid: int = constants.VISION_GRID) -> np.ndarray:
    """44x44 bool mask of NathanNT-deployable tile centres (+0.5 offsets)."""
    scene = build_scene(objects)
    mask = np.zeros((grid, grid), dtype=bool)
    for y in range(grid):
        for x in range(grid):
            mask[y, x] = deployable(scene, x + 0.5, y + 0.5)
    return mask


# -------------------------------------------------------------------------------------
# Klaussss27 red-edge exterior flood fill (port of deployment_map.py)
# -------------------------------------------------------------------------------------
RED_LOW_A, RED_HIGH_A = (0, 110, 35), (27, 255, 255)
RED_LOW_B, RED_HIGH_B = (170, 110, 65), (179, 255, 235)
STAIRCASE_DY_DX = (0.65, 0.85)


def red_edge_mask(rgb: np.ndarray) -> np.ndarray:
    """Observed red boundary pixels (HSV union + 3x3 dilate + 5x5 close)."""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    red = cv2.inRange(hsv, np.array(RED_LOW_A), np.array(RED_HIGH_A))
    red |= cv2.inRange(hsv, np.array(RED_LOW_B), np.array(RED_HIGH_B))
    edge = cv2.dilate(red, np.ones((3, 3), np.uint8))
    edge = cv2.morphologyEx(edge, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    lines = cv2.HoughLinesP(red, 1, np.pi / 360, threshold=20, minLineLength=25, maxLineGap=18)
    if lines is not None:
        for ax, ay, bx, by in lines.reshape(-1, 4):
            dx, dy = abs(int(bx) - int(ax)), abs(int(by) - int(ay))
            if dx and STAIRCASE_DY_DX[0] <= dy / dx <= STAIRCASE_DY_DX[1]:
                cv2.line(edge, (ax, ay), (bx, by), 255, 5)
    return edge


@dataclass
class BoundaryRegions:
    inside: np.ndarray    # interior (forbidden) free pixels
    outside: np.ndarray   # exterior (legal drop zone) free pixels
    edge: np.ndarray      # detected boundary pixels


def exterior_flood_fill(rgb: np.ndarray, usable: np.ndarray | None = None,
                         edge_override: np.ndarray | None = None) -> BoundaryRegions:
    """Flood-fill free space from the image corners -> outside vs inside regions."""
    height, width = rgb.shape[:2]
    edge = edge_override if edge_override is not None else red_edge_mask(rgb)
    observed = edge != 0
    if usable is None:
        usable = np.ones((height, width), np.uint8)
    else:
        usable = usable.astype(np.uint8)
    edge = edge.copy()
    edge[usable == 0] = 255          # occluded UI is impassable, not a gap
    free = (edge == 0).astype(np.uint8)
    _, labels = cv2.connectedComponents(free)
    corner_roles = set()
    for px, py in ((0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1)):
        corner_roles.add(int(labels[py, px]))
    corner_roles.discard(0)
    for py in range(0, height, 40):
        for px in (0, width - 1):
            if usable[py, px] and labels[py, px]:
                corner_roles.add(int(labels[py, px]))
    outside = np.isin(labels, list(corner_roles)) & (free != 0)
    inside = (free != 0) & ~outside & (usable != 0)
    return BoundaryRegions(inside=inside, outside=outside, edge=observed)


def pixel_outside_to_grid_mask(outside: np.ndarray, calibration: dict,
                               grid: int = constants.VISION_GRID,
                               stride: int = 8) -> np.ndarray:
    """Sample exterior pixels and mark their 44x44 tiles as observed-deployable."""
    height, width = outside.shape
    mask = np.zeros((grid, grid), dtype=bool)
    from ranked_rl.vision import calibrate_diamond  # local import avoids cycles
    for py in range(0, height, stride):
        for px in range(0, width, stride):
            if not outside[py, px]:
                continue
            tile = calibrate_diamond.pixel_to_tile((float(px), float(py)), calibration)
            tx, ty = int(tile[0]), int(tile[1])
            if 0 <= tx < grid and 0 <= ty < grid:
                mask[ty, tx] = True
    return mask


@dataclass
class DeployResult:
    mask: np.ndarray                 # 44x44 safe deployable tiles
    nathannt_mask: np.ndarray
    observed_mask: np.ndarray | None = None
    problems: list[str] = field(default_factory=list)


def safe_deploy_mask(objects: Sequence[SceneObject], calibration: dict,
                      screenshot_rgb: np.ndarray | None = None,
                      grid: int = constants.VISION_GRID) -> DeployResult:
    """Intersection of the NathanNT halo rule and the observed red-edge exterior.

    When ``screenshot_rgb`` is None (headless pipeline tests), the observed mask is
    skipped and only the rule-based mask gates deployability.
    """
    nathannt = grid_deploy_mask(objects, grid)
    observed = None
    problems: list[str] = []
    if screenshot_rgb is not None:
        regions = exterior_flood_fill(screenshot_rgb)
        observed = pixel_outside_to_grid_mask(regions.outside, calibration, grid)
        # Safe tiles must be legal per the NathanNT rule AND (when observed) exterior.
        combined = nathannt & observed
        if not combined.any():
            problems.append("no safe deployable tile: rule and observation disagree")
    else:
        combined = nathannt.copy()
    return DeployResult(mask=combined, nathannt_mask=nathannt, observed_mask=observed,
                        problems=problems)


def zero_illegal_tiles(objects: Sequence[SceneObject], mask: np.ndarray) -> bool:
    """Phase 2 gate helper: no masked tile may lie inside a building/halo."""
    scene = build_scene(objects)
    for y in range(constants.VISION_GRID):
        for x in range(constants.VISION_GRID):
            if mask[y, x] and not deployable(scene, x + 0.5, y + 0.5):
                return False
    return True
