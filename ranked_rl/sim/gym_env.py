"""Phase 5: Gymnasium RL environment — Ranked attack with strict action masking.

Implements the blueprint's Phase 5 spec on top of the stepwise `MockBattle`
(native `libg.so` backend plugs in via the same document/scenario interfaces
once the user supplies the runtime):

* **Decision cadence** — never one observation per 16 ms tick: the env advances
  15-25 ticks (240-400 ms) during active deployment (first 60 s) and 30-60
  ticks (0.5-1.0 s) during cleanup, cutting the horizon to ~150-250 steps.
* **Observation** — Gymnasium ``Dict``:
  - ``grid``: float32 ``(C, 50, 50)`` tensor embedding the 44x44 playfield with
    a 3-tile border.  Channels (11):
    deployable mask, wall presence, ground DPS, air DPS, key-target flags,
    building HP remaining, friendly unit density/HP, enemy threat density,
    active spell zones, trap-prior heatmap (revealed when triggered),
    fog-of-war/known-status.
  - ``global``: float32 vector (tick ratio, destruction, stars, per-card
    remaining counts, hero alive/HP/ability flags, siege status, recall
    readiness, active Ranked modifier one-hot).
* **Factored action space** — ``Dict(action_type, card_idx, tile_idx)`` with
  strict illegal-action masking: ``WAIT | DEPLOY_CARD | HERO_ABILITY |
  SIEGE_RELEASE | REDEPLOY_RECALL``; ``card_idx`` masked to cards with
  remaining > 0; ``tile_idx`` masked to deployable tiles for troops/heroes/
  siege (full map for spells/recall).
* **Reward shaping** (blueprint §8 Phase 5): dense HP delta, key-defence bonus,
  terminal star/100%/time-margin bonuses, and the four tactical penalties
  (overlapping spell, early Revive, hero death with unused ability, invalid
  command).
* **Curriculum** — ``stage_1_known`` (fixed traps + fixed/empty CC, exact drops,
  nominal modifier) vs ``stage_2_ranked_rand`` (Ranked modifier, randomized
  traps from `trap_prior.py`, random CC preset, +/-1 tile / +/-0.2 s execution
  noise, fog-of-war channel hiding traps until triggered).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import gymnasium as gym
import numpy as np
from gymnasium import spaces

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.constants import (BATTLE_MAP, GRID_OFFSET, KEY_TARGET_CODES,  # noqa: E402
                                 TRAP_CODES, VISION_GRID)
from ranked_rl.sim import engine_client  # noqa: E402
from ranked_rl.sim.engine_client import MockBattle, RobustScenario  # noqa: E402
from ranked_rl.vision import deploy_mask as deploy_mask_mod  # noqa: E402
from ranked_rl.vision import trap_prior as trap_prior_mod  # noqa: E402

# Observation channels (C = len(GRID_CHANNELS)).
GRID_CHANNELS = (
    "deployable", "wall", "dps_ground", "dps_air", "key_targets",
    "building_hp", "friendly", "enemy_threat", "spell_zones",
    "trap_prior", "fog_of_war",
)
C = len(GRID_CHANNELS)

# Ground / air targeting sets for the DPS channels (catalog flags).
GROUND_ONLY = {"CN", "MO", "RI", "XB"}
AIR_ONLY = {"AD", "AS", "SM"}

# Action types.
WAIT, DEPLOY_CARD, HERO_ABILITY, SIEGE_RELEASE, REDEPLOY_RECALL = range(5)
ACTION_TYPES = ("WAIT", "DEPLOY_CARD", "HERO_ABILITY", "SIEGE_RELEASE", "REDEPLOY_RECALL")

# Decision cadence (ticks of 16 ms; blueprint: 15-25 deploy, 30-60 cleanup).
DEPLOY_PHASE_SECONDS = 60.0
DEPLOY_CADENCE_TICKS = 20          # 320 ms
CLEANUP_CADENCE_TICKS = 45         # 720 ms

DEFAULT_REWARD = {
    "dense_hp_delta": 1.0,
    "key_defense_bonus": 0.10,
    "terminal_star": 0.33,
    "terminal_full_destruction": 0.50,
    "terminal_time_margin": 0.10,
    "penalty_overlapping_spell": -0.03,
    "penalty_early_revive": -0.05,
    "penalty_hero_unused_ability": -0.08,
    "penalty_invalid_command": -0.05,
}


class RankedAttackEnv(gym.Env):
    """One Ranked-mode attack as a Gymnasium environment (mock backend by default)."""

    metadata = {"render_modes": []}

    def __init__(self, layout: dict | None = None, army: dict | None = None,
                 env_mode: str = "stage_1_known",
                 reward: dict | None = None, stats: dict | None = None,
                 modifier_profile: dict | None = None,
                 modifier_onehot_index: int | None = None,
                 seed: int = 0):
        super().__init__()
        if env_mode not in ("stage_1_known", "stage_2_ranked_rand"):
            raise ValueError(f"unknown env_mode: {env_mode!r}")
        self.env_mode = env_mode
        self.layout = layout if layout is not None else _default_layout()
        self.army = _normalize_army(army if army is not None else _default_army())
        self.reward_weights = dict(DEFAULT_REWARD)
        if reward:
            self.reward_weights.update(reward)
        self.stats = stats
        self.base_modifier_profile = modifier_profile
        self.modifier_onehot_index = modifier_onehot_index  # 0..3 | None

        # Cards: every unit/spell/hero/siege entry from the locked army.
        self.cards = ([{**unit, "kind": "troop"} for unit in self.army["units"]]
                      + [{**spell, "kind": "spell"} for spell in self.army["spells"]]
                      + [{**hero, "kind": "hero"} for hero in self.army["heroes"]])
        if self.army.get("siege"):
            self.cards.append({**self.army["siege"], "kind": "siege", "count": 1})
        self.n_cards = max(1, len(self.cards))

        # Deployable mask (rule-based; vision intersection added live).
        scene_objects = [deploy_mask_mod.SceneObject.from_code(obj["code"], obj["x"], obj["y"])
                         for obj in self.layout.get("objects", [])]
        self.deployable_mask = deploy_mask_mod.grid_deploy_mask(scene_objects, VISION_GRID)

        # Observation / action spaces.
        self.observation_space = spaces.Dict({
            "grid": spaces.Box(low=0.0, high=1.0, shape=(C, BATTLE_MAP, BATTLE_MAP), dtype=np.float32),
            "global": spaces.Box(low=0.0, high=1.0, shape=(self._global_size(),), dtype=np.float32),
        })
        self.action_space = spaces.Dict({
            "action_type": spaces.Discrete(5),
            "card_idx": spaces.Discrete(self.n_cards),
            "tile_idx": spaces.Discrete(BATTLE_MAP * BATTLE_MAP),
        })

        # Trap prior (fixed at construction: layout-level inference).
        self._prior = trap_prior_mod.infer_traps(self.layout, layout_db=[])
        self.battle: MockBattle | None = None
        self._scenario: RobustScenario | None = None
        self.remaining: list[int] = []
        self.hero_ability_used: list[bool] = []
        self._spell_history: list[tuple] = []
        self._revive_cast = False
        self._rng: np.random.Generator | None = None
        self._seed = seed
        self._terminal_reward_paid = False
        self._hero_death_checked = False
        self._hero_ability_available: list[bool] = []

    # -- sizes -----------------------------------------------------------------------
    def _global_size(self) -> int:
        n_heroes = max(1, len(self.army.get("heroes", [])))
        return 3 + self.n_cards + 3 * n_heroes + 3 + 4

    # -- episode setup ------------------------------------------------------------
    def reset(self, *, seed: int | None = None, options: dict | None = None):
        super().reset(seed=seed)
        self._rng = np.random.default_rng(seed if seed is not None else self._seed)
        modifier_profile = self.base_modifier_profile
        if self.env_mode == "stage_1_known":
            # exact known traps (fixed sample) + empty CC + exact drops + nominal modifier
            scenario = RobustScenario(
                castle=[], traps=[dict(t) for t in self._prior.traps],
                wake_delay={}, drop_jitter_tiles=0.0, timing_jitter_seconds=0.0,
                rng_seed=0)
        else:
            # Ranked modifier + randomized traps + random CC preset + execution noise
            preset_index = int(self._rng.integers(0, trap_prior_mod.CC_PRESET_COUNT))
            castle = list(trap_prior_mod.CC_PRESETS[preset_index][1])
            keep = [dict(t) for t in self._prior.traps
                    if self._rng.random() < 0.7] or [dict(self._prior.traps[0])] \
                if self._prior.traps else []
            scenario = RobustScenario(
                castle=castle, traps=keep,
                wake_delay={code: float(self._rng.uniform(0.0, 1.2))
                           for code in constants.WAKE_JITTER_CODES},
                drop_jitter_tiles=constants.DROP_JITTER_TILES,
                timing_jitter_seconds=constants.TIMING_JITTER_SECONDS,
                rng_seed=int(self._rng.integers(0, 2**31)))
        self._scenario = scenario
        self.battle = MockBattle(self.layout, self.stats, modifier_profile)
        self.battle.set_scenario(scenario)
        self.remaining = [int(card.get("count", 1)) for card in self.cards]
        self.hero_ability_used = [False] * max(1, len(self.army.get("heroes", [])))
        self._hero_ability_available = [True] * max(1, len(self.army.get("heroes", [])))
        self._spell_history = []
        self._revive_cast = False
        self._terminal_reward_paid = False
        self._hero_death_checked = False
        return self._observation(), self._info()

    # -- stepping --------------------------------------------------------------------
    def _cadence_seconds(self) -> float:
        ticks = (DEPLOY_CADENCE_TICKS if self.battle.time < DEPLOY_PHASE_SECONDS
                 else CLEANUP_CADENCE_TICKS)
        return ticks * constants.TICK_MS / 1000.0

    def step(self, action):
        assert self.battle is not None, "call reset() first"
        reward = 0.0
        valid, reason = self._validate_action(action)
        if not valid:
            reward += self.reward_weights["penalty_invalid_command"]
        else:
            reward += self._apply_action(action)
        hp_before = self.battle.remaining_hp()
        key_before = {b["code"] for b in self.battle.buildings
                      if b["dead"] and b["code"] in KEY_TARGET_CODES}
        # advance by the decision cadence; fast-forward the cleanup phase when no
        # deployable cards remain (blueprint: 30-60 tick cadence there, so we batch)
        if not self.battle.battle_over():
            self.battle.advance(self._cadence_seconds())
            if all(count <= 0 for count in self.remaining):
                while not self.battle.battle_over():
                    self.battle.advance(self._cadence_seconds())
        destroyed_delta = hp_before - self.battle.remaining_hp()
        reward += self.reward_weights["dense_hp_delta"] * (
            destroyed_delta / self.battle.total_initial_hp)
        key_now = {b["code"] for b in self.battle.buildings
                   if b["dead"] and b["code"] in KEY_TARGET_CODES}
        reward += self.reward_weights["key_defense_bonus"] * len(key_now - key_before)

        terminated = self.battle.battle_over()
        if terminated and not self._terminal_reward_paid:
            self._terminal_reward_paid = True
            stars = self.battle.stars()
            destruction = self.battle.destruction()
            reward += self.reward_weights["terminal_star"] * stars
            if destruction >= 99.999:
                reward += self.reward_weights["terminal_full_destruction"]
                reward += self.reward_weights["terminal_time_margin"] * (
                    1.0 - self.battle.time / self.battle.stats["battle_seconds"])
            # hero died while unused ability remained available
            for group in self.battle.groups:
                if group["kind"] == "hero" and not group["alive"]:
                    for index, hero in enumerate(self.army.get("heroes", [])):
                        if hero["id"] == group.get("id") and not self.hero_ability_used[index]:
                            reward += self.reward_weights["penalty_hero_unused_ability"]
                            self.hero_ability_used[index] = True
        truncated = False
        return self._observation(), float(reward), bool(terminated), bool(truncated), self._info()

    # -- action handling ---------------------------------------------------------
    def _validate_action(self, action) -> tuple[bool, str]:
        action_type = int(action["action_type"])
        card_idx = int(action["card_idx"])
        tile_idx = int(action["tile_idx"])
        if not 0 <= action_type < 5:
            return False, "bad action_type"
        if not 0 <= card_idx < self.n_cards:
            return False, "bad card_idx"
        if not 0 <= tile_idx < BATTLE_MAP * BATTLE_MAP:
            return False, "bad tile_idx"
        if action_type == WAIT:
            return True, ""
        card = self.cards[card_idx]
        if action_type in (DEPLOY_CARD, SIEGE_RELEASE) and self.remaining[card_idx] <= 0:
            return False, "no cards remaining"
        if action_type == DEPLOY_CARD and card["kind"] == "siege":
            return False, "siege must use SIEGE_RELEASE"
        if action_type == SIEGE_RELEASE and card["kind"] != "siege":
            return False, "SIEGE_RELEASE requires the siege card"
        if action_type == HERO_ABILITY:
            if card["kind"] != "hero":
                return False, "HERO_ABILITY requires a hero card"
            group = next((g for g in self.battle.groups
                          if g["kind"] == "hero" and g.get("id") == card.get("id")
                          and g["alive"]), None)
            if group is None:
                return False, "hero not deployed or dead"
            for index, hero in enumerate(self.army.get("heroes", [])):
                if hero["id"] == card["id"] and self.hero_ability_used[index]:
                    return False, "ability already used"
        if action_type == DEPLOY_CARD and card["kind"] in ("troop", "hero"):
            tx, ty = tile_idx % BATTLE_MAP, tile_idx // BATTLE_MAP
            gx, gy = constants.native_tile_to_grid(tx, ty)
            if not self.deployable_mask[gy, gx]:
                return False, "tile not deployable"
        return True, ""

    def _apply_action(self, action) -> float:
        action_type = int(action["action_type"])
        card_idx = int(action["card_idx"])
        tile_idx = int(action["tile_idx"])
        reward = 0.0
        card = self.cards[card_idx]
        tx, ty = tile_idx % BATTLE_MAP, tile_idx // BATTLE_MAP
        if action_type == WAIT:
            return 0.0
        if action_type in (DEPLOY_CARD, SIEGE_RELEASE):
            order_kind = card["kind"] if action_type == DEPLOY_CARD else "siege"
            order = {"kind": order_kind, "id": card["id"], "x": tx, "y": ty,
                     "count": 1, "t_seconds": self.battle.time}
            if self.env_mode == "stage_2_ranked_rand" and card["kind"] != "spell":
                order = self._scenario.jitter_order(order)
            self.battle.deploy(order)
            self.remaining[card_idx] -= 1
            if card["kind"] == "spell":
                reward += self._spell_penalty(card, tx, ty)
        elif action_type == HERO_ABILITY:
            for index, hero in enumerate(self.army.get("heroes", [])):
                if hero["id"] == card["id"]:
                    self.hero_ability_used[index] = True
                    self._hero_ability_available[index] = False
                    # abstract: hero ability restores its group fully
                    for group in self.battle.groups:
                        if group["kind"] == "hero" and group.get("id") == card["id"]:
                            group["hp"] = group["max_hp"]
        elif action_type == REDEPLOY_RECALL:
            # recall: no-op in the mock (no recall groups modelled); validate card only
            pass
        return reward

    def _spell_penalty(self, card, tx: int, ty: int) -> float:
        """Overlapping identical spell within 1 s and <= 1 tile: -0.03 (blueprint)."""
        now = self.battle.time
        for (card_id, x, y, t) in self._spell_history:
            if card_id == card["id"] and abs(now - t) <= 1.0 and abs(x - tx) + abs(y - ty) <= 1:
                return self.reward_weights["penalty_overlapping_spell"]
        # early Revive with all heroes alive
        if card.get("id") == 26000098:  # Revive Spell (root coc_game_data.json)
            heroes_alive = any(g["kind"] == "hero" and g["alive"] for g in self.battle.groups)
            deployed_heroes = [g for g in self.battle.groups if g["kind"] == "hero"]
            if deployed_heroes and heroes_alive and not self._revive_cast:
                self._revive_cast = True
                return self.reward_weights["penalty_early_revive"]
            self._revive_cast = True
        self._spell_history.append((card["id"], tx, ty, now))
        return 0.0

    # -- observation -----------------------------------------------------------------
    def _observation(self) -> dict:
        grid = np.zeros((C, BATTLE_MAP, BATTLE_MAP), dtype=np.float32)
        battle = self.battle

        def stamp(channel: int, gx: int, gy: int, value: float, side: int = 1) -> None:
            for dy in range(side):
                for dx in range(side):
                    x, y = gx + dx, gy + dy
                    if 0 <= x < VISION_GRID and 0 <= y < VISION_GRID:
                        grid[channel, y + GRID_OFFSET, x + GRID_OFFSET] = value

        # 0 deployable, 1 wall, 2/3 DPS maps, 4 key targets, 5 building hp
        for obj in self.layout.get("objects", []):
            code, x, y = obj["code"], int(obj["x"]), int(obj["y"])
            side = constants.CATALOG_BY_CODE[code].side
            if code == "W":
                stamp(1, x, y, 1.0)
            else:
                dps = 1.0 if code in engine_client.DEFENSE_CODES else 0.0
                stamp(2, x, y, dps * (0.0 if code in AIR_ONLY else 1.0), side)
                stamp(3, x, y, dps * (1.0 if code not in GROUND_ONLY else 0.0), side)
                if code in KEY_TARGET_CODES:
                    stamp(4, x, y, 1.0, side)
        for building in battle.buildings:
            if building["code"] == "W" or building["dead"]:
                continue
            ratio = max(0.0, building["hp"] / building["max_hp"])
            stamp(5, int(building["x"] - building["side"] / 2),
                  int(building["y"] - building["side"] / 2), ratio, building["side"])
        # 0 deployable from the precomputed mask
        grid[0, GRID_OFFSET:GRID_OFFSET + VISION_GRID,
             GRID_OFFSET:GRID_OFFSET + VISION_GRID] = self.deployable_mask.astype(np.float32)
        # 6 friendly, 7 enemy threat, 8 spell zones
        for group in battle.groups:
            if group["alive"]:
                stamp(6, int(group["x"]), int(group["y"]),
                      min(1.0, group["hp"] / max(1.0, group["max_hp"])))
        for unit in battle.castle_units:
            if unit["alive"]:
                stamp(7, int(unit["x"]), int(unit["y"]), 1.0)
        for tesla_event in battle.events:
            if tesla_event["kind"] == "trapTriggered" and tesla_event["code"] == "TE":
                stamp(7, int(tesla_event["x"]), int(tesla_event["y"]), 1.0)
        for zone in battle._spell_zones:
            stamp(8, int(zone["x"]), int(zone["y"]), 1.0)
        # 9 trap prior (revealed when triggered), 10 fog of war
        for trap in self._prior.traps:
            prior_value = 0.5
            triggered = next((t for t in battle.traps
                              if t["x"] == trap["x"] and t["y"] == trap["y"]
                              and t.get("detonated")), None)
            value = 1.0 if triggered else prior_value
            stamp(9, int(trap["x"]), int(trap["y"]), value,
                  constants.CATALOG_BY_CODE[trap["code"]].side)
            # fog: hidden until triggered in stage 2; known in stage 1
            stamp(10, int(trap["x"]), int(trap["y"]),
                  1.0 if (triggered or self.env_mode == "stage_1_known") else 0.0,
                  constants.CATALOG_BY_CODE[trap["code"]].side)

        # global vector
        tick_ratio = battle.time / battle.stats["battle_seconds"]
        values = [tick_ratio, battle.destruction() / 100.0, battle.stars() / 3.0]
        values += [min(1.0, count / max(1, int(card.get("count", 1))))
                   for count, card in zip(self.remaining, self.cards)]
        heroes = self.army.get("heroes", [])
        hero_groups = [g for g in battle.groups if g["kind"] == "hero"]
        for index, hero in enumerate((heroes or [{}])):
            group = next((g for g in hero_groups if g.get("id") == hero.get("id")), None)
            alive = 1.0 if group is not None and group["alive"] else 0.0
            hp_ratio = group["hp"] / max(1.0, group["max_hp"]) if group else 0.0
            ability = 1.0 if index < len(self.hero_ability_used) and not self.hero_ability_used[index] else 0.0
            values += [alive, hp_ratio, ability]
        siege_group = next((g for g in battle.groups if g["kind"] == "siege"), None)
        values += [1.0 if siege_group is None else 0.0,          # siege available (not deployed)
                   1.0 if siege_group is not None and siege_group["alive"] else 0.0,
                   1.0]                                          # recall ready (abstract)
        modifier_onehot = [0.0, 0.0, 0.0, 0.0]
        if self.modifier_onehot_index is not None:
            modifier_onehot[self.modifier_onehot_index] = 1.0
        values += modifier_onehot
        expected = self._global_size()
        values = (values + [0.0] * expected)[:expected]
        return {"grid": grid, "global": np.asarray(values, dtype=np.float32)}

    def _info(self) -> dict:
        return {"tick": int(constants.tick_at_second(self.battle.time)),
                "destruction": self.battle.destruction(), "stars": self.battle.stars(),
                "remaining": list(self.remaining),
                "env_mode": self.env_mode,
                "backend": "mock", "disclaimer": engine_client.MOCK_STATS_DISCLAIMER}

    # -- strict action masks -----------------------------------------------------
    def action_masks(self) -> dict:
        """Masks per action subspace: True = legal."""
        battle = self.battle
        action_type_mask = np.ones(5, dtype=bool)          # WAIT always legal
        card_mask = np.zeros(self.n_cards, dtype=bool)
        for index, card in enumerate(self.cards):
            if self.remaining[index] > 0:
                card_mask[index] = True
        # tile legality: deployable for troops/heroes/siege; the full map is
        # legal while any spell/recall remains (blueprint Phase 5 masking).
        tile_mask = np.zeros(BATTLE_MAP * BATTLE_MAP, dtype=bool)
        for tile in range(BATTLE_MAP * BATTLE_MAP):
            tx, ty = tile % BATTLE_MAP, tile // BATTLE_MAP
            gx, gy = constants.native_tile_to_grid(tx, ty)
            tile_mask[tile] = bool(self.deployable_mask[gy, gx])
        if any(card["kind"] == "spell" and self.remaining[index] > 0
               for index, card in enumerate(self.cards)):
            tile_mask[:] = True
        return {"action_type": action_type_mask, "card_idx": card_mask, "tile_idx": tile_mask}


# -------------------------------------------------------------------------------------
# defaults for smoke runs / tests (clearly synthetic)
# -------------------------------------------------------------------------------------
def _default_layout() -> dict:
    return {"objects": [
        {"code": "TH", "x": 20, "y": 20}, {"code": "CC", "x": 26, "y": 21},
        {"code": "CN", "x": 12, "y": 12}, {"code": "AT", "x": 33, "y": 14},
        {"code": "AD", "x": 14, "y": 32}, {"code": "IT", "x": 30, "y": 30},
        *[{"code": "W", "x": x, "y": 17} for x in range(17, 29)],
        *[{"code": "W", "x": x, "y": 28} for x in range(17, 29)],
    ], "town_hall_level": 17}


def _default_army() -> dict:
    return {
        "units": [{"id": 4000110, "name": "Root Rider", "level": 3, "count": 5},
                  {"id": 4000001, "name": "Archer", "level": 8, "count": 12}],
        "spells": [{"id": 26000002, "name": "Rage Spell", "level": 5, "count": 2}],
        "heroes": [{"id": 28000001, "name": "Archer Queen", "level": 65}],
        "siege": {"id": 4000087, "name": "Log Launcher", "level": 5},
    }


def _normalize_army(army: dict) -> dict:
    army.setdefault("units", [])
    army.setdefault("spells", [])
    army.setdefault("heroes", [])
    army.setdefault("siege", None)
    return army
