"""Real `libg.so` closed-loop Gymnasium-style environment via `ReplaySession.live_step()`.

Exposes the exact `(11, 50, 50)` grid + `global` observation and factored
masked action space expected by `ranked_rl/brain/ppo_trainer.py`, backed by
real Clash of Clans `19.32.4` physics (`~0.8s` per full battle, `~11ms` reset).
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.sim import engine_client, modifiers as modifier_module  # noqa: E402
from ranked_rl.sim.gym_env import (  # noqa: E402
    AIR_ONLY,
    C,
    DEPLOY_CARD,
    GROUND_ONLY,
    HERO_ABILITY,
    REDEPLOY_RECALL,
    SIEGE_RELEASE,
    WAIT,
)
from ranked_rl.vision import deploy_mask as deploy_mask_mod, id_adapter  # noqa: E402

DEPLOY_CADENCE_TICKS = 20          # 320 ms while cards remain
HERO_POLL_TICKS = 45               # 720 ms while only hero abilities/siege remain
FAST_FORWARD_TICKS = 180           # 2.88 s once all actions are exhausted
SPELL_DECAY_TICKS = 625            # ~10 s visual decay for active spell channel
HARD_LAYOUTS_DIR = paths.DATA / "hard_layouts"

# Reverse map from verified GlobalID -> 2-letter catalog code.
_GID_TO_CODE: Dict[int, str] = {}
for _entry in constants.CATALOG:
    _gid = id_adapter.resolve_global_id(_entry.code)
    if isinstance(_gid, int):
        _GID_TO_CODE[_gid] = _entry.code

DEFAULT_REWARD = {
    "dense_destruction": 1.0,
    "star_bonus": 0.35,
    "three_star_bonus": 0.45,
    "time_margin_bonus": 0.10,
    "penalty_hero_unused_ability": -0.05,
    "penalty_overlap_spell": -0.02,
}


def load_hard_layouts(hard_dir: Path | None = None) -> List[dict]:
    """Load real failed (<2 star) base layouts harvested for prioritized replay."""
    root = Path(hard_dir) if hard_dir else HARD_LAYOUTS_DIR
    if not root.is_dir():
        return []
    out: List[dict] = []
    for fpath in sorted(root.glob("*.json")):
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data.get("objects"):
            data.setdefault("id", fpath.stem)
            data.setdefault("town_hall_level", 17)
            out.append(data)
    return out


def sample_village(normal_pool: List[dict], hard_pool: List[dict],
                   rng: np.random.Generator, hard_weight: float = 0.65) -> dict:
    """Sample from failed hard bases with probability `hard_weight` when available."""
    if hard_pool and (not normal_pool or float(rng.random()) < hard_weight):
        return hard_pool[int(rng.integers(0, len(hard_pool)))]
    return normal_pool[int(rng.integers(0, len(normal_pool)))]


def build_army_cards(army: dict) -> List[dict]:
    """Flat ordered card list matching `gym_env.RankedAttackEnv`."""
    cards = (
        [{**u, "kind": "troop"} for u in army.get("units", []) if u.get("count", 0) > 0]
        + [{**s, "kind": "spell"} for s in army.get("spells", []) if s.get("count", 0) > 0]
        + [{**h, "kind": "hero"} for h in army.get("heroes", [])[:4]]
    )
    if isinstance(army.get("siege"), dict) and army["siege"].get("id"):
        cards.append({**army["siege"], "kind": "siege", "count": 1})
    return cards


def global_obs_size(army: dict) -> int:
    cards = build_army_cards(army)
    n_heroes = max(1, len(army.get("heroes", [])[:4]))
    return 3 + len(cards) + 3 * n_heroes + 3 + 4


def _obj_code_and_pos(obj: dict, apk_meta: Dict[int, dict]) -> Tuple[Optional[str], int, int, int, bool]:
    """Return `(code, x, y, side, is_native)` for either native or vision layout entries."""
    is_native = isinstance(obj.get("data"), dict)
    if is_native:
        gid = obj["data"].get("global_id")
        code = obj.get("code") or _GID_TO_CODE.get(gid)
        dims = apk_meta.get(gid, {}) if isinstance(gid, int) else {}
        side = int(dims.get("w") or (constants.CATALOG_BY_CODE[code].side if code in constants.CATALOG_BY_CODE else 1))
        return code, int(obj.get("x", 0)), int(obj.get("y", 0)), max(1, side), True
    code = obj.get("code")
    side = constants.CATALOG_BY_CODE[code].side if code in constants.CATALOG_BY_CODE else 1
    return code, int(obj.get("x", 0)), int(obj.get("y", 0)), max(1, side), False


class NativeAttackEnv:
    """Interactive closed-loop RL environment backed by `libg.so` `live_step()`."""

    def __init__(self, army: dict, apk_meta: Dict[int, dict] | None = None,
                 reward_weights: dict | None = None,
                 session_factory: Callable[[dict], object] | None = None):
        self.army = copy.deepcopy(army)
        self.apk_meta = apk_meta or {}
        self.reward_weights = {**DEFAULT_REWARD, **(reward_weights or {})}
        self._session_factory = session_factory
        self.cards = build_army_cards(self.army)
        self.n_cards = max(1, len(self.cards))
        self.heroes = list(self.army.get("heroes", [])[:4])
        self.hero_ids = [int(h["id"]) for h in self.heroes]
        self.friendly_data_ids = (
            {int(u["id"]) for u in self.army.get("units", [])}
            | {int(h["id"]) for h in self.heroes}
            | ({int(self.army["siege"]["id"])} if isinstance(self.army.get("siege"), dict) and self.army["siege"].get("id") else set())
        )
        self.global_size = global_obs_size(self.army)

        # Episode state
        self._session = None
        self._session_cm = None
        self._static_grid = np.zeros((C, constants.BATTLE_MAP, constants.BATTLE_MAP), dtype=np.float32)
        self._deployable = np.ones((constants.BATTLE_MAP, constants.BATTLE_MAP), dtype=bool)
        self._bldg_pos: Dict[int, Tuple[int, int, int]] = {}
        self._spell_marks: List[Tuple[int, int, int]] = []
        self._last_spells: List[Tuple[int, int, int, int]] = []
        self.remaining: List[int] = [int(c.get("count", 1)) for c in self.cards]
        self.hero_deployed: List[bool] = [False] * len(self.heroes)
        self.hero_ability_used: List[bool] = [False] * len(self.heroes)
        self.siege_deployed = False
        self.siege_released = False
        self.tick = 0
        self.destruction = 0.0
        self.stars = 0
        self.done = False
        self._last_frame: dict = {}
        self._last_actors: list = []
        self._modifier_idx: Optional[int] = None

    def close_session(self) -> None:
        if self._session_cm is not None:
            try:
                self._session_cm.__exit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
            self._session_cm = None
            self._session = None
            return
        if self._session is not None and hasattr(self._session, "close"):
            try:
                self._session.close()
            except Exception:  # noqa: BLE001
                pass
        self._session = None

    def _build_static_state(self, native_doc: dict, layout: dict) -> None:
        grid = np.zeros((C, constants.BATTLE_MAP, constants.BATTLE_MAP), dtype=np.float32)
        blocked = np.zeros((constants.BATTLE_MAP, constants.BATTLE_MAP), dtype=bool)
        self._bldg_pos = {}

        def stamp(ch: int, nx: int, ny: int, val: float, side: int) -> None:
            x0, y0 = max(0, nx), max(0, ny)
            x1, y1 = min(constants.BATTLE_MAP, nx + side), min(constants.BATTLE_MAP, ny + side)
            if x0 < x1 and y0 < y1:
                grid[ch, y0:y1, x0:x1] = val

        # Build footprint positions directly from the converted native buildings (exact ID match).
        for b in native_doc.get("level", {}).get("buildings", []):
            gid = int(b.get("data", 0))
            bid = int(b.get("id", 0))
            nx, ny = int(b.get("x", 0)), int(b.get("y", 0))
            dims = self.apk_meta.get(gid, {})
            code = _GID_TO_CODE.get(gid)
            side = int(dims.get("w") or (constants.CATALOG_BY_CODE[code].side if code in constants.CATALOG_BY_CODE else 1))
            side = max(1, side)
            self._bldg_pos[bid] = (nx, ny, side)
            # Expand 1-tile no-deploy margin around every building footprint.
            bx0, by0 = max(0, nx - 1), max(0, ny - 1)
            bx1, by1 = min(constants.BATTLE_MAP, nx + side + 1), min(constants.BATTLE_MAP, ny + side + 1)
            blocked[by0:by1, bx0:bx1] = True
            if code == "W":
                stamp(1, nx, ny, 1.0, side)
            elif code is not None:
                is_def = 1.0 if code in engine_client.DEFENSE_CODES else 0.0
                if is_def:
                    if code not in AIR_ONLY:
                        stamp(2, nx, ny, 1.0, side)
                    if code not in GROUND_ONLY:
                        stamp(3, nx, ny, 1.0, side)
                if code in constants.KEY_TARGET_CODES:
                    stamp(4, nx, ny, 1.0, side)
            stamp(5, nx, ny, 1.0, side)

        # Fallback deployable mask check if native doc has empty buildings (e.g. unit test mocks).
        if not self._bldg_pos:
            for obj in layout.get("objects", []):
                code, x, y, side, is_native = _obj_code_and_pos(obj, self.apk_meta)
                nx, ny = (x, y) if is_native else (x + constants.GRID_OFFSET, y + constants.GRID_OFFSET)
                bx0, by0 = max(0, nx - 1), max(0, ny - 1)
                bx1, by1 = min(constants.BATTLE_MAP, nx + side + 1), min(constants.BATTLE_MAP, ny + side + 1)
                blocked[by0:by1, bx0:bx1] = True
                if code == "W":
                    stamp(1, nx, ny, 1.0, side)
                elif code is not None and code in constants.KEY_TARGET_CODES:
                    stamp(4, nx, ny, 1.0, side)
                stamp(5, nx, ny, 1.0, side)

        # Keep outer 1-tile ring always legal for edge drops matching CoC deployable border.
        self._deployable = ~blocked
        self._deployable[0, :] = True
        self._deployable[-1, :] = True
        self._deployable[:, 0] = True
        self._deployable[:, -1] = True
        grid[0] = self._deployable.astype(np.float32)
        self._static_grid = grid

    def reset_episode(self, pool, layout: dict, scenario: engine_client.RobustScenario,
                      modifier_name: Optional[str] = None,
                      town_hall_level: Optional[int] = None):
        """Open a fresh `ReplaySession` (or injected mock session) for one battle."""
        self.close_session()
        th = int(town_hall_level or layout.get("town_hall_level", 17))
        mod_profile = modifier_module.load_profile(modifier_name) if modifier_name else None
        self._modifier_idx = (constants.MODIFIER_PROFILES.index(modifier_name)
                              if modifier_name in constants.MODIFIER_PROFILES else None)
        doc = {"schema": "ranked_rl/battle/1", "layout": layout, "army": self.army,
               "plan": [], "town_hall_level": th, "modifier": modifier_name}
        if self._session_factory is not None:
            native_doc = {"level": {"buildings": []}, "cmd": []}
            self._session = self._session_factory(doc)
        else:
            native_doc = engine_client._convert_document(doc, scenario, mod_profile, modifier_module)
            native_doc["cmd"] = []
            cm = pool.session(native_doc)
            if hasattr(cm, "__enter__"):
                self._session_cm = cm
                self._session = cm.__enter__()
            else:
                self._session_cm = None
                self._session = cm

        self._build_static_state(native_doc, layout)
        self.remaining = [int(c.get("count", 1)) for c in self.cards]
        self.hero_deployed = [False] * len(self.heroes)
        self.hero_ability_used = [False] * len(self.heroes)
        self.siege_deployed = False
        self.siege_released = False
        self._spell_marks = []
        self._last_spells = []
        self.tick = 0
        self.destruction = 0.0
        self.stars = 0
        self.done = False
        self._last_frame = getattr(self._session, "initial", {}).get("frame", {})
        self._last_actors = []
        return self.observation(), self.action_masks()

    def _hero_hp_map(self) -> Dict[int, float]:
        hp_map: Dict[int, float] = {}
        for row in self._last_actors:
            if len(row) >= 6:
                did, hp, max_hp = int(row[1]), float(row[4]), float(row[5])
                if did in self.hero_ids and max_hp > 0:
                    hp_map[did] = max(0.0, min(1.0, hp / max_hp))
        return hp_map

    def observation(self) -> dict:
        grid = self._static_grid.copy()
        # Channel 5: live building HP remaining.
        for b in self._last_frame.get("buildings", []):
            pos = self._bldg_pos.get(int(b.get("id", -1)))
            if pos is None:
                continue
            nx, ny, side = pos
            max_hp = float(b.get("maxHp") or 1.0)
            ratio = max(0.0, min(1.0, float(b.get("hp") or 0.0) / max_hp))
            x0, y0 = max(0, nx), max(0, ny)
            x1, y1 = min(constants.BATTLE_MAP, nx + side), min(constants.BATTLE_MAP, ny + side)
            if x0 < x1 and y0 < y1:
                grid[5, y0:y1, x0:x1] = ratio

        # Channels 6 & 7: live friendly units/heroes vs enemy defending units.
        for row in self._last_actors:
            if len(row) < 6:
                continue
            did, ux, uy, hp, max_hp = int(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])
            if hp <= 0 or max_hp <= 0:
                continue
            tx = max(0, min(constants.BATTLE_MAP - 1, int(ux / constants.TILE_UNITS)))
            ty = max(0, min(constants.BATTLE_MAP - 1, int(uy / constants.TILE_UNITS)))
            ch = 6 if did in self.friendly_data_ids else 7
            grid[ch, ty, tx] = min(1.0, grid[ch, ty, tx] + hp / max_hp)

        # Channel 8: decaying active spell markers.
        self._spell_marks = [(x, y, t) for (x, y, t) in self._spell_marks if self.tick - t <= SPELL_DECAY_TICKS]
        for x, y, t in self._spell_marks:
            val = max(0.0, 1.0 - (self.tick - t) / float(SPELL_DECAY_TICKS))
            x0, y0 = max(0, x - 2), max(0, y - 2)
            x1, y1 = min(constants.BATTLE_MAP, x + 3), min(constants.BATTLE_MAP, y + 3)
            grid[8, y0:y1, x0:x1] = np.maximum(grid[8, y0:y1, x0:x1], val)

        # Channel 10: normalized elapsed battle time plane (helps policy sense time pressure).
        grid[10].fill(min(1.0, self.tick / float(constants.MAX_TICKS)))

        hp_map = self._hero_hp_map()
        values = [
            min(1.0, self.tick / float(constants.MAX_TICKS)),
            min(1.0, self.destruction / 100.0),
            min(1.0, self.stars / 3.0),
        ]
        values += [min(1.0, r / max(1, int(c.get("count", 1)))) for r, c in zip(self.remaining, self.cards)]
        for i, hid in enumerate(self.hero_ids or [0]):
            alive = 1.0 if hid in hp_map else 0.0
            hp_r = hp_map.get(hid, 0.0)
            abil = 1.0 if (i < len(self.hero_ability_used) and not self.hero_ability_used[i]) else 0.0
            values += [alive, hp_r, abil]
        siege_rem = 1.0 if any(c["kind"] == "siege" and r > 0 for c, r in zip(self.cards, self.remaining)) else 0.0
        values += [siege_rem, 1.0 if (self.siege_deployed and not self.siege_released) else 0.0, 0.0]
        mod_oh = [0.0, 0.0, 0.0, 0.0]
        if self._modifier_idx is not None:
            mod_oh[self._modifier_idx] = 1.0
        values += mod_oh
        values = (values + [0.0] * self.global_size)[:self.global_size]
        return {"grid": grid, "global": np.asarray(values, dtype=np.float32)}

    def card_mask_for(self, action_type: int) -> np.ndarray:
        mask = np.zeros(self.n_cards, dtype=bool)
        if action_type == DEPLOY_CARD:
            for i, (c, r) in enumerate(zip(self.cards, self.remaining)):
                if r > 0:
                    mask[i] = True
        elif action_type == HERO_ABILITY:
            hp_map = self._hero_hp_map()
            for i, c in enumerate(self.cards):
                if c["kind"] != "hero":
                    continue
                hi = self.hero_ids.index(int(c["id"]))
                if self.hero_deployed[hi] and not self.hero_ability_used[hi] and (not self._last_actors or int(c["id"]) in hp_map):
                    mask[i] = True
        elif action_type == SIEGE_RELEASE:
            for i, c in enumerate(self.cards):
                if c["kind"] == "siege" and self.siege_deployed and not self.siege_released:
                    mask[i] = True
        if not np.any(mask):
            mask[0] = True
        return mask

    def tile_mask_for(self, action_type: int, card_idx: int) -> np.ndarray:
        if action_type == DEPLOY_CARD and 0 <= card_idx < len(self.cards) and self.cards[card_idx]["kind"] != "spell":
            return self._deployable.reshape(-1).copy()
        return np.ones(constants.BATTLE_MAP * constants.BATTLE_MAP, dtype=bool)

    def action_masks(self) -> dict:
        at_mask = np.zeros(5, dtype=bool)
        at_mask[WAIT] = True
        if any(r > 0 for r in self.remaining):
            at_mask[DEPLOY_CARD] = True
        hp_map = self._hero_hp_map()
        if any(self.hero_deployed[i] and not self.hero_ability_used[i] and (not self._last_actors or hid in hp_map)
               for i, hid in enumerate(self.hero_ids)):
            at_mask[HERO_ABILITY] = True
        if self.siege_deployed and not self.siege_released:
            at_mask[SIEGE_RELEASE] = True
        card_mask = np.zeros(self.n_cards, dtype=bool)
        for i, (c, r) in enumerate(zip(self.cards, self.remaining)):
            if r > 0:
                card_mask[i] = True
            elif c["kind"] == "hero":
                hi = self.hero_ids.index(int(c["id"]))
                if self.hero_deployed[hi] and not self.hero_ability_used[hi]:
                    card_mask[i] = True
            elif c["kind"] == "siege" and self.siege_deployed and not self.siege_released:
                card_mask[i] = True
        if not np.any(card_mask):
            card_mask[0] = True
        tile_mask = (np.ones(constants.BATTLE_MAP * constants.BATTLE_MAP, dtype=bool)
                     if any(c["kind"] == "spell" and r > 0 for c, r in zip(self.cards, self.remaining))
                     else self._deployable.reshape(-1).copy())
        return {"action_type": at_mask, "card_idx": card_mask, "tile_idx": tile_mask}

    def _build_command(self, action_type: int, card_idx: int, tile_idx: int) -> Tuple[Optional[dict], float]:
        if action_type == WAIT or card_idx >= len(self.cards):
            return None, 0.0
        card = self.cards[card_idx]
        nid = int(card["id"])
        kind = card["kind"]
        penalty = 0.0
        if action_type == DEPLOY_CARD and self.remaining[card_idx] > 0:
            tx = tile_idx % constants.BATTLE_MAP
            ty = tile_idx // constants.BATTLE_MAP
            max_coord = constants.BATTLE_MAP * constants.TILE_UNITS - 1
            ux = max(0, min(max_coord, int(tx * constants.TILE_UNITS + constants.TILE_UNITS // 2)))
            uy = max(0, min(max_coord, int(ty * constants.TILE_UNITS + constants.TILE_UNITS // 2)))
            code = {"troop": constants.PLACE_ATTACKER, "siege": constants.PLACE_ATTACKER,
                    "hero": constants.PLACE_HERO, "spell": constants.CAST_SPELL}[kind]
            body = {"base": {"t": self.tick}, "d": nid, "x": ux, "y": uy}
            if code == constants.PLACE_ATTACKER:
                body.update({"a": False, "s": 0})
            self.remaining[card_idx] -= 1
            if kind == "hero":
                self.hero_deployed[self.hero_ids.index(nid)] = True
            elif kind == "siege":
                self.siege_deployed = True
            elif kind == "spell":
                if any(sid == nid and abs(self.tick - st) <= 65 and abs(tx - sx) + abs(ty - sy) <= 1
                       for sid, sx, sy, st in self._last_spells):
                    penalty += self.reward_weights["penalty_overlap_spell"]
                self._last_spells.append((nid, tx, ty, self.tick))
                self._spell_marks.append((tx, ty, self.tick))
            return {"ct": code, "c": body}, penalty
        if action_type == HERO_ABILITY and kind == "hero":
            hi = self.hero_ids.index(nid)
            if self.hero_deployed[hi] and not self.hero_ability_used[hi]:
                self.hero_ability_used[hi] = True
                return {"ct": constants.HERO_ABILITY, "c": {"base": {"t": self.tick}, "d": nid}}, 0.0
        if action_type == SIEGE_RELEASE and kind == "siege":
            if self.siege_deployed and not self.siege_released:
                self.siege_released = True
                return {"ct": constants.SIEGE_RELEASE, "c": {"t": self.tick, "d": nid}}, 0.0
        return None, 0.0

    def _cadence_ticks(self) -> int:
        if any(r > 0 for r in self.remaining):
            return DEPLOY_CADENCE_TICKS
        if any(self.hero_deployed[i] and not self.hero_ability_used[i] for i in range(len(self.heroes))):
            return HERO_POLL_TICKS
        if self.siege_deployed and not self.siege_released:
            return HERO_POLL_TICKS
        return FAST_FORWARD_TICKS

    def step(self, action_type: int, card_idx: int, tile_idx: int):
        assert self._session is not None, "call reset_episode() first"
        cmd, reward = self._build_command(int(action_type), int(card_idx), int(tile_idx))
        prev_dest = self.destruction
        cmds = (cmd,) if cmd is not None else ()
        if not self.done:
            target = min(constants.MAX_TICKS, self.tick + self._cadence_ticks())
            if target <= self.tick:
                self.done = True
            else:
                res = self._session.live_step(
                    target, cmds, buildings=True, actors=True, actor_health=True,
                    spells=False, defenses=False)
                self.tick = int(res.get("finalTick", target))
                self.destruction = float(res.get("destruction", self.destruction))
                self.stars = int(res.get("stars", self.stars))
                self.done = bool(res.get("contextFinished") or res.get("scoreFinalized")
                                 or self.tick >= constants.MAX_TICKS)
                if "frame" in res:
                    self._last_frame = res["frame"]
                af = res.get("actorFrame")
                if isinstance(af, list) and len(af) >= 2 and isinstance(af[1], list):
                    self._last_actors = af[1]
                # Fast-forward remaining cleanup ticks once no actions remain.
                if not self.done and self._cadence_ticks() == FAST_FORWARD_TICKS:
                    while not self.done:
                        nxt = min(constants.MAX_TICKS, self.tick + 1500)
                        res = self._session.live_step(
                            nxt, (), buildings=False, actors=False, actor_health=False)
                        self.tick = int(res.get("finalTick", nxt))
                        self.destruction = float(res.get("destruction", self.destruction))
                        self.stars = int(res.get("stars", self.stars))
                        self.done = bool(res.get("contextFinished") or res.get("scoreFinalized")
                                         or self.tick >= constants.MAX_TICKS)

        reward += self.reward_weights["dense_destruction"] * ((self.destruction - prev_dest) / 100.0)
        if self.done:
            reward += self.reward_weights["star_bonus"] * self.stars
            if self.destruction >= 99.999:
                reward += self.reward_weights["three_star_bonus"]
                reward += self.reward_weights["time_margin_bonus"] * (
                    1.0 - self.tick / float(constants.MAX_TICKS))
            unused = sum(1 for i in range(len(self.heroes)) if not self.hero_ability_used[i])
            reward += self.reward_weights["penalty_hero_unused_ability"] * unused

        return self.observation(), float(reward), bool(self.done), self.action_masks()

    def expert_actions_from_orders(self, orders: List[dict]) -> List[Tuple[int, int, int, int]]:
        """Convert `v2_strategy` orders into `(tick, action_type, card_idx, tile_idx)`."""
        card_lookup: Dict[Tuple[str, int], int] = {}
        for i, c in enumerate(self.cards):
            card_lookup[(c["kind"], int(c["id"]))] = i
        out: List[Tuple[int, int, int, int]] = []
        for o in sorted(orders, key=lambda item: float(item.get("t_seconds", 0.0))):
            kind = o.get("kind", "")
            nid = int(o.get("id", 0))
            tick = constants.tick_at_second(float(o.get("t_seconds", 0.0)))
            if kind in ("troop", "spell", "hero", "siege"):
                ci = card_lookup.get((kind, nid))
                if ci is None:
                    continue
                tx = max(0, min(constants.BATTLE_MAP - 1, int(round(float(o.get("x", 0)) + constants.GRID_OFFSET))))
                ty = max(0, min(constants.BATTLE_MAP - 1, int(round(float(o.get("y", 0)) + constants.GRID_OFFSET))))
                out.append((tick, DEPLOY_CARD, ci, ty * constants.BATTLE_MAP + tx))
            elif kind == "hero_ability":
                ci = card_lookup.get(("hero", nid))
                if ci is not None:
                    out.append((tick, HERO_ABILITY, ci, 0))
            elif kind == "siege_release":
                ci = card_lookup.get(("siege", nid))
                if ci is not None:
                    out.append((tick, SIEGE_RELEASE, ci, 0))
        return out
