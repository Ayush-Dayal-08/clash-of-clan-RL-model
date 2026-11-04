import unittest
import os
from hand.account_switcher import AccountSwitcher
from hand.sequence_runner import SequenceRunner
from hand.village_extractor import VillageExtractor
from spine.contracts import Command, CommandType, EventType

class TestHand(unittest.TestCase):
    def setUp(self):
        self.cal_path = os.path.join("scratch", "test_calibration.json")
        if os.path.exists(self.cal_path):
            os.remove(self.cal_path)
        self.switcher = AccountSwitcher(calibration_path=self.cal_path)
        self.runner = SequenceRunner()
        self.extractor = VillageExtractor(seq_runner=self.runner, live_mode=False)

    def tearDown(self):
        if os.path.exists(self.cal_path):
            os.remove(self.cal_path)

    def test_account_switch_slot_valid(self):
        cmd = Command(
            CommandType.SWITCH_ACCOUNT,
            payload={"slot_index": 2, "account_tag": "#GGULV9YY0"}
        )
        evt = self.switcher.switch_account(cmd)
        self.assertTrue(evt.success)
        self.assertEqual(evt.event_type, EventType.ACCOUNT_SWITCHED)
        self.assertEqual(evt.payload["slot_index"], "2")

    def test_account_switch_slot_invalid(self):
        cmd = Command(
            CommandType.SWITCH_ACCOUNT,
            payload={"slot_index": 99}
        )
        evt = self.switcher.switch_account(cmd)
        self.assertFalse(evt.success)
        self.assertEqual(evt.event_type, EventType.COMMAND_FAILED)

    def test_sequence_runner_finds_rdc(self):
        cmd = Command(
            CommandType.EXECUTE_SEQUENCE,
            payload={"sequence_name": "rdc.json"}
        )
        evt = self.runner.execute_sequence(cmd)
        self.assertTrue(evt.success)
        self.assertGreater(evt.payload["actions_executed"], 0)

    def test_village_extractor_simulated(self):
        cmd = Command(
            CommandType.EXTRACT_VILLAGE_DATA,
            payload={"sequence_name": "rdc.json"}
        )
        evt = self.extractor.extract_village_data(cmd)
        self.assertTrue(evt.success)
        self.assertEqual(evt.event_type, EventType.VILLAGE_DATA_READY)
        self.assertFalse(evt.payload["live"])

if __name__ == '__main__':
    unittest.main()
