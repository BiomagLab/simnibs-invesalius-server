"""Local six-axis approximation around a fixed SimNIBS frame."""

import cupy as cp
import numpy as np
from cunibs import CoilPose


def displaced(frame, delta):
    """Apply a translation (mm) and rotation vector (degrees) in coil coordinates."""
    x, y, z = np.deg2rad(delta[3:])
    skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    angle = np.linalg.norm([x, y, z])
    rotation = (np.eye(3) + np.sinc(angle / np.pi) * skew
                + 0.5 * np.sinc(angle / (2 * np.pi)) ** 2 * (skew @ skew))
    pose = frame.copy()
    pose[:3, :3] = frame[:3, :3] @ rotation
    pose[:3, 3] += frame[:3, :3] @ delta[:3]
    return CoilPose(pose).matrix


class LocalField:
    def __init__(self, frame, field):
        self.frame = frame
        self.center = cp.asarray(field)
        self.slopes = None
        self.samples = []

    def advance(self, solve):
        """Interleave the twelve finite differences with incoming live frames."""
        index = len(self.samples)
        step = np.eye(6)[index // 2] * (1 if index % 2 == 0 else -1)
        self.samples.append(solve(displaced(self.frame, step)[None]))
        if len(self.samples) == 12:
            values = np.stack(self.samples)
            if not np.isfinite(values).all():
                raise ValueError("Nonfinite local field samples")
            self.slopes = cp.asarray((values[::2] - values[1::2]) / 2)
            self.samples.clear()

    def estimate(self, pose):
        if self.slopes is None:
            return None
        axes = self.frame[:3, :3].T
        translation = axes @ (pose[:3, 3] - self.frame[:3, 3])
        rotation = axes @ pose[:3, :3]
        angle = np.arccos(np.clip((rotation.trace() - 1) / 2, -1, 1))
        # The skew part alone vanishes near 180 degrees.
        if angle <= np.deg2rad(2):
            skew = rotation - rotation.T
            vector = skew[[2, 0, 1], [1, 2, 0]] / (2 * np.sinc(angle / np.pi))
            delta = np.concatenate((translation, np.rad2deg(vector)))
            if np.max(np.abs(delta)) <= 1:
                result = self.center + cp.asarray(delta, dtype=self.slopes.dtype) @ self.slopes
                return result.get()
        return None
