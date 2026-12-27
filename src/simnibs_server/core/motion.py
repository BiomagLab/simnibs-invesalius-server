"""Motion gates for an experimental live stream. Times in seconds, distances in mm."""
from dataclasses import dataclass

import numpy as np


MAX_GAP = 0.3
MAX_SCALP_DISTANCE = 30.0
NOISE = 0.1
STABLE_RADIUS = 0.3


def difference(a, b):
    distance = np.linalg.norm(a[:3, 3] - b[:3, 3])
    cosine = (np.trace(a[:3, :3].T @ b[:3, :3]) - 1) / 2
    return distance, np.rad2deg(np.arccos(np.clip(cosine, -1, 1)))


@dataclass(frozen=True)
class Pose:
    matrix: np.ndarray
    timestamp: float
    received: float
    mode: str
    generation: int
    stable_since: float | None

    def unchanged(self, shown):
        return (shown is not None and self.generation == shown.generation
                and max(difference(self.matrix, shown.matrix)) <= NOISE)

    def accepts(self, source, now):
        if (self.generation != source.generation or self.mode in ("far", "fast")
                or now - self.received > MAX_GAP or now - source.received > MAX_GAP):
            return False
        distance, angle = difference(self.matrix, source.matrix)
        return distance <= 1 and angle <= 1


class Motion:
    def __init__(self, scalp):
        self.scalp = scalp
        self.latest = None
        self.anchor = None
        self.speed_origin = None
        self.generation = 0

    def update(self, matrix, timestamp, now):
        if type(timestamp) not in (int, float) or not np.isfinite(timestamp):
            raise ValueError("Expected finite tracking time in seconds")
        previous = self.latest
        if previous is not None and timestamp <= previous.timestamp:
            return None
        origin = self.speed_origin or previous
        self.speed_origin = None
        mode = "slow"
        if np.min(np.linalg.norm(self.scalp - matrix[:3, 3], axis=1)) > MAX_SCALP_DISTANCE:
            mode = "far"
        elif (previous is None or timestamp - previous.timestamp > MAX_GAP
              or now - previous.received > MAX_GAP):
            self.anchor = None
            self.generation += 1
        else:
            dt = timestamp - origin.timestamp
            distance, angle = difference(matrix, origin.matrix)
            if max(distance, angle) > NOISE:
                if distance > 50 * dt or angle > 60 * dt:
                    mode = "fast"
                elif distance > 10 * dt or angle > 10 * dt:
                    mode = "moderate"
            elif dt < 0.02:
                self.speed_origin = origin
                mode = previous.mode if previous.mode in ("fast", "moderate") else "slow"

        if mode in ("far", "fast"):
            self.generation += 1
        if mode != "slow":
            self.anchor = None
        elif self.anchor is None or max(difference(matrix, self.anchor[0])) > STABLE_RADIUS:
            self.anchor = matrix, timestamp
        elif timestamp - self.anchor[1] >= 0.3:
            mode = "stable"
        stable_since = self.anchor[1] if mode == "stable" else None
        self.latest = Pose(matrix, timestamp, now, mode, self.generation, stable_since)
        return self.latest
