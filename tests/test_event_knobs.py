import unittest
import os
import time
from brain.event_knobs import EventKnobs

class TestEventKnobs(unittest.TestCase):
    def setUp(self):
        self.test_cfg = os.path.join("scratch", "test_events.json")
        if os.path.exists(self.test_cfg):
            os.remove(self.test_cfg)
        self.knobs = EventKnobs(config_path=self.test_cfg)

    def tearDown(self):
        if os.path.exists(self.test_cfg):
            os.remove(self.test_cfg)

    def test_default_state(self):
        self.assertFalse(self.knobs.is_active())
        self.assertEqual(self.knobs.scale_building_cost(10000000), 10000000)
        self.assertEqual(self.knobs.scale_building_time(86400), 86400)
        self.assertEqual(self.knobs.scale_wall_cost(3000000), 3000000)

    def test_hammer_jam_preset(self):
        self.knobs.set_hammer_jam(duration_days=14)
        self.assertTrue(self.knobs.is_active())
        self.assertEqual(self.knobs.scale_building_cost(10000000), 5000000)
        self.assertEqual(self.knobs.scale_building_time(86400), 43200)
        self.assertEqual(self.knobs.scale_wall_cost(4000000), 2000000)

    def test_potion_acceleration_with_event(self):
        self.knobs.set_hammer_jam()
        # 86400s (1d) * 0.50 (Hammer Jam) / 10.0 (Builder Potion 10x) = 4320s (1.2 hours)
        scaled_time = self.knobs.scale_building_time(86400, potion_speed=10.0)
        self.assertEqual(scaled_time, 4320.0)

    def test_gold_pass_preset_keeps_walls_full_price(self):
        self.knobs.set_gold_pass(discount_pct=20)
        self.assertEqual(self.knobs.scale_building_cost(10000000), 8000000)
        self.assertEqual(self.knobs.scale_building_time(100000), 80000)
        self.assertEqual(self.knobs.scale_wall_cost(5000000), 5000000)  # Unaffected!

    def test_auto_expiry(self):
        # Set event with 0.1 second duration
        self.knobs.set_custom_knob("building_cost", 0.5, duration_hours=0.00001)
        time.sleep(0.05)
        # Force expiry
        self.knobs.expiry_timestamp = time.time() - 1
        self.assertFalse(self.knobs.is_active())
        self.assertEqual(self.knobs.scale_building_cost(10000000), 10000000)

if __name__ == '__main__':
    unittest.main()
