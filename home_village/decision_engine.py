"""
decision_engine.py — Home Village Raid Decision Engine (50 / 25 / 25 Rule)
========================================================================
Combines Raid Available Loot OCR and Base Layout Computer Vision into a
mathematically grounded attack recommendation:

Scoring Model (Total: 100 Points):
- 50% Available Loot (Gold, Elixir, Dark Elixir vs user targets)
- 25% Outer Resource Collectors (perimeter access without breaking core walls)
- 25% Electro Dragon Clustering (compact base layout for chain lightning)

Decision:
- Score >= min_score (default 60) -> ATTACK (Pass)
- Score <  min_score             -> SKIP / NEXT (Fail)
"""

from typing import Dict, Any, Optional
from .loot_scanner import RaidLootScanner
from .base_scanner import BaseLayoutScanner


class BaseDecisionEngine:
    """Evaluates scouting targets and decides whether to attack or skip."""

    def __init__(self,
                 target_gold: int = 350000,
                 target_elixir: int = 350000,
                 target_dark_elixir: int = 3500,
                 min_pass_score: float = 60.0):
        self.target_gold = target_gold
        self.target_elixir = target_elixir
        self.target_dark_elixir = target_dark_elixir
        self.min_pass_score = min_pass_score

        self.loot_scanner = RaidLootScanner()
        self.base_scanner = BaseLayoutScanner()

    def evaluate_scores(self,
                        loot_res: Dict[str, Any],
                        base_res: Optional[Dict[str, Any]] = None,
                        min_score: Optional[float] = None,
                        target_g: Optional[int] = None,
                        target_e: Optional[int] = None,
                        target_de: Optional[int] = None) -> Dict[str, Any]:
        """
        Computes the 50/25/25 score breakdown.

        Parameters:
            loot_res: Output from RaidLootScanner.scan_image()
            base_res: Output from BaseLayoutScanner.scan_base() (optional)
            min_score: Minimum passing score (defaults to self.min_pass_score)
            target_g, target_e, target_de: Optional target loot overrides
        """
        tg = target_g if target_g is not None else self.target_gold
        te = target_e if target_e is not None else self.target_elixir
        tde = target_de if target_de is not None else self.target_dark_elixir
        pass_threshold = min_score if min_score is not None else self.min_pass_score

        gold = loot_res.get("gold") or 0
        elixir = loot_res.get("elixir") or 0
        dark_elixir = loot_res.get("dark_elixir") or 0

        # ── 1. Calculate Loot Score (50 Points Max) ──
        if tde > 0:
            # 20 pts Gold + 20 pts Elixir + 10 pts Dark Elixir
            s_gold = min(20.0, (gold / tg) * 20.0) if tg > 0 else 20.0
            s_elixir = min(20.0, (elixir / te) * 20.0) if te > 0 else 20.0
            s_de = min(10.0, (dark_elixir / tde) * 10.0)
            score_loot = round(s_gold + s_elixir + s_de, 1)
        else:
            # 25 pts Gold + 25 pts Elixir
            s_gold = min(25.0, (gold / tg) * 25.0) if tg > 0 else 25.0
            s_elixir = min(25.0, (elixir / te) * 25.0) if te > 0 else 25.0
            s_de = 0.0
            score_loot = round(s_gold + s_elixir, 1)

        # ── 2. Calculate Base Outer Collectors Score (25 Points Max) ──
        outer_ratio = 0.0
        outer_count = 0
        total_collectors = 0
        if base_res and base_res.get("success"):
            outer_ratio = base_res.get("outer_ratio", 0.0)
            outer_count = base_res.get("outer_collector_count", 0)
            total_collectors = base_res.get("total_collector_count", 0)
            score_outer = round(min(25.0, outer_ratio * 25.0), 1)
        else:
            # Default neutral score if base scan was skipped
            score_outer = 12.5

        # ── 3. Calculate Electro Dragon Chain Lightning Score (25 Points Max) ──
        chain_val = 0.0
        if base_res and base_res.get("success"):
            chain_val = base_res.get("chain_value", 0.5)
            score_edrag = round(min(25.0, chain_val * 25.0), 1)
        else:
            score_edrag = 12.5

        # ── Total Score & Decision ──
        total_score = round(score_loot + score_outer + score_edrag, 1)
        passed = bool(total_score >= pass_threshold)

        # Format human-friendly loot summary
        g_k = f"{gold // 1000}k" if gold >= 1000 else str(gold)
        e_k = f"{elixir // 1000}k" if elixir >= 1000 else str(elixir)
        de_k = f"{dark_elixir / 1000:.1f}k" if dark_elixir >= 1000 else str(dark_elixir)

        summary = (
            f"🎯 Base Evaluation: Score {total_score:.1f}/100 [Target >= {pass_threshold:.0f}] -> "
            f"{'⚔️ ATTACK' if passed else '⏩ NEXT'}\n"
            f"   💰 Loot: {score_loot:.1f}/50 (🪙 {g_k}, 🧪 {e_k}, 💧 {de_k})\n"
            f"   🏰 Outer Collectors: {score_outer:.1f}/25 ({outer_count}/{total_collectors} outside, {outer_ratio*100:.0f}%)\n"
            f"   ⚡ Edrag Clustering: {score_edrag:.1f}/25 (Chain index {chain_val*100:.0f}%)"
        )

        return {
            "passed": passed,
            "total_score": total_score,
            "min_pass_score": pass_threshold,
            "score_loot": score_loot,
            "score_outer": score_outer,
            "score_edrag": score_edrag,
            "gold": gold,
            "elixir": elixir,
            "dark_elixir": dark_elixir,
            "outer_ratio": outer_ratio,
            "outer_count": outer_count,
            "total_collectors": total_collectors,
            "chain_value": chain_val,
            "summary": summary
        }

    def evaluate_screenshot(self,
                            img_bgr,
                            min_score: Optional[float] = None,
                            target_g: Optional[int] = None,
                            target_e: Optional[int] = None,
                            target_de: Optional[int] = None,
                            fast_fail: bool = True) -> Dict[str, Any]:
        """
        Runs both scans on a full BlueStacks window image.
        If fast_fail is True and loot is < 15% of targets, skips the base scan to save time.
        """
        tg = target_g if target_g is not None else self.target_gold
        te = target_e if target_e is not None else self.target_elixir
        tde = target_de if target_de is not None else self.target_dark_elixir

        # 1. Left side loot scan
        loot_res = self.loot_scanner.scan_image(img_bgr)

        # Fast-fail check
        gold = loot_res.get("gold") or 0
        elixir = loot_res.get("elixir") or 0
        dark_elixir = loot_res.get("dark_elixir") or 0

        if fast_fail and (gold + elixir) < ((tg + te) * 0.15):
            # Extremely poor base (< 15% of loot targets) — fast fail
            return self.evaluate_scores(loot_res, base_res=None, min_score=min_score,
                                        target_g=tg, target_e=te, target_de=tde)

        # 2. Central battlefield base layout scan
        base_res = self.base_scanner.scan_base(img_bgr)

        return self.evaluate_scores(loot_res, base_res, min_score=min_score,
                                    target_g=tg, target_e=te, target_de=tde)
