import unittest
from brain.strategies import get_strategy
from brain.strategies.th17_strategy import TH17Strategy
from brain.strategies.th8_strategy import TH8Strategy
from brain.strategies.th7_strategy import TH7Strategy
from brain.strategies.th5_strategy import TH5Strategy

class TestStrategies(unittest.TestCase):
    def test_th17_strategy(self):
        strat = get_strategy(17)
        self.assertIsInstance(strat, TH17Strategy)
        army = strat.get_army_composition()
        self.assertIn("Root Rider", army["trophy_war"]["troops"])
        self.assertIn("Monolith", strat.get_priority_hierarchy())

    def test_th8_strategy(self):
        strat = get_strategy(8)
        self.assertIsInstance(strat, TH8Strategy)
        self.assertIn("Barbarian King", strat.get_priority_hierarchy())

    def test_th7_strategy(self):
        strat = get_strategy(7)
        self.assertIsInstance(strat, TH7Strategy)
        self.assertIn("Hero Hall", strat.get_priority_hierarchy())

    def test_th5_strategy(self):
        strat = get_strategy(5)
        self.assertIsInstance(strat, TH5Strategy)
        self.assertEqual(strat.get_farming_session_target()["min_wall_level_target"], 5)

if __name__ == '__main__':
    unittest.main()
