"""Compact coordinated-entry strategy brain (v2) for TH14-TH19 attacks.

Replaces uncoordinated 12,965-weight per-group corner splitting with a 38-gene
interpretable policy in [0, 1]^38 supporting both the locked Thrower + 11 Totem
Spell + Dragon Duke army (learnable Warden Smash vs Queen Walk + Balloon mine
sweeps) and legacy Root Rider ground armies across any D4 orientation.
"""

from __future__ import annotations

import copy
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.brain import neuro_policy  # noqa: E402

# Real GlobalIDs verified against Clash.apk 19.32.4 and config/village_raw_data.json.
# Levels are always read dynamically from village_raw_data.json (never fabricated).
DEFAULT_EQUIP_IDS: Dict[int, Tuple[int, int]] = {
    28_000_000: (90_000_010, 90_000_014),  # BK: Giant Gauntlet + Spiky Ball
    28_000_001: (90_000_048, 90_000_015),  # AQ: Action Figure + Frozen Arrow
    28_000_002: (90_000_022, 90_000_005),  # GW: Fireball + Life Gem
    28_000_004: (90_000_040, 90_000_013),  # RC: Electro Boots + Rocket Spear
    28_000_007: (90_000_060, 90_000_052),  # Dragon Duke: Draconic Counter + Fire Heart
}
DEFAULT_PET_IDS: Dict[int, int] = {
    28_000_000: 73_000_004,  # BK: Phoenix
    28_000_001: 73_000_003,  # AQ: Unicorn
    28_000_002: 73_000_009,  # GW: Frosty
    28_000_004: 73_000_004,  # RC: Phoenix
    28_000_007: 73_000_010,  # Dragon Duke: Spirit Fox
}

KEY_DEFENSE_CODES = frozenset(constants.KEY_TARGET_CODES) | frozenset({"XB", "RI", "MA", "SW"})
TANK_ORDER = (4_000_110, 4_000_053, 4_000_095, 4_000_132)  # Root Rider, Yeti, ET, Thrower
HEALER_ID = 4_000_007
WB_ID = 4_000_004
ARCHER_ID = 4_000_001
BALLOON_ID = 4_000_005
HEADHUNTER_ID = 4_000_082
SPELL_RAGE = 26_000_002
SPELL_FREEZE = 26_000_005
SPELL_POISON = 26_000_009
SPELL_EQ = 26_000_010
SPELL_INVIS = 26_000_035
SPELL_OVERGROWTH = 26_000_070
SPELL_TOTEM = 26_000_120
BK_ID, AQ_ID, GW_ID, RC_ID, DD_ID = 28_000_000, 28_000_001, 28_000_002, 28_000_004, 28_000_007

# (name, lo, hi, default)
GENE_SPEC: Tuple[Tuple[str, float, float, float], ...] = (
    # Entry zone selection (scores all 24 border zones)
    ("w_th_dist", 0.0, 4.0, 2.5),
    ("w_def_threat", -3.0, 3.0, -0.5),
    ("w_wall_density", -2.0, 2.0, -0.3),
    ("zone_shift", -3.0, 3.0, 0.0),
    # Funnel & formation
    ("funnel_offset", 3.5, 9.5, 6.5),
    ("funnel_delay", 0.0, 4.0, 2.0),
    ("push_spread", 0.5, 2.6, 1.1),
    ("wb_offset", -3.0, 3.0, 0.0),
    # Coordinated wave delays (seconds after main tanks start)
    ("yeti_delay", 0.1, 4.0, 1.0),
    ("et_delay", 0.2, 4.5, 1.8),
    ("siege_delay", 0.2, 5.5, 2.2),
    ("hero_delay", 0.2, 6.5, 2.8),
    ("healer_delay", 0.5, 8.0, 1.2),
    ("wb_delay", 0.0, 7.0, 4.5),
    # Hero ability delays (seconds after each hero deploys)
    ("bk_abil_dt", 2.0, 35.0, 9.0),
    ("aq_abil_dt", 2.0, 45.0, 16.0),
    ("gw_abil_dt", 1.0, 30.0, 10.0),
    ("rc_abil_dt", 2.0, 40.0, 12.0),
    # Spells (fractional progress along anchor -> TH line + seconds after push)
    ("eq_frac", 0.25, 0.90, 0.52),
    ("eq_dt", -2.0, 10.0, -1.0),
    ("rage1_frac", 0.20, 0.75, 0.48),
    ("rage1_dt", 2.0, 18.0, 6.5),
    ("rage2_frac", 0.55, 1.05, 0.92),
    ("rage2_dt", 8.0, 32.0, 15.0),
    ("freeze1_dt", 5.0, 28.0, 12.0),
    ("freeze2_dt", 11.0, 42.0, 19.0),
    ("overgrowth_side", -10.0, 10.0, 6.5),
    ("overgrowth_dt", 2.0, 22.0, 8.5),
    ("invis_frac", 0.45, 1.05, 0.85),
    ("invis1_dt", 8.0, 38.0, 18.0),
    ("invis2_dt", 14.0, 50.0, 24.0),
    ("poison_dt", 5.0, 28.0, 12.0),
    # Siege release (0 disables manual release; > 1.5 triggers at that dt after siege drop)
    ("siege_release_dt", 0.0, 35.0, 0.0),
    # Thrower + Totem Spell + Queen-Walk vs Warden-Smash controls
    ("walk_mode", 0.0, 1.0, 0.25),         # < 0.5 Warden Smash, >= 0.5 Queen Walk flank
    ("walk_delay", 4.0, 18.0, 9.0),        # funnel lead time when walk_mode >= 0.5
    ("totem_start_frac", 0.20, 0.60, 0.35),
    ("totem_span", 0.30, 0.85, 0.65),
    ("totem_gap", 2.0, 7.5, 4.5),
)
GENE_COUNT = len(GENE_SPEC)
GENE_NAMES = tuple(item[0] for item in GENE_SPEC)


