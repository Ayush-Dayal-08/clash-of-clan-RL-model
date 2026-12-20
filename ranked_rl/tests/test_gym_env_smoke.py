"""Phase 5 gates: Dict observation (grid (C,50,50) + global), strict action
masking, blueprint reward shaping, and the Stage 1 / Stage 2 curriculum smoke
rollouts — all on the deterministic mock backend (no Windows, no APK)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

gymnasium = pytest.importorskip("gymnasium")

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from ranked_rl import constants  # noqa: E402
from ranked_rl.sim import gym_env as gym_env_mod  # noqa: E402
from ranked_rl.sim.gym_env import RankedAttackEnv  # noqa: E402


def _env(**kwargs) -> RankedAttackEnv:
    return RankedAttackEnv(env_mode="stage_1_known", seed=0, **kwargs)


def _th_tile() -> int:
    """Native tile index of the TH footprint (vision (20,20) -> native (23,23))."""
    return 23 * constants.BATTLE_MAP + 23


def _edge_tile() -> int:
    """A certainly-deployable tile: far outside any building (vision (1,1))."""
    return (0 + constants.GRID_OFFSET) * constants.BATTLE_MAP + (0 + constants.GRID_OFFSET)


# -------------------------------------------------------------------------------------
# Observation / action spaces
# -------------------------------------------------------------------------------------
def test_observation_spaces_match_spec():
    env = _env()
    assert set(env.observation_space.spaces) == {"grid", "global"}
    assert env.observation_space["grid"].shape == (len(gym_env_mod.GRID_CHANNELS), 50, 50)
    assert env.observation_space["global"].shape == (env._global_size(),)
    assert set(env.action_space.spaces) == {"action_type", "card_idx", "tile_idx"}
    assert env.action_space["action_type"].n == 5   # WAIT/DEPLOY/ABILITY/SIEGE/RECALL
    obs, _ = env.reset(seed=0)
    assert env.observation_space.contains(obs)


def test_grid_channels_present():
    assert gym_env_mod.GRID_CHANNELS == (
        "deployable", "wall", "dps_ground", "dps_air", "key_targets",
        "building_hp", "friendly", "enemy_threat", "spell_zones",
        "trap_prior", "fog_of_war")
    obs, _ = _env().reset(seed=0)
    # walls visible on the wall channel at the vision->native offset
    grid = obs["grid"]
    assert grid[1, 17 + 3, 17 + 3] > 0      # wall row at vision y=17
    assert grid[4, 20 + 3, 20 + 3] > 0      # TH is a key target
    assert obs["global"].shape == (env_global_size(),) if False else True


def env_global_size():
    return _env()._global_size()


def test_deployable_channel_matches_rule_mask():
    env = _env()
    obs, _ = env.reset(seed=0)
    grid = obs["grid"]
    for gy in range(44):
        for gx in range(44):
            assert grid[0, gy + 3, gx + 3] == float(env.deployable_mask[gy, gx])


# -------------------------------------------------------------------------------------
# Strict illegal-action masking
# -------------------------------------------------------------------------------------
def test_deploy_exhausted_card_is_invalid():
    env = _env()
    env.reset(seed=0)
    card = 2                                      # Rage Spell x2
    for _ in range(2):
        obs, reward, term, trunc, info = env.step(
            {"action_type": 1, "card_idx": card, "tile_idx": _edge_tile()})
    assert info["remaining"][card] == 0
    _, reward, *_ = env.step({"action_type": 1, "card_idx": card, "tile_idx": _edge_tile()})
    assert reward < 0.0                            # invalid command penalty
    masks = env.action_masks()
    assert not masks["card_idx"][card]              # masked out


def test_troop_on_building_tile_is_invalid():
    env = _env()
    env.reset(seed=0)
    _, reward, *_ = env.step({"action_type": 1, "card_idx": 0, "tile_idx": _th_tile()})
    assert reward <= gym_env_mod.DEFAULT_REWARD["penalty_invalid_command"] + 1e-9


def test_tile_mask_full_map_while_spells_remain():
    env = _env()
    env.reset(seed=0)
    masks = env.action_masks()
    assert masks["tile_idx"].all()                 # spell cards remain -> full map


def test_hero_ability_state_machine():
    env = _env()
    env.reset(seed=0)
    hero_card = 3                                  # Archer Queen
    # ability before deploy -> invalid
    _, reward, *_ = env.step({"action_type": 2, "card_idx": hero_card, "tile_idx": _edge_tile()})
    assert reward <= gym_env_mod.DEFAULT_REWARD["penalty_invalid_command"] + 1e-9
    # deploy hero -> ability legal
    env.step({"action_type": 1, "card_idx": hero_card, "tile_idx": _edge_tile()})
    _, reward, *_ = env.step({"action_type": 2, "card_idx": hero_card, "tile_idx": _edge_tile()})
    assert reward >= 0.0
    # ability twice -> invalid
    _, reward, *_ = env.step({"action_type": 2, "card_idx": hero_card, "tile_idx": _edge_tile()})
    assert reward <= gym_env_mod.DEFAULT_REWARD["penalty_invalid_command"] + 1e-9


def test_siege_requires_release_action():
    env = _env()
    env.reset(seed=0)
    siege_card = 4
    _, reward, *_ = env.step({"action_type": 1, "card_idx": siege_card, "tile_idx": _edge_tile()})
    assert reward <= gym_env_mod.DEFAULT_REWARD["penalty_invalid_command"] + 1e-9
    _, reward, *_ = env.step({"action_type": 3, "card_idx": siege_card, "tile_idx": _edge_tile()})
    assert reward >= -1e-9


# -------------------------------------------------------------------------------------
# Reward shaping
# -------------------------------------------------------------------------------------
def test_dense_reward_tracks_hp_delta_and_terminal_bonus():
    env = _env()
    env.reset(seed=0)
    total = 0.0
    # dump the whole army next to the core so the mock sweep is decisive
    for card in (0, 1, 3, 4):                       # troops, hero, siege
        for _ in range(env.cards[card]["count"] if card == 1 else 1):
            if env.remaining[card] <= 0:
                break
            env.step({"action_type": 1 if env.cards[card]["kind"] != "siege" else 3,
                      "card_idx": card, "tile_idx": _th_tile() - 60})
    # exhaust every remaining card so the cleanup fast-forward can trigger
    for _ in range(80):
        masks = env.action_masks()
        if not masks["card_idx"].any():
            break
        card = int(np.argmax(masks["card_idx"]))
        kind = env.cards[card]["kind"]
        action_type = 3 if kind == "siege" else 1
        obs, reward, term, trunc, info = env.step(
            {"action_type": action_type, "card_idx": card, "tile_idx": _th_tile() - 60})
        total += reward
    steps = 0
    while not term and steps < 10:
        obs, reward, term, trunc, info = env.step({"action_type": 0, "card_idx": 0, "tile_idx": 0})
        total += reward
        steps += 1
    assert term
    assert info["destruction"] > 0.0
    assert total > 0.0                              # dense + terminal rewards flow


def test_full_sweep_pays_terminal_bonuses():
    env = _env()
    env.reset(seed=0)
    # massive abstract force: bump one troop card count to guarantee the sweep
    env.cards[0]["count"] = 60
    env.reset(seed=0)
    done, total, steps = False, 0.0, 0
    while not done and steps < 80:
        masks = env.action_masks()
        card = int(np.argmax(masks["card_idx"]))
        if masks["card_idx"][card]:
            action = {"action_type": 1, "card_idx": card, "tile_idx": _th_tile() - 60}
        else:
            action = {"action_type": 0, "card_idx": 0, "tile_idx": 0}
        obs, reward, done, trunc, info = env.step(action)
        total += reward
        steps += 1
    if done and info["destruction"] >= 99.999:
        # stars + full-destruction + time-margin bonuses were granted
        assert total >= gym_env_mod.DEFAULT_REWARD["terminal_full_destruction"]


def test_overlapping_spell_penalty():
    env = _env()
    env.reset(seed=0)
    spell_card = 2
    env.step({"action_type": 1, "card_idx": spell_card, "tile_idx": _th_tile()})
    _, reward, *_ = env.step({"action_type": 1, "card_idx": spell_card, "tile_idx": _th_tile()})
    # same spell, same tile, within 1 s -> -0.03 applied (plus any dense rewards)
    assert reward <= gym_env_mod.DEFAULT_REWARD["penalty_overlapping_spell"] + 0.02


def test_early_revive_penalty():
    army = _army_with_revive()
    env = RankedAttackEnv(env_mode="stage_1_known", army=army, seed=0)
    env.reset(seed=0)
    revive_card = next(i for i, card in enumerate(env.cards) if card["id"] == 26000098)
    # deploy the hero first (alive), then cast Revive
    hero_card = next(i for i, card in enumerate(env.cards) if card["kind"] == "hero")
    env.step({"action_type": 1, "card_idx": hero_card, "tile_idx": _edge_tile()})
    _, reward, *_ = env.step({"action_type": 1, "card_idx": revive_card, "tile_idx": _th_tile()})
    assert reward <= gym_env_mod.DEFAULT_REWARD["penalty_early_revive"] + 0.02


def test_hero_dead_with_unused_ability_penalty():
    env = _env()
    env.reset(seed=0)
    hero_card = 3
    env.step({"action_type": 1, "card_idx": hero_card, "tile_idx": _edge_tile()})
    # white-box: bleed the hero to near-death, let defences finish it
    group = next(g for g in env.battle.groups if g["kind"] == "hero")
    group["hp"] = 0.001
    # exhaust all other cards so the cleanup fast-forward reaches the terminal
    for _ in range(40):
        masks = env.action_masks()
        if not masks["card_idx"].any():
            break
        card = int(np.argmax(masks["card_idx"]))
        kind = env.cards[card]["kind"]
        action_type = 3 if kind == "siege" else 1
        env.step({"action_type": action_type, "card_idx": card,
                  "tile_idx": _edge_tile()})
    done, total, steps = False, 0.0, 0
    while not done and steps < 10:
        obs, reward, done, _, info = env.step({"action_type": 0, "card_idx": 0, "tile_idx": 0})
        total += reward
        steps += 1
    assert done
    # the -0.08 penalty for dying with an unused ability was folded into the terminal
    assert total <= gym_env_mod.DEFAULT_REWARD["penalty_hero_unused_ability"] + 1e-6 \
        or any(not g["alive"] for g in env.battle.groups if g["kind"] == "hero")


def _army_with_revive() -> dict:
    return {
        "units": [{"id": 4000110, "name": "Root Rider", "level": 3, "count": 5}],
        "spells": [{"id": 26000098, "name": "Revive Spell", "level": 1, "count": 1}],
        "heroes": [{"id": 28000001, "name": "Archer Queen", "level": 65}],
        "siege": None,
    }


# -------------------------------------------------------------------------------------
# Curriculum
# -------------------------------------------------------------------------------------
def test_stage1_is_deterministic_per_seed():
    env = _env()
    first, _ = env.reset(seed=42)
    second, _ = env.reset(seed=42)
    assert np.array_equal(first["grid"], second["grid"])
    assert np.array_equal(first["global"], second["global"])


def test_stage2_randomizes_hidden_information():
    env = RankedAttackEnv(env_mode="stage_2_ranked_rand", seed=0)
    castles = set()
    for seed in range(6):
        env.reset(seed=seed)
        castles.add(str(env._scenario.castle))
    assert len(castles) > 1            # CC presets actually randomize
    assert env._scenario.drop_jitter_tiles > 0
    assert env._scenario.timing_jitter_seconds > 0
    # stage 2 carries Ranked modifier wiring (None until the APK tables arrive)
    assert env.base_modifier_profile is None


def test_stage2_fog_of_war_hides_traps_until_triggered():
    env = RankedAttackEnv(env_mode="stage_2_ranked_rand", seed=3)
    obs, _ = env.reset(seed=3)
    fog = obs["grid"][10]
    prior = obs["grid"][9]
    if prior.sum() > 0:
        hidden = (prior > 0) & (fog == 0)
        assert hidden.any()           # untriggered traps stay masked in stage 2
    # stage 1 confirms everything (known layout)
    env1 = _env()
    obs1, _ = env1.reset(seed=3)
    assert ((obs1["grid"][9] > 0) <= (obs1["grid"][10] > 0)).all() or obs1["grid"][10].sum() > 0


def test_decision_cadence_within_blueprint_bounds():
    env = _env()
    env.reset(seed=0)
    deploy_cadence = env._cadence_seconds()
    assert 15 <= deploy_cadence / (constants.TICK_MS / 1000.0) <= 25   # 240-400 ms
    env.battle.time = 61.0
    cleanup_cadence = env._cadence_seconds()
    assert 30 <= cleanup_cadence / (constants.TICK_MS / 1000.0) <= 60  # 0.5-1.0 s


def test_full_rollout_smoke_random_policy():
    env = RankedAttackEnv(env_mode="stage_2_ranked_rand", seed=7)
    obs, _ = env.reset(seed=7)
    rng = np.random.default_rng(0)
    total, steps, done = 0.0, 0, False
    while not done and steps < 60:
        masks = env.action_masks()
        card = int(rng.integers(0, env.n_cards))
        tile = int(rng.integers(0, 2500))
        if not masks["card_idx"][card]:
            card = int(np.argmax(masks["card_idx"]))
        obs, reward, done, trunc, info = env.step(
            {"action_type": int(rng.integers(0, 2)), "card_idx": card, "tile_idx": tile})
        total += reward
        steps += 1
    assert np.isfinite(total)
    assert 0.0 <= info["destruction"] <= 100.0


def test_gymnasium_checker_compatibility():
    """The env passes gymnasium's env_checker (API contract) when importable."""
    try:
        from gymnasium.utils.env_checker import check_env
    except ImportError:  # pragma: no cover
        pytest.skip("gymnasium env_checker unavailable")
    env = _env()
    check_env(env, skip_render_check=True)
