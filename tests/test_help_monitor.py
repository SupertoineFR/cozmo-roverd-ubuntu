import unittest
from cozmo_roverd.help_monitor import HelpMonitor
from cozmo_roverd.protocol import state


class HelpTests(unittest.TestCase):
    def setUp(self):
        self.monitor = HelpMonitor()
        self.now = 0

    def feed(self, seconds, accel=(0, 0, 1), cliff=False, wheels=(0, 0),
             measured=(0, 0), docked=False, **extra):
        for _ in range(int(seconds * 4) + 1):
            result = self.monitor.observe({
                "accelerometer": dict(zip("xyz", accel)),
                "cliff_detected": cliff,
                "wheel_speeds_mmps": dict(zip(("left", "right"), measured)),
                **extra,
            }, wheels, self.now, docked=docked)
            self.now += .25
        return result

    def test_either_side_and_recovery(self):
        for side in (-1, 1):
            self.assertFalse(self.feed(3, (0, side, 0))["needed"])
            self.assertIn("side", self.feed(3, (0, side, 0))["reason"])
            self.assertFalse(self.feed(4)["needed"])

    def test_inverted_and_pitch(self):
        self.assertIn("upside down", self.feed(6, (0, 0, -1))["reason"])
        self.assertFalse(self.feed(4)["needed"])
        self.assertIn("abnormal", self.feed(32, (1, 0, 0))["reason"])

    def test_gap_does_not_count(self):
        self.feed(2, (0, 1, 0))
        self.now += 100
        self.assertFalse(self.feed(1, (0, 1, 0))["needed"])
        self.assertTrue(self.feed(4, (0, 1, 0))["needed"])
        self.monitor.pause()
        self.assertTrue(self.monitor.state["needed"])
        self.assertFalse(self.feed(0, docked=True)["needed"])

    def test_cliff_and_stall(self):
        self.assertFalse(self.feed(599, cliff=True)["needed"])
        self.assertTrue(self.feed(2, cliff=True)["needed"])
        self.assertFalse(self.feed(3)["needed"])
        self.assertIn("obstructed", self.feed(31, wheels=(50, 50), measured=(0, 50))["reason"])
        self.assertFalse(self.feed(3, wheels=(50, 50), measured=(50, 50))["needed"])

    def test_pickup_and_protocol(self):
        self.assertFalse(self.feed(35, picked_up=True)["needed"])
        self.assertEqual(state()["state"]["help"], {"needed": False, "reason": ""})
        self.assertEqual(state(help_state=self.feed(6, (0, 1, 0)))["state"]["help"],
                         self.monitor.state)
