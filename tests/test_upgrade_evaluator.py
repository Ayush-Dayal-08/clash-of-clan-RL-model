import unittest
from brain.upgrade_evaluator import UpgradeEvaluator
from brain.event_knobs import EventKnobs
from spine.contracts import AccountSnapshot

SAMPLE_UPGRADES = [
    {"name": "Inferno Tower Lvl 10", "cost": 10000000, "currency": "Gold", "duration_sec": 864000}, # 10 days
    {"name": "Air Bomb Lvl 4", "cost": 1500000, "currency": "Gold", "duration_sec": 14400},       # 4 hours
    {"name": "Giant Bomb Lvl 5", "cost": 2500000, "currency": "Gold", "duration_sec": 20000},     # 5.5 hours
    {"name": "Dark Barracks Lvl 7", "cost": 4000000, "currency": "Elixir", "duration_sec": 432000} # 5 days
]

class TestUpgradeEvaluator(unittest.TestCase):
    def setUp(self):
        self.knobs = EventKnobs()
        self.knobs.reset_to_default()
        self.evaluator = UpgradeEvaluator(event_knobs=self.knobs)

    def test_rule_1_potion_lock(self):
        acc = AccountSnapshot(
            tag="#L80L2C2YQ", name="Main", th_level=17, lab_level=14,
            builder_count=6, free_builders=1, earliest_free_sec=50000,
            potion_speed=10.0, potion_remaining_sec=10000
        )
        res = self.evaluator.evaluate_builder_action(
            acc, SAMPLE_UPGRADES, current_gold=15000000, current_elixir=10000000,
            session_remaining_sec=3600
        )
        self.assertEqual(res["action"], "LOCK_POTION")
        self.assertEqual(res["target_upgrade"]["name"], "Inferno Tower Lvl 10")
        self.assertEqual(res["walls_to_dump"], 0) # No wall dumping during 10x potion!

    def test_rule_2_pre_break_micro_fit(self):
        # Session expiring in 300s (5m), planned 6h break (21600s)
        acc = AccountSnapshot(
            tag="#GGULV9YY0", name="Acc2", th_level=8, lab_level=6,
            builder_count=2, free_builders=1, earliest_free_sec=0,
            potion_speed=1.0, potion_remaining_sec=0
        )
        res = self.evaluator.evaluate_builder_action(
            acc, SAMPLE_UPGRADES, current_gold=5000000, current_elixir=5000000,
            session_remaining_sec=300.0, planned_break_sec=21600.0
        )
        self.assertEqual(res["action"], "MICRO_FIT_BREAK")
        # Should pick Giant Bomb (20000s <= 21600s), which closest fits the 6h break
        self.assertEqual(res["target_upgrade"]["name"], "Giant Bomb Lvl 5")

    def test_rule_4_lookahead_hold_walls(self):
        # Next builder finishes in 1 hour (3600s <= 7200s)
        acc = AccountSnapshot(
            tag="#L80L2C2YQ", name="Main", th_level=17, lab_level=14,
            builder_count=6, free_builders=1, earliest_free_sec=3600.0,
            potion_speed=1.0, potion_remaining_sec=0, unmaxed_walls_count=100
        )
        res = self.evaluator.evaluate_builder_action(
            acc, SAMPLE_UPGRADES, current_gold=12000000, current_elixir=12000000,
            session_remaining_sec=5000.0
        )
        self.assertEqual(res["action"], "STAGGER_HOLD_WALLS")
        self.assertIsNone(res["target_upgrade"])
        self.assertGreater(res["walls_to_dump"], 0)

    def test_hammer_jam_scaling(self):
        self.knobs.set_hammer_jam()
        acc = AccountSnapshot(
            tag="#L80L2C2YQ", name="Main", th_level=17, lab_level=14,
            builder_count=6, free_builders=2, earliest_free_sec=100000.0,
            potion_speed=1.0, potion_remaining_sec=0
        )
        # Inferno tower base cost is 10M -> with Hammer jam it is 5M!
        # With 6M gold, we have enough!
        res = self.evaluator.evaluate_builder_action(
            acc, SAMPLE_UPGRADES, current_gold=6000000, current_elixir=1000000,
            session_remaining_sec=5000.0
        )
        self.assertEqual(res["action"], "START_MAJOR_DEFENSE")
        self.assertEqual(res["target_upgrade"]["name"], "Inferno Tower Lvl 10")

    def test_autonomous_town_hall_upgrade(self):
        # Account 3 TH5 has all 100 walls maxed (unmaxed_walls_count = 0)
        # and has 600,000 gold (TH6 cost is 500,000 gold)
        acc = AccountSnapshot(
            tag="#R0J82RJVJ", name="Acc3_TH5", th_level=5, lab_level=3,
            builder_count=2, free_builders=2, earliest_free_sec=0,
            unmaxed_walls_count=0
        )
        res = self.evaluator.evaluate_builder_action(
            acc, available_upgrades=[], current_gold=600000, current_elixir=600000,
            session_remaining_sec=5000.0
        )
        self.assertEqual(res["action"], "UPGRADE_TOWN_HALL")
        self.assertEqual(res["target_upgrade"]["target_lvl"], 6)
        self.assertEqual(res["target_upgrade"]["cost"], 500000)
        self.assertIn("Autonomously upgrading Town Hall", res["reason"])

    def test_th_upgrade_ignores_heroes_and_troops(self):
        # Base has maxed walls and all structures, but Barbarian King & Archer research are available
        # According to user rule: Heroes and Troops MUST NOT BLOCK Town Hall upgrade!
        acc = AccountSnapshot(
            tag="#R0J82RJVJ", name="Acc3_TH7", th_level=7, lab_level=5,
            builder_count=2, free_builders=2, earliest_free_sec=0,
            unmaxed_walls_count=0 # Walls 100% maxed
        )
        hero_and_lab_upgrades = [
            {"name": "Barbarian King Lvl 3", "category": "hero", "cost": 15000, "duration_sec": 86400},
            {"name": "Archer Lvl 4", "category": "troop", "cost": 500000, "duration_sec": 172800}
        ]
        res = self.evaluator.evaluate_builder_action(
            acc, available_upgrades=hero_and_lab_upgrades, current_gold=2500000, current_elixir=2000000,
            session_remaining_sec=5000.0
        )
        # Should upgrade to TH8 (cost 2,000,000 Gold) despite hero and troop upgrades remaining!
        self.assertEqual(res["action"], "UPGRADE_TOWN_HALL")
        self.assertEqual(res["target_upgrade"]["target_lvl"], 8)
        self.assertEqual(res["target_upgrade"]["cost"], 2000000)

    def test_th_upgrade_blocked_by_defense_or_collector(self):
        # Base has an unfinished Cannon upgrade -> TH upgrade MUST NOT trigger!
        acc = AccountSnapshot(
            tag="#R0J82RJVJ", name="Acc3_TH7", th_level=7, lab_level=5,
            builder_count=2, free_builders=2, earliest_free_sec=0,
            unmaxed_walls_count=0
        )
        defense_upgrade = [
            {"name": "Cannon Lvl 8", "category": "defense", "cost": 400000, "duration_sec": 86400, "currency": "Gold"}
        ]
        res = self.evaluator.evaluate_builder_action(
            acc, available_upgrades=defense_upgrade, current_gold=2500000, current_elixir=2000000,
            session_remaining_sec=5000.0
        )
        self.assertNotEqual(res["action"], "UPGRADE_TOWN_HALL")
        self.assertEqual(res["action"], "START_MAJOR_DEFENSE")
        self.assertEqual(res["target_upgrade"]["name"], "Cannon Lvl 8")

    def test_th_upgrade_farm_for_gold_when_insufficient(self):
        # Base is structurally maxed, but gold is 100,000 (needs 500,000 for TH6)
        acc = AccountSnapshot(
            tag="#R0J82RJVJ", name="Acc3_TH5", th_level=5, lab_level=3,
            builder_count=2, free_builders=2, earliest_free_sec=0,
            unmaxed_walls_count=0
        )
        res = self.evaluator.evaluate_builder_action(
            acc, available_upgrades=[], current_gold=100000, current_elixir=100000,
            session_remaining_sec=5000.0
        )
        self.assertEqual(res["action"], "FARM_FOR_TOWN_HALL")
        self.assertEqual(res["walls_to_dump"], 0) # Zero gold wasted on walls
        self.assertIn("Farming gold to reach 500,000 Gold", res["reason"])

if __name__ == '__main__':
    unittest.main()