def default_genome() -> np.ndarray:
    """Normalized [0, 1] vector matching GENE_SPEC defaults."""
    return np.array([(d - lo) / (hi - lo) for _, lo, hi, d in GENE_SPEC], dtype=np.float64)


def random_genome(rng: np.random.Generator) -> np.ndarray:
    return rng.uniform(0.0, 1.0, GENE_COUNT).astype(np.float64)


def decode_params(genome: np.ndarray) -> Dict[str, float]:
    g = np.clip(np.asarray(genome, dtype=np.float64), 0.0, 1.0)
    return {name: float(lo + g[i] * (hi - lo))
            for i, (name, lo, hi, _) in enumerate(GENE_SPEC)}


def mutate(genome: np.ndarray, rng: np.random.Generator, sigma: float = 0.14,
           reset_prob: float = 0.05) -> np.ndarray:
    child = np.asarray(genome, dtype=np.float64).copy()
    mask = rng.random(GENE_COUNT) < 0.45
    if not np.any(mask):
        mask[int(rng.integers(0, GENE_COUNT))] = True
    child[mask] += rng.normal(0.0, sigma, int(np.sum(mask)))
    resets = rng.random(GENE_COUNT) < reset_prob
    if np.any(resets):
        child[resets] = rng.uniform(0.0, 1.0, int(np.sum(resets)))
    return np.clip(child, 0.0, 1.0)


