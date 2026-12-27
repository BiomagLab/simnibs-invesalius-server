import unittest

import numpy as np

from src.simnibs_server.core.motion import Motion


def frame(x=0, angle=0):
    m = np.eye(4)
    m[0, 3] = x
    c, s = np.cos(np.deg2rad(angle)), np.sin(np.deg2rad(angle))
    m[:2, :2] = [[c, -s], [s, c]]
    return m


class MotionTest(unittest.TestCase):
    def setUp(self):
        self.motion = Motion(np.zeros((1, 3)))

    def test_motion_and_late_fields(self):
        update = self.motion.update
        first = update(frame(), 0, 0)
        self.assertEqual(update(frame(0.5), 0.1, 0.1).mode, "slow")
        self.assertTrue(self.motion.latest.accepts(first, 0.11))
        moderate = update(frame(2), 0.2, 0.2)
        self.assertEqual(moderate.mode, "moderate")
        self.assertFalse(moderate.accepts(first, 0.2))
        self.assertEqual(update(frame(2, 8), 0.3, 0.3).mode, "fast")
        self.assertFalse(update(frame(2), 0.5, 0.5).accepts(moderate, 0.5))
        self.assertEqual(update(frame(31), 1, 1).mode, "far")

    def test_order_stability_and_timeout(self):
        for i in range(5):
            pose = self.motion.update(frame(), i / 10, i / 10)
        self.assertEqual(pose.mode, "stable")
        self.assertIsNone(self.motion.update(frame(40), 0.3, 0.5))
        self.assertIs(self.motion.latest, pose)
        self.assertFalse(pose.accepts(pose, 0.8))
        self.assertEqual(self.motion.update(frame(), 1, 1).mode, "slow")
        with self.assertRaises(ValueError):
            self.motion.update(frame(), float("nan"), 1)
