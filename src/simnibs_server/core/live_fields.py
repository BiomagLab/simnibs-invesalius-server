"""Keep a single displayed field and prepare local estimates during stable tracking."""
from .motion import STABLE_RADIUS, difference


class LiveFields:
    def __init__(self, solve, model_type):
        self.solve = solve
        self.model_type = model_type
        self.clear()

    def clear(self):
        self.shown = None
        self.reference = None
        self.model = None
        self.build_started = None

    def compute(self, pose):
        if self.model is not None:
            shifted = max(difference(self.model.frame, pose.matrix)) > STABLE_RADIUS
            interrupted = self.model.slopes is None and self.build_started != pose.stable_since
            if interrupted or (pose.mode == "stable" and shifted):
                self.model = None
        needs_center = pose.mode == "stable" and self.model is None and self.reference is None
        if pose.unchanged(self.shown) and not needs_center:
            return None
        if self.model is not None and pose.mode in ("slow", "stable"):
            field = self.model.estimate(pose.matrix)
            if field is not None:
                return "local6d", field
        return "fem", self.solve(pose.matrix[None])

    def displayed(self, pose, method, field):
        self.shown = pose
        self.reference = field if method == "fem" else None

    def prepare(self, latest):
        if (latest is None or latest.mode != "stable" or self.reference is None
                or not latest.unchanged(self.shown)):
            return
        if self.model is None:
            self.model = self.model_type(self.shown.matrix, self.reference)
            self.build_started = latest.stable_since
        if self.model.slopes is None and self.build_started == latest.stable_since:
            self.model.advance(self.solve)
