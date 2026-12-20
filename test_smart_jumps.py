"""
Unit Tests for Smart Jump Pointer Re-indexing, Safety Alerts, and Reordering.
Tests verification of:
1. Auto-increment jump targets on insertion (_adjust_jumps_on_insert).
2. Auto-decrement jump targets on deletion (_adjust_jumps_on_delete).
3. Safety Alert and broken (0) flag when a target operation is deleted.
4. Permutation-based tracking on Move Up / Move Down (_adjust_jumps_on_reorder).
5. Pre-run sequence validation (_validate_sequence_jumps) stopping _start_clicker.
6. Runtime safe resolution (_resolve_jump_target) preventing crashes on broken jumps.
"""

import unittest
from unittest.mock import MagicMock, patch
from autoclicker import (
    AutoClickerApp, ClickAction,
    SUCCESS_JUMP, SUCCESS_NEXT, FAIL_JUMP, FAIL_WAIT_RETRY, TIMEOUT_JUMP
)


class TestSmartJumps(unittest.TestCase):

    def setUp(self):
        # Create an instance mock for AutoClickerApp without launching Tkinter GUI
        self.app = MagicMock(spec=AutoClickerApp)
        self.app.click_actions = []
        self.app._log = MagicMock()

    def test_01_adjust_jumps_on_insert(self):
        """
        Step 1 jumps to Step 3, Step 2 jumps to Step 4.
        Insert a new step at position 2 (insert_idx=1).
        Targets >= 2 must increment by 1:
        Step 1's target (3) -> 4.
        Step 2 (which becomes Step 3) target (4) -> 5.
        """
        act1 = ClickAction(description="Step 1", on_success=SUCCESS_JUMP, jump_target=3)
        act2 = ClickAction(description="Step 2", on_failure=FAIL_JUMP, fail_jump_target=4)
        act3 = ClickAction(description="Step 3", on_success=SUCCESS_NEXT)
        act4 = ClickAction(description="Step 4", on_success=SUCCESS_NEXT)

        self.app.click_actions = [act1, act2, act3, act4]

        # Call method directly from class
        AutoClickerApp._adjust_jumps_on_insert(self.app, insert_idx=1, count=1)

        self.assertEqual(act1.jump_target, 4, "Target 3 should shift to 4 after insertion at position 2")
        self.assertEqual(act2.fail_jump_target, 5, "Target 4 should shift to 5 after insertion at position 2")

    def test_02_adjust_jumps_on_insert_lower_target_unaffected(self):
        """
        Step 3 jumps back to Step 1.
        Insert a new step at position 3 (insert_idx=2).
        Target 1 is < 3, so it must NOT be modified.
        """
        act1 = ClickAction(description="Step 1")
        act2 = ClickAction(description="Step 2")
        act3 = ClickAction(description="Step 3", on_success=SUCCESS_JUMP, jump_target=1)

        self.app.click_actions = [act1, act2, act3]

        AutoClickerApp._adjust_jumps_on_insert(self.app, insert_idx=2, count=1)

        self.assertEqual(act3.jump_target, 1, "Target 1 (< inserted pos 3) should remain unchanged")

    def test_03_adjust_jumps_on_delete_shift_down(self):
        """
        Step 1 jumps to Step 4.
        Delete Step 2 (deleted_indices=[1]).
        Target 4 is > 2, so it must shift down by 1 to 3.
        """
        act1 = ClickAction(description="Step 1", on_success=SUCCESS_JUMP, jump_target=4)
        act2 = ClickAction(description="Step 2")
        act3 = ClickAction(description="Step 3")
        act4 = ClickAction(description="Step 4")

        self.app.click_actions = [act1, act2, act3, act4]

        broken_alerts, adjusted_count = AutoClickerApp._adjust_jumps_on_delete(self.app, deleted_indices=[1])

        self.assertEqual(len(broken_alerts), 0, "No targets were deleted, so no broken alerts")
        self.assertEqual(act1.jump_target, 3, "Target 4 must shift down to 3 after Step 2 deleted")
        self.assertEqual(adjusted_count, 1)

    def test_04_adjust_jumps_on_delete_target_deleted_safety_alert(self):
        """
        Step 1 jumps to Step 3. Step 2 jumps to Step 3 on failure.
        Delete Step 3 (deleted_indices=[2]).
        Targets pointing to Step 3 must be marked as 0 (broken) and Safety Alert recorded.
        """
        act1 = ClickAction(description="Step 1 Attack", on_success=SUCCESS_JUMP, jump_target=3)
        act2 = ClickAction(description="Step 2 Return", on_failure=FAIL_JUMP, fail_jump_target=3)
        act3 = ClickAction(description="Step 3 Stage 2")

        self.app.click_actions = [act1, act2, act3]

        broken_alerts, adjusted_count = AutoClickerApp._adjust_jumps_on_delete(self.app, deleted_indices=[2])

        self.assertEqual(len(broken_alerts), 2, "Both Step 1 and Step 2 had their target deleted")
        self.assertEqual(act1.jump_target, 0, "Step 1 target should be flagged as 0 (broken)")
        self.assertEqual(act2.fail_jump_target, 0, "Step 2 fail target should be flagged as 0 (broken)")
        self.assertIn("Success Jump was pointing to deleted Step #3", broken_alerts[0])
        self.assertIn("Failure/Timeout Jump was pointing to deleted Step #3", broken_alerts[1])

    def test_05_adjust_jumps_on_reorder_move_down_up(self):
        """
        Test Move Up and Move Down tracking using permutation mapping:
        Sequence:
        Step 1 (Target: 3)
        Step 2
        Step 3 (Target: 1)
        If Step 1 and Step 2 swap positions (perm_map: {1: 2, 2: 1, 3: 3}):
        - Step 1 (now at index 1) had target 3 -> stays 3.
        - Step 3 had target 1 -> must update to 2!
        """
        act1 = ClickAction(description="Op 1", on_success=SUCCESS_JUMP, jump_target=3)
        act2 = ClickAction(description="Op 2")
        act3 = ClickAction(description="Op 3", on_success=SUCCESS_JUMP, jump_target=1)

        self.app.click_actions = [act1, act2, act3]

        perm_map = {1: 2, 2: 1, 3: 3}
        AutoClickerApp._adjust_jumps_on_reorder(self.app, perm_map)

        self.assertEqual(act3.jump_target, 2, "Target pointing to old Step 1 must update to Step 2 after reorder")
        self.assertEqual(act1.jump_target, 3, "Target pointing to Step 3 must remain Step 3")

    @patch("tkinter.messagebox.showerror")
    def test_06_validate_sequence_jumps_catches_broken_and_out_of_range(self, mock_error):
        """
        Validation should catch:
        - Target <= 0 (deleted / broken)
        - Target > len(click_actions) (out of bounds)
        And display error modal, returning False.
        """
        act1 = ClickAction(description="Op 1", on_success=SUCCESS_JUMP, jump_target=0)  # Broken
        act2 = ClickAction(description="Op 2", on_failure=FAIL_JUMP, fail_jump_target=99)  # Out of range
        act3 = ClickAction(description="Op 3", on_failure=FAIL_WAIT_RETRY, timeout_action=TIMEOUT_JUMP, wait_timeout=5.0, fail_jump_target=0)

        self.app.click_actions = [act1, act2, act3]

        is_valid = AutoClickerApp._validate_sequence_jumps(self.app)
        self.assertFalse(is_valid, "Sequence with broken/out-of-range jumps must fail validation")
        self.assertTrue(mock_error.called, "Should show an error modal to user")

    @patch("tkinter.messagebox.showerror")
    def test_07_validate_sequence_jumps_passes_when_all_valid(self, mock_error):
        """
        Validation should pass (return True) when all jumps point to 1 <= target <= len.
        """
        act1 = ClickAction(description="Op 1", on_success=SUCCESS_JUMP, jump_target=2)
        act2 = ClickAction(description="Op 2", on_failure=FAIL_JUMP, fail_jump_target=1)

        self.app.click_actions = [act1, act2]

        is_valid = AutoClickerApp._validate_sequence_jumps(self.app)
        self.assertTrue(is_valid, "Valid jumps must pass validation")
        self.assertFalse(mock_error.called)

    def test_08_resolve_jump_target_runtime_safety(self):
        """
        Runtime safety check:
        If a target is valid, returns ('jump', target - 1).
        If a target is broken (0) or out of bounds, returns ('next', action_index + 1)
        and logs a warning, instead of crashing or jumping to step 1.
        """
        self.app.click_actions = [ClickAction(description=f"Step {i}") for i in range(5)]

        # Valid target
        res_valid = AutoClickerApp._resolve_jump_target(self.app, target=4, action_index=0, branch_name="Success")
        self.assertEqual(res_valid, ("jump", 3))

        # Broken target (0)
        res_broken = AutoClickerApp._resolve_jump_target(self.app, target=0, action_index=1, branch_name="Success")
        self.assertEqual(res_broken, ("next", 2), "Broken jump must safely fall back to next operation")
        self.assertTrue(self.app._log.called)

        # Out of bounds target (10 > 5)
        res_oob = AutoClickerApp._resolve_jump_target(self.app, target=10, action_index=2, branch_name="Failure")
        self.assertEqual(res_oob, ("next", 3), "Out-of-bounds jump must safely fall back to next operation")


if __name__ == "__main__":
    unittest.main()