def crossover(a: np.ndarray, b: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    mask = rng.random(GENE_COUNT) < 0.5
    return np.where(mask, a, b).astype(np.float64)


def load_player_loadout(raw_path: Path | None = None) -> Tuple[Dict[int, dict], Dict[int, dict]]:
    """Read real owned equipment & pet levels from config/village_raw_data.json."""
    path = Path(raw_path) if raw_path else (paths.REPO_ROOT / "config" / "village_raw_data.json")
    if not path.is_file():
        return {}, {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}, {}
    eq = {int(r["data"]): {"id": int(r["data"]), "level": int(r["lvl"])}
          for r in raw.get("equipment", []) if r.get("data") and r.get("lvl", 0) > 0}
    pets = {int(r["data"]): {"id": int(r["data"]), "level": int(r["lvl"])}
            for r in raw.get("pets", []) if r.get("data") and r.get("lvl", 0) > 0}
    return eq, pets


def attach_player_loadout(army: dict, raw_path: Path | None = None) -> dict:
    """Attach player's real owned equipment & pets to the attacking heroes (no fabrication)."""
    out = copy.deepcopy(army)
    owned_eq, owned_pets = load_player_loadout(raw_path)
    if not owned_eq and not owned_pets:
        return out
    for hero in out.get("heroes", []):
        hid = int(hero["id"])
        if not hero.get("equipment") and hid in DEFAULT_EQUIP_IDS:
            pair = [dict(owned_eq[gid]) for gid in DEFAULT_EQUIP_IDS[hid] if gid in owned_eq]
            if pair:
                hero["equipment"] = pair
        if not hero.get("pet") and hid in DEFAULT_PET_IDS:
            pid = DEFAULT_PET_IDS[hid]
            if pid in owned_pets:
                hero["pet"] = dict(owned_pets[pid])
    return out


def _geometry_from_layout(layout: dict) -> Tuple[Tuple[float, float], List[Tuple[float, float, str]]]:
    """Extract Town Hall center and defense centers in 44x44 vision-grid coordinates."""
    objects = layout.get("objects", [])
    use_native = any(isinstance(o.get("data"), dict) for o in objects)
    offset = constants.GRID_OFFSET if use_native else 0.0
    th_xy: Optional[Tuple[float, float]] = None
    defenses: List[Tuple[float, float, str]] = []
    for obj in objects:
        code = obj.get("code", "")
        spec = constants.CATALOG_BY_CODE.get(code)
        half = (spec.side * 0.5) if spec else 1.5
        gx = float(obj.get("x", 0)) - offset + half
        gy = float(obj.get("y", 0)) - offset + half
        if code == "TH":
            th_xy = (gx, gy)
        if code in neuro_policy.DEFENSE_CODES:
            defenses.append((gx, gy, code))
    if th_xy is None:
        th_xy = (22.0, 22.0)
    return th_xy, defenses


def _choose_zone(params: Dict[str, float], context: dict) -> int:
    sectors = np.asarray(context["sectors"], dtype=np.float64)  # (24, 4): [threat, nearest, wall, dist_th]
    scores = (
        -params["w_th_dist"] * sectors[:, 3]
        + params["w_def_threat"] * sectors[:, 0]
        + params["w_wall_density"] * sectors[:, 2]
    )
    base_idx = int(np.argmax(scores))
    shift = int(round(params["zone_shift"]))
    return (base_idx + shift) % len(constants.ZONES)


def _clamp_spell(x: float, y: float) -> Tuple[float, float]:
    return (float(np.clip(x, 0.0, constants.VISION_GRID - 1.0)),
            float(np.clip(y, 0.0, constants.VISION_GRID - 1.0)))


def _pick_key_defenses(th_xy: Tuple[float, float], ax: float, ay: float,
                       defenses: List[Tuple[float, float, str]], k: int = 2) -> List[Tuple[float, float]]:
    if not defenses:
        return [th_xy] * k
    key = [(dx, dy) for dx, dy, code in defenses if code in KEY_DEFENSE_CODES] or [
        (dx, dy) for dx, dy, _ in defenses]
    # Prefer core defenses closest to the midpoint between entry and TH.
    mx, my = (ax + th_xy[0]) * 0.5, (ay + th_xy[1]) * 0.5
    key.sort(key=lambda pt: math.hypot(pt[0] - mx, pt[1] - my) * 0.6 + math.hypot(pt[0] - th_xy[0], pt[1] - th_xy[1]) * 0.4)
    chosen: List[Tuple[float, float]] = []
    for pt in key:
        if all(math.hypot(pt[0] - c[0], pt[1] - c[1]) >= 2.5 for c in chosen):
            chosen.append(pt)
            if len(chosen) >= k:
                break
    while len(chosen) < k:
        chosen.append(th_xy)
    return chosen


def compile_plan(genome: np.ndarray, layout: dict, army: dict,
                 context: dict | None = None,
                 town_hall_level: int = 17) -> List[dict]:
    """Compile a 38-gene strategy into legal native-ready orders (44x44 vision coords)."""
    p = decode_params(genome)
    ctx = context if context is not None else neuro_policy.village_context(layout, town_hall_level)
    th_xy, defenses = _geometry_from_layout(layout)
    thx, thy = th_xy
    zone = constants.ZONES[_choose_zone(p, ctx)]
    ax, ay = constants.zone_anchor(zone)

    def edge_pos(spread: float) -> Tuple[float, float]:
        if zone.nx != 0:
            x, y = ax, ay + spread
        else:
            x, y = ax + spread, ay
        return (float(np.clip(x, -2.5, 46.5)), float(np.clip(y, -2.5, 46.5)))

    def line_pt(frac: float) -> Tuple[float, float]:
        return _clamp_spell(ax + (thx - ax) * frac, ay + (thy - ay) * frac)

    dx, dy = thx - ax, thy - ay
    dist = max(1e-6, math.hypot(dx, dy))
    px, py = -dy / dist, dx / dist  # unit perpendicular to push vector

    units_by_id = {int(u["id"]): int(u["count"]) for u in army.get("units", []) if u.get("count", 0) > 0}
    spells_by_id = {int(s["id"]): int(s["count"]) for s in army.get("spells", []) if s.get("count", 0) > 0}
    heroes = army.get("heroes", [])[:4]
    siege = army.get("siege")

    orders: List[dict] = []
    healers = units_by_id.get(HEALER_ID, 0)
    hero_ids = {int(h["id"]) for h in heroes}
    queen_walk = (p["walk_mode"] >= 0.5 and AQ_ID in hero_ids and healers >= 4
                  and units_by_id.get(4_000_132, 0) > 0)
    t_push = max(0.0, p["walk_delay"] if queen_walk else p["funnel_delay"])

    # 0. Balloons sweep Seeking Air Mines before Healers arrive
    balloons = units_by_id.get(BALLOON_ID, 0)
    for i in range(balloons):
        span = (i - (balloons - 1) * 0.5) * 3.5
        x, y = edge_pos(span)
        orders.append({"kind": "troop", "id": BALLOON_ID, "x": x, "y": y,
                       "count": 1, "t_seconds": 0.15 + i * 0.18})

    # 1. Funnel archers on both flanks (<= 2 archers saved as cleanup)
    archers = units_by_id.get(ARCHER_ID, 0)
    if archers > 2:
        half = archers // 2
        for i in range(archers):
            side = -1.0 if i < half else 1.0
            local_i = i if i < half else (i - half)
            x, y = edge_pos(side * (p["funnel_offset"] + local_i * 0.6))
            orders.append({"kind": "troop", "id": ARCHER_ID, "x": x, "y": y,
                           "count": 1, "t_seconds": 0.1 + i * 0.11})
    elif archers > 0:
        for i in range(archers):
            x, y = edge_pos(p["funnel_offset"] * (1.0 if i % 2 == 0 else -1.0))
            orders.append({"kind": "troop", "id": ARCHER_ID, "x": x, "y": y,
                           "count": 1, "t_seconds": t_push + 8.0 + i * 0.2})

    # Optional Queen Walk opening (4 Healers + AQ clear flank before Thrower push)
    walk_healers = 0
    if queen_walk:
        qx, qy = edge_pos(-p["funnel_offset"])
        orders.append({"kind": "hero", "id": AQ_ID, "x": qx, "y": qy,
                       "count": 1, "t_seconds": 0.6})
        orders.append({"kind": "hero_ability", "id": AQ_ID,
                       "t_seconds": min(constants.BATTLE_SECONDS - 5.0, 0.6 + p["aq_abil_dt"])})
        walk_healers = 4
        for i in range(walk_healers):
            orders.append({"kind": "troop", "id": HEALER_ID, "x": qx, "y": qy,
                           "count": 1, "t_seconds": 1.0 + i * 0.2})

    # 2. Coordinated main push (Root Rider / Yeti / ET / Thrower) on the chosen edge
    spread = p["push_spread"]
    tank_offsets = {4_000_110: 0.0, 4_000_053: p["yeti_delay"],
                    4_000_095: p["et_delay"], 4_000_132: 0.0}
    for uid in TANK_ORDER:
        cnt = units_by_id.get(uid, 0)
        t0 = t_push + tank_offsets[uid]
        step_spread = min(spread, 0.85) if uid == 4_000_132 else spread
        for i in range(cnt):
            offset = (i - (cnt - 1) * 0.5) * step_spread
            x, y = edge_pos(offset)
            orders.append({"kind": "troop", "id": uid, "x": x, "y": y,
                           "count": 1, "t_seconds": t0 + i * 0.14})

    # Optional Headhunter behind tanks toward defending heroes/CC
    hh_cnt = units_by_id.get(HEADHUNTER_ID, 0)
    for i in range(hh_cnt):
        x, y = edge_pos((i - (hh_cnt - 1) * 0.5) * 0.8)
        orders.append({"kind": "troop", "id": HEADHUNTER_ID, "x": x, "y": y,
                       "count": 1, "t_seconds": t_push + 5.0 + i * 0.2})

    # Deploy any extra non-standard troops present in custom armies with the push.
    handled_troops = set(TANK_ORDER) | {ARCHER_ID, HEALER_ID, WB_ID, BALLOON_ID, HEADHUNTER_ID}
    for uid, cnt in units_by_id.items():
        if uid in handled_troops:
            continue
        for i in range(cnt):
            x, y = edge_pos((i - (cnt - 1) * 0.5) * 0.9)
            orders.append({"kind": "troop", "id": uid, "x": x, "y": y,
                           "count": 1, "t_seconds": t_push + 1.5 + i * 0.15})

    # 3. Siege behind main push along the exact spine
    t_siege = t_push + p["siege_delay"]
    if isinstance(siege, dict) and siege.get("id"):
        sx, sy = edge_pos(0.0)
        orders.append({"kind": "siege", "id": int(siege["id"]), "x": sx, "y": sy,
                       "count": 1, "t_seconds": t_siege})
        if p["siege_release_dt"] >= 1.5:
            orders.append({"kind": "siege_release", "id": int(siege["id"]),
                           "t_seconds": t_siege + p["siege_release_dt"]})

    # 4. Heroes + their individual timed abilities (relative to hero drop)
    abil_map = {BK_ID: p["bk_abil_dt"], DD_ID: p["bk_abil_dt"],
                AQ_ID: p["aq_abil_dt"], GW_ID: p["gw_abil_dt"], RC_ID: p["rc_abil_dt"]}
    t_hero0 = t_push + p["hero_delay"]
    main_heroes = [h for h in heroes if not (queen_walk and int(h["id"]) == AQ_ID)]
    for i, hero in enumerate(main_heroes):
        hid = int(hero["id"])
        t_h = t_hero0 + i * 0.22
        hx, hy = edge_pos((i - (len(main_heroes) - 1) * 0.5) * 0.9)
        orders.append({"kind": "hero", "id": hid, "x": hx, "y": hy,
                       "count": 1, "t_seconds": t_h})
        orders.append({"kind": "hero_ability", "id": hid,
                       "t_seconds": min(constants.BATTLE_SECONDS - 5.0, t_h + abil_map.get(hid, 12.0))})

    # 5. Remaining healers behind main push
    main_healers = max(0, healers - walk_healers)
    for i in range(main_healers):
        x, y = edge_pos((i - (main_healers - 1) * 0.5) * 0.8)
        orders.append({"kind": "troop", "id": HEALER_ID, "x": x, "y": y,
                       "count": 1, "t_seconds": t_push + p["healer_delay"] + i * 0.18})

    # 6. Wall breakers staggered into the breach
    wbs = units_by_id.get(WB_ID, 0)
    for i in range(wbs):
        x, y = edge_pos(p["wb_offset"] + ((i % 4) - 1.5) * 0.7)
        orders.append({"kind": "troop", "id": WB_ID, "x": x, "y": y,
                       "count": 1, "t_seconds": t_push + p["wb_delay"] + i * 0.16})

    # 7. Spells targeting base geometry (bypass deployable border!)
    eq_cnt = spells_by_id.get(SPELL_EQ, 0)
    if eq_cnt > 0:
        ex, ey = line_pt(p["eq_frac"])
        t_eq = max(0.0, t_push + p["eq_dt"])
        for i in range(eq_cnt):
            orders.append({"kind": "spell", "id": SPELL_EQ, "x": ex, "y": ey,
                           "count": 1, "t_seconds": t_eq + i * 0.18})

    rage_cnt = spells_by_id.get(SPELL_RAGE, 0)
    if rage_cnt >= 1:
        rx, ry = line_pt(p["rage1_frac"])
        orders.append({"kind": "spell", "id": SPELL_RAGE, "x": rx, "y": ry,
                       "count": 1, "t_seconds": t_push + p["rage1_dt"]})
    for i in range(1, rage_cnt):
        rx, ry = line_pt(min(1.1, p["rage2_frac"] + (i - 1) * 0.08))
        orders.append({"kind": "spell", "id": SPELL_RAGE, "x": rx, "y": ry,
                       "count": 1, "t_seconds": t_push + p["rage2_dt"] + (i - 1) * 6.0})

    frz_cnt = spells_by_id.get(SPELL_FREEZE, 0)
    if frz_cnt > 0:
        targets = _pick_key_defenses(th_xy, ax, ay, defenses, k=max(2, frz_cnt))
        for i in range(frz_cnt):
            fx, fy = _clamp_spell(*targets[i % len(targets)])
            dt = p["freeze1_dt"] if i == 0 else p["freeze2_dt"] + (i - 1) * 5.0
            orders.append({"kind": "spell", "id": SPELL_FREEZE, "x": fx, "y": fy,
                           "count": 1, "t_seconds": t_push + dt})

    og_cnt = spells_by_id.get(SPELL_OVERGROWTH, 0)
    if og_cnt > 0:
        mx, my = line_pt(0.75)
        for i in range(og_cnt):
            ox, oy = _clamp_spell(mx + px * p["overgrowth_side"] * (1 if i % 2 == 0 else -1),
                                  my + py * p["overgrowth_side"] * (1 if i % 2 == 0 else -1))
            orders.append({"kind": "spell", "id": SPELL_OVERGROWTH, "x": ox, "y": oy,
                           "count": 1, "t_seconds": t_push + p["overgrowth_dt"] + i * 16.0})

    inv_cnt = spells_by_id.get(SPELL_INVIS, 0)
    for i in range(inv_cnt):
        ix, iy = line_pt(p["invis_frac"])
        dt = p["invis1_dt"] if i == 0 else p["invis2_dt"] + (i - 1) * 4.5
        orders.append({"kind": "spell", "id": SPELL_INVIS, "x": ix, "y": iy,
                       "count": 1, "t_seconds": t_push + dt})

    poi_cnt = spells_by_id.get(SPELL_POISON, 0)
    for i in range(poi_cnt):
        qx, qy = line_pt(0.85)
        orders.append({"kind": "spell", "id": SPELL_POISON, "x": qx, "y": qy,
                       "count": 1, "t_seconds": t_push + p["poison_dt"] + i * 8.0})

    # Totem Spells walk down the push spine absorbing defense targeting for Throwers/heroes.
    totem_cnt = spells_by_id.get(SPELL_TOTEM, 0)
    if totem_cnt > 0:
        for i in range(totem_cnt):
            frac = p["totem_start_frac"] + (i / max(1, totem_cnt - 1)) * p["totem_span"]
            tx, ty = line_pt(min(1.08, frac))
            orders.append({"kind": "spell", "id": SPELL_TOTEM, "x": tx, "y": ty,
                           "count": 1, "t_seconds": t_push + 1.0 + i * p["totem_gap"]})

    orders.sort(key=lambda o: o["t_seconds"])
    return orders


def make_document(genome: np.ndarray, layout: dict, army: dict,
                  context: dict | None = None,
                  town_hall_level: int = 17) -> dict:
    return {
        "schema": "ranked_rl/battle/1",
        "layout": layout,
        "army": army,
        "plan": compile_plan(genome, layout, army, context=context,
                             town_hall_level=town_hall_level),
        "town_hall_level": town_hall_level,
        "modifier": None,
    }


def save_checkpoint(path: Path, state: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    best = state.get("best")
    payload = {
        "schema": "ranked_rl/v2_strategy/1",
        "gene_names": list(GENE_NAMES),
        "generation": int(state.get("generation", 0)),
        "seed": int(state.get("seed", 0)),
        "population": [list(map(float, g)) for g in state["population"]],
        "best": (None if best is None else {
            "genome": list(map(float, best["genome"])),
            "params": decode_params(best["genome"]),
            "fitness": float(best["fitness"]),
            "mean": float(best.get("mean", best["fitness"])),
            "p10": float(best.get("p10", best["fitness"])),
            "rate_2star": float(best.get("rate_2star", 0.0)),
            "rate_3star": float(best.get("rate_3star", 0.0)),
        }),
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_checkpoint(path: Path) -> Optional[dict]:
    path = Path(path)
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema") != "ranked_rl/v2_strategy/1":
        return None
    best_raw = payload.get("best")
    if best_raw and len(best_raw.get("genome") or ()) != GENE_COUNT:
        best_raw = None
    return {
        "generation": int(payload.get("generation", 0)),
        "seed": int(payload.get("seed", 0)),
        "population": [np.asarray(g, dtype=np.float64) for g in payload["population"]
                       if len(g) == GENE_COUNT],
        "best": (None if not best_raw else {
            "genome": np.asarray(best_raw["genome"], dtype=np.float64),
            "fitness": float(best_raw["fitness"]),
            "mean": float(best_raw.get("mean", best_raw["fitness"])),
            "p10": float(best_raw.get("p10", best_raw["fitness"])),
            "rate_2star": float(best_raw.get("rate_2star", 0.0)),
            "rate_3star": float(best_raw.get("rate_3star", 0.0)),
        }),
    }
