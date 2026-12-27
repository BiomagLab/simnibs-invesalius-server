import unittest
from unittest.mock import Mock

import numpy as np

from src.simnibs_server.core.motion import Motion
from src.simnibs_server.core.live_fields import LiveFields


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

    def test_jitter_does_not_hide_cumulative_motion(self):
        first = self.motion.update(frame(), 0, 0)
        jitter = self.motion.update(frame(0.06, 0.05), 0.001, 0.001)
        self.assertTrue(jitter.unchanged(first))
        self.assertEqual(jitter.mode, "slow")
        moving = self.motion.update(frame(0.12), 0.01, 0.01)
        self.assertFalse(moving.unchanged(first))
        self.assertEqual(moving.mode, "moderate")
        rotated = self.motion.update(frame(0, 0.15), 0.1, 0.1)
        self.assertFalse(rotated.unchanged(first))

    def test_still_pose_reuses_field_and_movement_cancels_preparation(self):
        solve, factory = Mock(), Mock()
        fields = LiveFields(solve, factory)
        first = self.motion.update(frame(), 0, 0)
        fields.displayed(first, *fields.compute(first))
        building = factory.return_value
        building.frame = first.matrix
        building.slopes = None
        building.estimate.return_value = None
        for i in range(1, 5):
            pose = self.motion.update(frame(0.04), i / 10, i / 10)
            self.assertIsNone(fields.compute(pose))
            fields.prepare(pose)
        solve.assert_called_once()
        factory.assert_called_once()
        self.assertEqual(building.advance.call_count, 2)

        # A complete trip away and back can occur during one GPU operation.
        self.motion.update(frame(2), 0.5, 0.5)
        for i in range(6, 11):
            pose = self.motion.update(frame(), i / 10, i / 10)
        self.assertIsNone(fields.compute(pose))
        self.assertIsNone(fields.model)
        fields.clear()
        self.assertEqual(fields.compute(pose)[0], "fem")
