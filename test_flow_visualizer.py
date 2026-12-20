"""
Unit Tests for flow_visualizer.py:
- Graph building (Dual Flows: Success & Failure)
- Static Security Bot Audit & Flaw Detection (Broken jumps, unbounded retry, loops, unreachable steps)
- Self-Healing Auto-Fix engine
- Dual-Script 2D & Flow Comparator
"""

import os
import unittest
import tempfile
import json
from flow_visualizer import SequenceGraphAnalyzer, ScriptComparator


class TestFlowVisualizer(unittest.TestCase):

    def test_01_dual_flow_edge_generation(self):
        """Verify graph builder generates both Success Flow and Failure Flow edges."""
        actions = [
            {
                "description": "Step 1 Attack",
                "click_type": "click",
                "on_success": "jump",
                "jump_target": 3,
                "on_failure": "jump",
                "fail_jump_target": 4
            },
            {
                "description": "Step 2 Wait",
                "click_type": "click",
                "on_success": "next",
                "on_failure": "wait_retry",
                "wait_timeout": 10.0,
                "timeout_action": "jump",
                "fail_jump_target": 1
            },
            {
                "description": "Step 3 Stage 2",
                "click_type": "click",
                "on_success": "restart"
            },
            {
                "description": "Step 4 Return",
                "click_type": "click",
                "on_success": "stop"
            }
        ]

        analyzer = SequenceGraphAnalyzer(actions)
        self.assertEqual(len(analyzer.nodes), 4)

        # Check Step 1 edges
        s1_edges = [e for e in analyzer.edges if e["from"] == 1]
        succ_edge = next(e for e in s1_edges if e["flow"] == "success")
        fail_edge = next(e for e in s1_edges if e["flow"] == "failure")
        self.assertEqual(succ_edge["to"], 3, "Success flow jumps to Step 3")
        self.assertEqual(fail_edge["to"], 4, "Failure flow jumps to Step 4")

        # Check Step 2 timeout edge
        s2_edges = [e for e in analyzer.edges if e["from"] == 2]
        s2_timeout = next(e for e in s2_edges if e["flow"] == "failure")
        self.assertEqual(s2_timeout["to"], 1, "Timeout flow jumps to Step 1")

    def test_02_broken_jump_detection(self):
        """Verify security bot catches broken jump targets (0 or > len)."""
        actions = [
            {
                "description": "Step 1",
                "on_success": "jump",
                "jump_target": 0  # Broken
            },
            {
                "description": "Step 2",
                "on_failure": "jump",
                "fail_jump_target": 99  # Out of range
            }
        ]

        analyzer = SequenceGraphAnalyzer(actions)
        flaws = analyzer.run_security_audit()
        broken_flaws = [f for f in flaws if f["type"] == "broken_jump"]

        self.assertEqual(len(broken_flaws), 2, "Both broken jumps must be detected")
        self.assertEqual(broken_flaws[0]["step"], 1)
        self.assertEqual(broken_flaws[1]["step"], 2)

    def test_03_unbounded_retry_freeze_detection(self):
        """Verify security bot flags pixel check with wait_timeout=0 as a freeze hazard."""
        actions = [
            {
                "description": "Step 1 Watch Pixel",
                "check_pixel": True,
                "reference_color": [255, 0, 0],
                "on_failure": "wait_retry",
                "wait_timeout": 0.0  # Infinite retry hazard
            }
        ]

        analyzer = SequenceGraphAnalyzer(actions)
        flaws = analyzer.run_security_audit()
        unbounded = [f for f in flaws if f["type"] == "unbounded_retry"]

        self.assertEqual(len(unbounded), 1, "Unbounded retry must be flagged")
        self.assertIn("Freeze Hazard", unbounded[0]["title"])

    def test_04_self_healing_auto_fix(self):
        """Verify applying auto-fix repairs the sequence in-memory."""
        actions = [
            {
                "description": "Step 1 Broken Target",
                "on_success": "jump",
                "jump_target": 0  # Broken
            },
            {
                "description": "Step 2 Target",
                "on_success": "next"
            }
        ]

        analyzer = SequenceGraphAnalyzer(actions)
        flaws = analyzer.run_security_audit()
        self.assertTrue(len(flaws) > 0)

        # Apply fix
        fixed = analyzer.apply_auto_fix(0)
        self.assertTrue(fixed, "Auto-fix should successfully apply")
        self.assertEqual(analyzer.actions[0]["jump_target"], 2, "Target 0 should be self-healed to Step 2")

        # Re-audit should now have zero broken jump flaws
        flaws_after = analyzer.run_security_audit()
        broken_after = [f for f in flaws_after if f["type"] == "broken_jump"]
        self.assertEqual(len(broken_after), 0, "Broken jump flaw must be resolved after self-healing")

    def test_05_cycle_detection(self):
        """Verify cycle detection identifies tight loops."""
        actions = [
            {"description": "Step 1", "on_success": "next"},
            {"description": "Step 2", "on_success": "jump", "jump_target": 4},
            {"description": "Step 3", "on_success": "next"},
            {"description": "Step 4", "on_success": "jump", "jump_target": 2}  # 2 <-> 4 cycle
        ]

        analyzer = SequenceGraphAnalyzer(actions)
        cycles = analyzer._find_cycles()
        self.assertTrue(any([2, 4] == c or [4, 2] == c for c in cycles), "Cycle 2 <-> 4 must be detected")

    def test_06_script_comparator_2d_diff(self):
        """Verify ScriptComparator computes added, removed, and modified step differences."""
        script_a = [
            {"click_type": "click", "x": 100, "y": 200, "delay_to_next": 1.0, "description": "Step 1"},
            {"click_type": "click", "x": 300, "y": 400, "delay_to_next": 0.5, "description": "Step 2 Old"}
        ]
        script_b = [
            {"click_type": "click", "x": 100, "y": 200, "delay_to_next": 1.0, "description": "Step 1"},
            {"click_type": "click", "x": 350, "y": 400, "delay_to_next": 2.0, "description": "Step 2 New"}, # modified
            {"click_type": "hotkey", "x": 500, "y": 600, "delay_to_next": 1.0, "description": "Step 3 Added"} # added
        ]

        res = ScriptComparator.compare(script_a, script_b)
        m = res["metrics"]
        self.assertEqual(m["total_a"], 2)
        self.assertEqual(m["total_b"], 3)
        self.assertEqual(m["identical"], 1)
        self.assertEqual(m["modified"], 1)
        self.assertEqual(m["added"], 1)
        self.assertEqual(m["removed"], 0)

    def test_07_save_and_reload_sequence(self):
        """Verify saving a visual sequence to JSON and reloading it in autoclicker ClickAction format."""
        from autoclicker import ClickAction
        from flow_visualizer import SEQUENCES_DIR

        test_file = "_test_n8n_export.json"
        test_path = os.path.join(SEQUENCES_DIR, test_file)

        raw_sequence = {
            "village_mode": "home",
            "loop_mode": "count",
            "loop_count": "5",
            "duration_minutes": "15",
            "actions": [
                {
                    "description": "Visual Step 1",
                    "click_type": "click",
                    "x": 250, "y": 450,
                    "delay_to_next": 1.2,
                    "on_success": "jump",
                    "jump_target": 2,
                    "on_failure": "skip",
                    "fail_jump_target": 1
                },
                {
                    "description": "Visual Step 2 Capacity Watch",
                    "click_type": "capacity_trigger",
                    "capacity_resource": "any_three",
                    "capacity_gold_limit": 5000000,
                    "on_success": "next",
                    "on_failure": "wait_retry",
                    "wait_timeout": 15.0,
                    "timeout_action": "jump",
                    "fail_jump_target": 1
                }
            ]
        }

        try:
            with open(test_path, "w", encoding="utf-8") as f:
                json.dump(raw_sequence, f, indent=2)

            # Reload and deserialize via ClickAction
            with open(test_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)

            actions = [ClickAction.from_dict(d) for d in loaded["actions"]]
            self.assertEqual(len(actions), 2)
            self.assertEqual(actions[0].description, "Visual Step 1")
            self.assertEqual(actions[0].x, 250)
            self.assertEqual(actions[0].jump_target, 2)
            self.assertEqual(actions[1].capacity_resource, "any_three")
            self.assertEqual(actions[1].wait_timeout, 15.0)
        finally:
            if os.path.exists(test_path):
                os.remove(test_path)


if __name__ == "__main__":
    unittest.main()
