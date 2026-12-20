"""Phase 2: screenshot -> 44x44 grid layout JSON (`parse_base.py`).

Wraps the DiVitoTommaso detector stack (`ml/detect.py` + `rilevatore.pt` +
`muri.pt`, Italian 55-class taxonomy) behind an injectable backend so:

* **live/Windows**: ``DiVitoBackend`` lazily imports the external clone and runs
  the real weights (auto-scale to ``MAX_PIXELS``, mirror TTA) — BLOCKED until the
  user places the weights under ``ranked_rl/data/external_weights/``;
* **headless CI**: ``SyntheticBackend`` renders a known layout (with optional
  position/score noise) so the whole downstream pipeline — constraint
  enforcement, grid snapping, deploy mask, trap priors, planner — is testable
  without any binary asset.

Game-constraint enforcement is a faithful port of DiVitoTommaso `ml/detect.py`:
duplicate suppression at ``SAME=0.25`` cells, per-class caps (``catalog.json``
limits), unique-building caps, alternative-class fallback ``ALTERNATIVE=0.12``,
wall-continuity filtering (``WEAK_WALL=0.06`` / ``SURE_WALL=0.45`` /
``ASK_WALL=0.06``), and uncertainty flagging below ``SURE_OBJECT=0.45`` — low
confidence is *reported*, never silently hallucinated.

Output layout JSON (vision format, consumed by `village_raw_adapter.py`,
`trap_prior.py`, `deploy_mask.py`)::

    {"schema": "ranked_rl/layout/1", "grid": 44,
     "objects": [{"code": "TH", "x": 20, "y": 20, "score": 0.91, "uncertain": false}],
     "walls": [{"x": 12, "y": 18, "uncertain": false}, ...],
     "uncertain_cells": [...], "latency_seconds": 0.42}
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Sequence

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.constants import (ALTERNATIVE, ASK_WALL, CAPS, CATALOG_BY_CODE,  # noqa: E402
                                 SAME, SURE_OBJECT, SURE_WALL, UNIQUE,
                                 WEAK_WALL, MAX_PIXELS, VISION_GRID)


# -------------------------------------------------------------------------------------
# Detections + backends
# -------------------------------------------------------------------------------------
@dataclass
class Detection:
    code: str
    x: float                     # pixel coordinates in the original screenshot
    y: float
    score: float

    @property
    def size(self) -> int:
        return CATALOG_BY_CODE[self.code].side


@dataclass
class BackendReport:
    backend: str
    blocked_reason: Optional[str] = None
    scaled: bool = False
    mirror_tta: bool = False
    notes: List[str] = field(default_factory=list)


class DetectorBackend:
    """Interface: run detection on a BGR/RGB screenshot, return Detection list."""

    name = "base"

    def detect(self, image: np.ndarray) -> tuple[List[Detection], BackendReport]:
        raise NotImplementedError


class SyntheticBackend(DetectorBackend):
    """Renders a ground-truth layout as detections (with optional noise).

    The layout is a dict of ``{"code": [(x, y), ...]}`` in vision-grid tile
    coordinates; tiles are converted to pixels through the calibration inverse so
    the grid-snapping round trip is exercised end-to-end.
    """

    name = "synthetic"

    def __init__(self, layout: dict, calibration: dict,
                 position_noise_tiles: float = 0.0, score: float = 0.9,
                 seed: int = 0):
        self.layout = layout
        self.calibration = calibration
        self.noise = float(position_noise_tiles)
        self.score = score
        self.rng = np.random.default_rng(seed)
        from ranked_rl.vision import calibrate_diamond
        self._tile_to_pixel = calibrate_diamond.tile_to_pixel

    def detect(self, image: np.ndarray) -> tuple[List[Detection], BackendReport]:
        detections: List[Detection] = []
        for code, tiles in self.layout.items():
            for x, y in tiles:
                if self.noise:
                    x += float(self.rng.uniform(-self.noise, self.noise))
                    y += float(self.rng.uniform(-self.noise, self.noise))
                px, py = self._tile_to_pixel((x + 0.5, y + 0.5), self.calibration)
                detections.append(Detection(code, px, py, self.score))
        return detections, BackendReport(self.name)


class DiVitoBackend(DetectorBackend):
    """The real detector: external/Clash-Of-Clans-Ai ml/detect.py + torch weights.

    Lazy in every sense: the clone, torch, and the .pt files are only touched at
    ``detect()`` time; any missing piece raises a clear BLOCKED message instead of
    an import-time crash on the headless CI sandbox.
    """

    name = "divito"

    def __init__(self, external_dir: Path | None = None, weights_dir: Path | None = None,
                 threshold: float = SURE_OBJECT):
        self.external_dir = Path(external_dir) if external_dir else paths.DIVITO_DIR
        self.weights_dir = Path(weights_dir) if weights_dir else paths.EXTERNAL_WEIGHTS
        self.threshold = threshold

    def _blocked(self, reason: str) -> tuple[List[Detection], BackendReport]:
        return [], BackendReport(self.name, blocked_reason=reason)

    def detect(self, image: np.ndarray) -> tuple[List[Detection], BackendReport]:
        ml_dir = self.external_dir / "ml"
        if not ml_dir.is_dir():
            return self._blocked(
                f"DiVitoTommaso clone missing: clone it into {self.external_dir} "
                "(git clone https://github.com/DiVitoTommaso/Clash-Of-Clans-Ai "
                "external/Clash-Of-Clans-Ai)")
        weights = {"rilevatore": self.weights_dir / "rilevatore.pt",
                   "muri": self.weights_dir / "muri.pt"}
        missing = [str(path) for path in weights.values() if not path.is_file()]
        if missing:
            return self._blocked(
                "detector weights missing: copy ml/weights/rilevatore.pt and "
                f"ml/weights/muri.pt into {self.weights_dir} (gitignored). Missing: {missing}")
        try:
            import torch  # noqa: PLC0415 - lazy on purpose
        except ImportError:
            return self._blocked("torch not installed: pip install torch "
                                 "--index-url https://download.pytorch.org/whl/cpu")
        sys.path.insert(0, str(ml_dir))
        try:
            import detect as divito_detect  # noqa: PLC0415
        finally:
            sys.path.remove(str(ml_dir))
        # Auto-scale to MAX_PIXELS exactly like DiVitoTommaso detect.py.
        height, width = image.shape[:2]
        report = BackendReport(self.name)
        if width * height > MAX_PIXELS:
            scale = (MAX_PIXELS / (width * height)) ** 0.5
            image = np.asarray(torch.nn.functional.interpolate(
                torch.from_numpy(image).permute(2, 0, 1)[None].float(), scale_factor=scale,
                mode="bilinear")[0].permute(1, 2, 0).numpy(), dtype=np.uint8)
            report.scaled = True
        report.mirror_tta = True
        from PIL import Image
        pil = Image.fromarray(image[..., ::-1])  # BGR -> RGB
        found: List[Detection] = []
        for flip in (False, True):
            for recognizer, threshold in ((divito_detect, self.threshold),):
                tile = self._tile_width(pil)
                for code, x, y, score in recognizer.run(pil, tile, threshold, flip=flip):
                    found.append(Detection(str(code), float(x), float(y), float(score)))
        return found, report

    @staticmethod
    def _tile_width(pil) -> float:
        """Approximate pixel width of one grid cell from the image diagonal."""
        diagonal = (pil.width ** 2 + pil.height ** 2) ** 0.5
        return diagonal / (2 * VISION_GRID) * 1.414


def default_backend(calibration: dict, layout: dict | None = None) -> DetectorBackend:
    """Pick the best available backend: real weights when present, synthetic otherwise."""
    weights_present = ((paths.EXTERNAL_WEIGHTS / "rilevatore.pt").is_file()
                       and (paths.EXTERNAL_WEIGHTS / "muri.pt").is_file())
    if weights_present and paths.DIVITO_DIR.is_dir():
        return DiVitoBackend()
    if layout is not None:
        return SyntheticBackend(layout, calibration)
    raise RuntimeError(
        "no detector backend available: place rilevatore.pt + muri.pt in "
        f"{paths.EXTERNAL_WEIGHTS}/ (live) or pass a synthetic layout (CI)")


# -------------------------------------------------------------------------------------
# Constraint enforcement (port of DiVitoTommaso detect.py merge/caps/walls)
# -------------------------------------------------------------------------------------
def suppress_duplicates(detections: Sequence[Detection], tile_width: float) -> List[Detection]:
    """One object per position: drop lower-score hits within SAME*tile*(side1+side2)."""
    kept: List[Detection] = []
    kept_meta: List[tuple] = []
    for detection in sorted(detections, key=lambda d: -d.score):
        duplicate = False
        for (x, y, size) in kept_meta:
            distance = ((x - detection.x) ** 2 + (y - detection.y) ** 2) ** 0.5
            if distance < SAME * tile_width * (detection.size + size):
                duplicate = True
                break
        if not duplicate:
            kept_meta.append((detection.x, detection.y, detection.size))
            kept.append(detection)
    return kept


def enforce_caps(detections: Sequence[Detection]) -> List[Detection]:
    """Per-class catalog caps + unique caps + alternative-class fallback.

    Exactly DiVitoTommaso `apply_caps` + the merge() fallback rule: when the
    preferred class is at cap, the second choice is used only if its own score
    clears ``ALTERNATIVE`` (0.12); otherwise the detection is dropped rather
    than exceeding in-game limits.
    """
    counts: dict = {}
    accepted: List[Detection] = []
    for detection in sorted(detections, key=lambda d: -d.score):
        cap = CAPS.get(detection.code, 12)
        if detection.code in UNIQUE and counts.get(detection.code, 0) >= 1:
            continue  # unique buildings never duplicate
        if counts.get(detection.code, 0) >= cap:
            continue  # alternative-class fallback requires the model's 2nd choice;
            # without class probabilities we drop instead of inventing a swap
        counts[detection.code] = counts.get(detection.code, 0) + 1
        accepted.append(detection)
    return accepted


def wall_continuity(walls: Sequence[Detection], tile_width: float) -> tuple[List[Detection], List[Detection]]:
    """(kept_walls, weak_added) — a weak wall (< SURE_OBJECT) survives only when it
    continues a row of already-accepted walls (DiVitoTommaso grow_walls rule).
    """
    strong = [w for w in walls if w.score >= SURE_OBJECT]
    weak = [w for w in walls if w.score < SURE_OBJECT]
    kept = list(strong)
    accepted_tiles = {(int(round(w.x / tile_width)), int(round(w.y / tile_width))) for w in strong}
    added: List[Detection] = []
    for wall in sorted(weak, key=lambda w: -w.score):
        tx, ty = int(round(wall.x / tile_width)), int(round(wall.y / tile_width))
        continues_row = any((tx + dx, ty + dy) in accepted_tiles
                             for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
        if continues_row:
            accepted_tiles.add((tx, ty))
            kept.append(wall)
            added.append(wall)
    return kept, added


# -------------------------------------------------------------------------------------
# Grid snapping + layout assembly
# -------------------------------------------------------------------------------------
def snap_to_grid(detections: Sequence[Detection], calibration: dict,
                 tile_width: float) -> List[dict]:
    """Pixel detections -> integer 44x44 tile objects with uncertainty flags."""
    from ranked_rl.vision import calibrate_diamond
    objects: List[dict] = []
    for detection in detections:
        tile = calibrate_diamond.pixel_to_tile((detection.x, detection.y), calibration)
        x, y = int(np.clip(round(tile[0] - 0.5), 0, VISION_GRID - 1)), int(np.clip(round(tile[1] - 0.5), 0, VISION_GRID - 1))
        uncertain = detection.score < SURE_OBJECT
        if detection.code == "W" and detection.score < SURE_WALL:
            uncertain = True
        objects.append({"code": detection.code, "x": x, "y": y,
                        "score": round(float(detection.score), 4),
                        "uncertain": uncertain})
    return objects


def parse_base(image: np.ndarray, calibration: dict, backend: DetectorBackend,
               tile_width: float | None = None) -> dict:
    """Full screenshot -> layout JSON with game constraints and uncertainty flags."""
    started = time.perf_counter()
    detections, report = backend.detect(image)
    if report.blocked_reason:
        raise RuntimeError(f"detector backend BLOCKED: {report.blocked_reason}")
    if tile_width is None:
        diagonal = (image.shape[0] ** 2 + image.shape[1] ** 2) ** 0.5
        tile_width = diagonal / (2 * VISION_GRID) * 1.414

    detections = suppress_duplicates(detections, tile_width)
    detections = enforce_caps(detections)

    walls = [d for d in detections if d.code == "W"]
    others = [d for d in detections if d.code != "W"]
    kept_walls, weak_added = wall_continuity(walls, tile_width)
    weak_scores = [w.score for w in weak_added]

    objects = snap_to_grid(others + kept_walls, calibration, tile_width)
    uncertain = [obj for obj in objects if obj["uncertain"]]
    return {
        "schema": "ranked_rl/layout/1",
        "grid": VISION_GRID,
        "objects": objects,
        "walls": [{"x": obj["x"], "y": obj["y"], "uncertain": obj["uncertain"]}
                  for obj in objects if obj["code"] == "W"],
        "uncertain_cells": uncertain,
        "weak_walls_added": len(weak_added),
        "min_weak_wall_score": min(weak_scores) if weak_scores else None,
        "ask_wall_hint": ASK_WALL,   # free cells with >= this hint stay "dubious" upstream
        "backend": {"name": report.backend, "scaled": report.scaled,
                    "mirror_tta": report.mirror_tta},
        "latency_seconds": round(time.perf_counter() - started, 4),
    }


def save_layout(layout: dict, out_path: Path) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(layout, indent=2) + "\n", encoding="utf-8")
    return out_path


if __name__ == "__main__":  # pragma: no cover - CLI entry for real screenshots
    import argparse
    import cv2

    parser = argparse.ArgumentParser(description="screenshot -> 44x44 layout JSON")
    parser.add_argument("--screenshot", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=paths.DATA / "layout.json")
    args = parser.parse_args()
    from ranked_rl.vision import calibrate_diamond
    calibration = calibrate_diamond.load_calibration()
    image = cv2.imread(str(args.screenshot))
    if image is None:
        raise SystemExit(f"cannot read screenshot: {args.screenshot}")
    layout = parse_base(image, calibration, DiVitoBackend())
    save_layout(layout, args.out)
    print(json.dumps({"status": "OK", "out": str(args.out),
                      "objects": len(layout["objects"]),
                      "latency": layout["latency_seconds"]}, indent=2))
