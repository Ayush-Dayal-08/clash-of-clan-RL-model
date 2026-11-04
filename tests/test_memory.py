import unittest
import os
import json
from brain.memory import GlobalMemoryGraph

SAMPLE_MAIN = {
    "tag": "#L80L2C2YQ",
    "timestamp": 1793723143,
    "buildings": [
        {"data": 1000001, "lvl": 17},
        {"data": 1000015, "lvl": 5, "cnt": 5},
        {"data": 1000064, "lvl": 1, "cnt": 1},
        {"data": 1000010, "lvl": 16, "cnt": 286},
        {"data": 1000000, "lvl": 12, "timer": 31851}
    ],
    "boosts": {"builder_boost": 17278}
}

SAMPLE_ACC3 = {
    "tag": "#R0J82RJVJ",
    "timestamp": 1793729260,
    "buildings": [
        {"data": 1000001, "lvl": 5, "cnt": 1},
        {"data": 1000015, "lvl": 1, "cnt": 2},
        {"data": 1000010, "lvl": 5, "cnt": 100}
    ]
}

SAMPLE_ACC2 = {
    "tag": "#GGULV9YY0",
    "timestamp": 1793729061,
    "buildings": [
        {"data": 1000001, "lvl": 8, "cnt": 1},
        {"data": 1000015, "lvl": 1, "cnt": 2},
        {"data": 1000010, "lvl": 6, "cnt": 126},
        {"data": 1000010, "lvl": 7, "cnt": 20}
    ]
}

class TestMemory(unittest.TestCase):
    def setUp(self):
        self.test_file = os.path.join("scratch", "test_accounts.json")
        if os.path.exists(self.test_file):
            os.remove(self.test_file)
        self.mem = GlobalMemoryGraph(accounts_file=self.test_file)

    def tearDown(self):
        if os.path.exists(self.test_file):
            os.remove(self.test_file)

    def test_update_main_account(self):
        snap = self.mem.update_account(SAMPLE_MAIN, custom_name="Main TH17")
        self.assertEqual(snap.tag, "#L80L2C2YQ")
        self.assertEqual(snap.th_level, 17)
        self.assertEqual(snap.priority, 0)
        self.assertEqual(snap.builder_count, 6)
        self.assertEqual(snap.potion_speed, 10.0)
        self.assertEqual(self.mem.get_main_account().tag, "#L80L2C2YQ")

    def test_update_feeder_accounts(self):
        acc3 = self.mem.update_account(SAMPLE_ACC3, custom_name="Mini TH5")
        self.assertEqual(acc3.th_level, 5)
        self.assertEqual(acc3.priority, 1)
        # All 100 walls are Level 5 (max for TH5) -> 0 unmaxed walls!
        self.assertEqual(acc3.unmaxed_walls_count, 0)
        self.assertEqual(acc3.wall_absorb_capacity_gold, 0)

        acc2 = self.mem.update_account(SAMPLE_ACC2, custom_name="Feeder TH8")
        self.assertEqual(acc2.th_level, 8)
        # 126 lvl 6 walls + 20 lvl 7 walls (all < lvl 8 max) = 146 unmaxed walls!
        self.assertGreater(acc2.unmaxed_walls_count, 100)
        self.assertGreater(acc2.wall_absorb_capacity_gold, 10000000)

    def test_persistence_reload(self):
        self.mem.update_account(SAMPLE_MAIN)
        self.mem.update_account(SAMPLE_ACC2)

        # Reload new instance from disk
        new_mem = GlobalMemoryGraph(accounts_file=self.test_file)
        self.assertEqual(len(new_mem.get_all_accounts()), 2)
        self.assertIsNotNone(new_mem.get_account("#L80L2C2YQ"))
        self.assertIsNotNone(new_mem.get_account("#GGULV9YY0"))

if __name__ == '__main__':
    unittest.main()
