"""Phase 3 gates (blueprint):
  * exact known-skeleton matches return Procrustes similarity > 0.90,
  * generated traps never overlap buildings/walls and never exceed class caps,
  * all 10 defending-CC presets from DiVitoTommaso sim/robust.js are present.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from ranked_rl import constants  # noqa: E402
from ranked_rl.vision import trap_prior  # noqa: E402


# -------------------------------------------------------------------------------------
# Fixtures: a compact TH17-style core skeleton with recorded hidden traps
# -------------------------------------------------------------------------------------
def _core_skeleton(name: str = "known-core", with_traps: bool = True) -> trap_prior.LayoutSkeleton:
    objects = [
        {"code": "TH", "x": 20, "y": 20},
        {"code": "CC", "x": 25, "y": 21},
        {"code": "EA", "x": 15, "y": 15},
        {"code": "IT", "x": 25, "y": 15}, {"code": "IT", "x": 16, "y": 25},
        {"code": "XB", "x": 12, "y": 20}, {"code": "XB", "x": 28, "y": 22},
        {"code": "AD", "x": 14, "y": 12}, {"code": "AD", "x": 30, "y": 14},
        {"code": "AD", "x": 12, "y": 30}, {"code": "AD", "x": 28, "y": 28},
        {"code": "CN", "x": 10, "y": 10}, {"code": "CN", "x": 34, "y": 12},
        {"code": "AT", "x": 10, "y": 34}, {"code": "AT", "x": 32, "y": 32},
        {"code": "WZ", "x": 22, "y": 12}, {"code": "WZ", "x": 14, "y": 33},
    ]
    # wall ring around the core (compact box)
    for x in range(17, 29):
        objects.append({"code": "W", "x": x, "y": 17})
        objects.append({"code": "W", "x": x, "y": 28})
    for y in range(18, 28):
        objects.append({"code": "W", "x": 17, "y": y})
        objects.append({"code": "W", "x": 28, "y": y})
    traps = []
    if with_traps:
        traps = [
            {"code": "TN", "x": 23, "y": 23},          # tornado by the Town Hall
            {"code": "GB", "x": 19, "y": 24}, {"code": "GB", "x": 26, "y": 18},
            {"code": "SM", "x": 21, "y": 15}, {"code": "SM", "x": 15, "y": 22},
            {"code": "BM", "x": 18, "y": 18}, {"code": "BM", "x": 27, "y": 27},
        ]
    return trap_prior.LayoutSkeleton(name=name, town_hall_level=17,
                                      objects=objects, traps=traps)


def _parsed_layout_from(skeleton: trap_prior.LayoutSkeleton,
                        jitter: float = 0.0, seed: int = 0,
                        include_traps: bool = False) -> dict:
    """Vision-style parsed layout: objects only (attacker cannot see traps)."""
    rng = np.random.default_rng(seed)
    objects = []
    for obj in skeleton.objects:
        x, y = obj["x"], obj["y"]
        if jitter:
            x += float(rng.integers(-int(jitter), int(jitter) + 1))
            y += float(rng.integers(-int(jitter), int(jitter) + 1))
        objects.append({"code": obj["code"], "x": int(x), "y": int(y)})
    return {"objects": objects, "town_hall_level": skeleton.town_hall_level}


# -------------------------------------------------------------------------------------
# Skeleton matching (Hungarian + Procrustes)
# -------------------------------------------------------------------------------------
def test_exact_skeleton_match_similarity_is_perfect():
    skeleton = _core_skeleton()
    parsed = _parsed_layout_from(skeleton)
    match = trap_prior.match_layout(
        trap_prior._load_vision_layout_from_dict(parsed), [skeleton])
    assert match.similarity > 0.90
    assert match.layout is skeleton or match.layout.name == skeleton.name
    assert match.matched_points >= 3


def test_infer_traps_inherits_matched_skeleton_traps():
    skeleton = _core_skeleton(with_traps=True)
    parsed = _parsed_layout_from(skeleton)
    prior = trap_prior.infer_traps(parsed, layout_db=[skeleton])
    assert prior.mode == "matched"
    assert prior.match["similarity"] > 0.90
    assert {t["code"] for t in prior.traps} == {"TN", "GB", "SM", "BM"}
    assert all(t["source"].startswith("skeleton:") for t in prior.traps)
    tornado = next(t for t in prior.traps if t["code"] == "TN")
    assert (tornado["x"], tornado["y"]) == (23, 23)
    assert tornado["confidence"] > 0.90


def test_jittered_parse_still_matches_above_threshold():
    skeleton = _core_skeleton()
    parsed = _parsed_layout_from(skeleton, jitter=1, seed=7)
    prior = trap_prior.infer_traps(parsed, layout_db=[skeleton])
    assert prior.mode == "matched" and prior.match["similarity"] > 0.90


def test_different_layout_falls_back_to_gap_heuristic():
    skeleton = _core_skeleton()
    # a completely different shape: everything on the diagonal edges
    other = trap_prior.LayoutSkeleton(
        name="different", town_hall_level=19,
        objects=[{"code": "TH", "x": 2, "y": 2}, {"code": "CC", "x": 41, "y": 41},
                 {"code": "EA", "x": 2, "y": 41}, {"code": "IT", "x": 41, "y": 2},
                 {"code": "AD", "x": 10, "y": 10}, {"code": "AD", "x": 33, "y": 33},
                 {"code": "CN", "x": 20, "y": 20}, {"code": "AT", "x": 25, "y": 30},
                 *[{"code": "W", "x": i, "y": i} for i in range(5, 40)]],
        traps=[{"code": "TN", "x": 3, "y": 3}])
    prior = trap_prior.infer_traps(_parsed_layout_from(other), layout_db=[skeleton])
    assert prior.mode == "gap_heuristic"
    assert prior.match["similarity"] < 0.90


# -------------------------------------------------------------------------------------
# Gap heuristic: constraints (never overlap, never exceed caps)
# -------------------------------------------------------------------------------------
def test_generated_traps_never_overlap_buildings_or_walls():
    skeleton = _core_skeleton(with_traps=False)
    parsed = _parsed_layout_from(skeleton)
    prior = trap_prior.infer_traps(parsed, layout_db=[], seed=1,
                                    caps={"TN": 1, "SM": 2, "GB": 2, "TE": 1,
                                          "BM": 4, "SP": 4, "AB": 2, "SK": 2})
    assert prior.mode == "gap_heuristic" and prior.traps
    occupied = trap_prior.occupied_map(
        trap_prior._load_vision_layout_from_dict(parsed))
    for trap in prior.traps:
        side = constants.CATALOG_BY_CODE[trap["code"]].side
        for dy in range(side):
            for dx in range(side):
                x, y = trap["x"] + dx, trap["y"] + dy
                assert not occupied[y, x], (trap["code"], x, y)


def test_generated_traps_respect_caps():
    skeleton = _core_skeleton(with_traps=False)
    parsed = _parsed_layout_from(skeleton)
    caps = {"TN": 1, "SM": 2, "GB": 3, "TE": 1, "BM": 2, "SP": 2, "AB": 1, "SK": 1}
    prior = trap_prior.infer_traps(parsed, layout_db=[], seed=2, caps=caps)
    counts = {}
    for trap in prior.traps:
        counts[trap["code"]] = counts.get(trap["code"], 0) + 1
        assert counts[trap["code"]] <= caps[trap["code"]]
    assert counts.get("TN", 0) == 1  # unique tornado slot fills first near the TH


def test_catalog_caps_are_the_default_bound():
    """Default caps come from the catalog limits (BM 9, SP 10, GB 9, AB 9, SM 10, SK 5, TN 1)."""
    assert all(constants.CAPS[code] == expected for code, expected in
               {"BM": 9, "SP": 10, "GB": 9, "AB": 9, "SM": 10, "SK": 5, "TN": 1}.items())


def test_trap_heatmap_shape_and_values():
    skeleton = _core_skeleton()
    prior = trap_prior.infer_traps(_parsed_layout_from(skeleton), layout_db=[skeleton])
    heat = trap_prior.trap_heatmap(prior)
    assert heat.shape == (constants.VISION_GRID, constants.VISION_GRID)
    assert 0.0 <= heat.min() and heat.max() <= 1.0 and heat.max() > 0.9


# -------------------------------------------------------------------------------------
# Defending CC presets (exact port of DiVitoTommaso sim/robust.js CASTLES)
# -------------------------------------------------------------------------------------
def test_ten_cc_presets_match_robust_js():
    expected = [
        [], [["electro-dragon", 2]], [["dragon", 3]], [["super-dragon", 1], ["dragon", 1]],
        [["inferno-dragon", 4]], [["lava-hound", 1], ["headhunter", 5]],
        [["ice-golem", 2], ["headhunter", 5]], [["super-minion", 5]],
        [["super-wizard", 4], ["headhunter", 3], ["archer", 2]],
        [["rocket-balloon", 3], ["super-minion", 3]],
    ]
    assert trap_prior.CC_PRESET_COUNT == 10
    for index, (name, composition) in enumerate(trap_prior.CC_PRESETS):
        assert list(composition) == expected[index], name
    # robust.js cycles presets by index modulo
    assert trap_prior.cc_preset(10) == trap_prior.cc_preset(0)
    assert trap_prior.cc_preset(13) == trap_prior.CC_PRESETS[3]


# -------------------------------------------------------------------------------------
# Layout DB integration (external NathanNT seed, optional when clone absent)
# -------------------------------------------------------------------------------------
def test_layout_db_seed_and_load(tmp_path):
    villages = paths_dir = None
    from ranked_rl import paths
    source = paths.NATHANNT_DIR / "examples" / "villages"
    if not source.is_dir():
        pytest.skip("NathanNT clone not present (external/ is user-supplied)")
    seeded = trap_prior.seed_layout_db(source, out_dir=tmp_path)
    assert seeded >= 15
    skeletons = trap_prior.load_layout_db(tmp_path)
    assert len(skeletons) >= 15
    th_levels = {s.town_hall_level for s in skeletons}
    assert 7 in th_levels and 19 in th_levels
    # skeletons carry real objects and (for modern bases) recorded traps
    th19 = next(s for s in skeletons if s.town_hall_level == 19)
    assert any(o["code"] == "TH" for o in th19.objects)
    assert all(o["code"] in constants.CATALOG_BY_CODE for o in th19.objects)


def test_procrustes_helpers_match_reference_semantics():
    """Direct port behaviour: dict_to_point_list + Hungarian + similarity formula."""
    base = {"AT": [{"x": 10.0, "y": 10.0}, {"x": 30.0, "y": 30.0}],
            "CN": [{"x": 5.0, "y": 5.0}]}
    shifted = {"AT": [{"x": 11.0, "y": 10.5}, {"x": 29.0, "y": 31.0}],
               "CN": [{"x": 5.5, "y": 5.0}]}
    m1, m2 = trap_prior.match_defenses(trap_prior.dict_to_point_list(base),
                                        trap_prior.dict_to_point_list(shifted))
    assert len(m1) == len(m2) == 3
    disparity, similarity = trap_prior.compute_procrustes_similarity(m1, m2)
    assert disparity is not None and 0.0 <= similarity <= 1.0
    assert similarity > 0.9  # tiny shift -> high similarity with k=10
