#!/usr/bin/env python3
"""Import real TH16-TH17 layouts from DiVito's layouts.json and extra_shots/.

Converts vision-grid objects into NathanNT-compatible layout JSONs with real
APK GlobalIDs (so train_overnight.py applies TH-capped defense levels and D4
rotations identically to NathanNT example villages), verifies every layout in
live libg.so when --verify-native is passed, and saves into gitignored
ranked_rl/data/extra_layouts/.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.brain import train_overnight  # noqa: E402
from ranked_rl.vision import id_adapter, parse_base  # noqa: E402

SKIP_CODES = frozenset({"HB"})  # Hero banners are non-building markers


def _to_native_objects(raw_items: list, apk_meta: Dict[int, dict]) -> List[dict]:
    """Convert vision-grid objects ([code, x, y] or dicts) to NathanNT objects."""
    objs: List[dict] = []
    seen_unique = set()
    for item in raw_items:
        if isinstance(item, (list, tuple)) and len(item) >= 3:
            code, gx, gy = str(item[0]), int(item[1]), int(item[2])
        elif isinstance(item, dict):
            code, gx, gy = str(item.get("code", "")), int(item.get("x", 0)), int(item.get("y", 0))
        else:
            continue
        if not code or code in SKIP_CODES:
            continue
        gid = id_adapter.resolve_global_id(code)
        if gid is None or gid == 94_000_000:
            continue
        if code in constants.UNIQUE:
            if code in seen_unique:
                continue
            seen_unique.add(code)
        meta = apk_meta.get(gid, {"w": 1, "h": 1, "table": "buildings"})
        table = "traps" if code in constants.TRAP_CODES else meta.get("table", "buildings")
        nx = max(0, min(constants.BATTLE_MAP - meta["w"], gx + constants.GRID_OFFSET))
        ny = max(0, min(constants.BATTLE_MAP - meta["h"], gy + constants.GRID_OFFSET))
        objs.append({"data": {"global_id": gid, "table": table},
                     "x": nx, "y": ny, "code": code})
    return objs


def _save_layout(out_dir: Path, layout_id: str, th_level: int,
                 objs: List[dict], source: str) -> Optional[Path]:
    th_cnt = sum(1 for o in objs if o["code"] == "TH")
    if th_cnt != 1 or len(objs) < 80:
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / f"{layout_id}.json"
    payload = {"id": layout_id, "source": source,
               "town_hall_level": th_level, "objects": objs}
    dst.write_text(json.dumps(payload), encoding="utf-8")
    return dst


def import_divito_json(out_dir: Path, apk_meta: Dict[int, dict]) -> List[Path]:
    src = paths.DIVITO_DIR / "data" / "real" / "layouts.json"
    if not src.is_file():
        print(f"[import] DiVito layouts.json not found at {src}")
        return []
    raw = json.loads(src.read_text(encoding="utf-8"))
    saved: List[Path] = []
    for name, items in sorted(raw.items()):
        stem = Path(name).stem  # e.g. th17_defence_85
        th = 17 if stem.startswith("th17") else (16 if stem.startswith("th16") else 17)
        objs = _to_native_objects(items, apk_meta)
        p = _save_layout(out_dir, f"divito_{stem}", th, objs, "divito_layouts_json")
        if p:
            saved.append(p)
    print(f"[import] DiVito layouts.json -> {len(saved)} layouts saved")
    return saved


def parse_extra_shots(shots_dir: Path, out_dir: Path, apk_meta: Dict[int, dict],
                      limit: int = 0) -> List[Path]:
    import cv2  # noqa: PLC0415

    images = sorted(p for p in shots_dir.iterdir()
                    if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))
    if limit > 0:
        images = images[:limit]
    todo = [p for p in images if not (out_dir / f"web_{p.stem}.json").is_file()]
    print(f"[import] extra_shots={len(images)}, new_to_parse={len(todo)}")
    if not todo:
        return []
    backend = parse_base.DiVitoBackend(tta=False, wall_cap=325, detect_traps=False)
    saved: List[Path] = []
    t0 = time.perf_counter()
    for idx, img_path in enumerate(todo, 1):
        img = cv2.imread(str(img_path))
        if img is None:
            print(f"  [{idx}/{len(todo)}] skip unreadable {img_path.name}")
            continue
        it0 = time.perf_counter()
        try:
            res = parse_base.parse_base(img, {}, backend)
        except Exception as err:
            print(f"  [{idx}/{len(todo)}] err {img_path.name}: {err}")
            continue
        objs = _to_native_objects(res.get("objects", []), apk_meta)
        th = 17
        for cand_th in (19, 18, 17, 16, 15, 14):
            if f"th{cand_th}" in img_path.stem.lower():
                th = cand_th
                break
        p = _save_layout(out_dir, f"web_{img_path.stem}", th, objs, f"extra_shots/{img_path.name}")
        dt = time.perf_counter() - it0
        if p:
            saved.append(p)
            print(f"  [{idx}/{len(todo)}] OK {img_path.name}: {len(objs)} objs ({dt:.1f}s)", flush=True)
        else:
            print(f"  [{idx}/{len(todo)}] DROP {img_path.name}: {len(objs)} objs ({dt:.1f}s)", flush=True)
    print(f"[import] parsed {len(saved)}/{len(todo)} new layouts in {time.perf_counter()-t0:.1f}s")
    return saved


def verify_native(out_dir: Path, apk_meta: Dict[int, dict]) -> int:
    from ranked_rl.brain import v2_strategy  # noqa: PLC0415
    from ranked_rl.sim import engine_client  # noqa: PLC0415

    files = sorted(out_dir.glob("*.json"))
    if not files:
        return 0
    army = train_overnight.load_training_army(include_loadout=True)
    genome = v2_strategy.default_genome()
    scen = engine_client.RobustScenario(castle=[], traps=[], wake_delay={},
                                        drop_jitter_tiles=0, timing_jitter_seconds=0, rng_seed=1)
    backend = engine_client.NativeReplayPoolBackend(
        workers=1, worker_command=engine_client.windows_docker_worker_command())
    ok, bad = 0, []
    try:
        for fpath in files:
            data = json.loads(fpath.read_text(encoding="utf-8"))
            layout = train_overnight.prepare_layout(data, orient=0, defense_scale=1.0, apk_meta=apk_meta)
            doc = v2_strategy.make_document(genome, layout, army, town_hall_level=data["town_hall_level"])
            try:
                r = backend.simulate(doc, scen, None)
                if r.destruction >= 0.0:
                    ok += 1
                else:
                    bad.append(fpath)
            except Exception as err:
                print(f"  [verify] FAIL {fpath.name}: {err}", flush=True)
                bad.append(fpath)
    finally:
        backend.close()
    for fpath in bad:
        fpath.unlink(missing_ok=True)
    print(f"[verify] native libg.so OK={ok}, dropped={len(bad)}")
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shots-dir", type=Path, default=paths.DATA / "extra_shots")
    parser.add_argument("--out-dir", type=Path, default=paths.DATA / "extra_layouts")
    parser.add_argument("--skip-divito", action="store_true")
    parser.add_argument("--skip-shots", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--verify-native", action="store_true")
    args = parser.parse_args(argv)

    apk_meta = train_overnight.load_apk_building_meta()
    if not args.skip_divito:
        import_divito_json(args.out_dir, apk_meta)
    if not args.skip_shots and args.shots_dir.is_dir():
        parse_extra_shots(args.shots_dir, args.out_dir, apk_meta, limit=args.limit)
    if args.verify_native:
        verify_native(args.out_dir, apk_meta)
    total = len(list(args.out_dir.glob("*.json"))) if args.out_dir.is_dir() else 0
    print(f"[import] TOTAL extra_layouts ready: {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
