"""GPU surface solver for a single CHARM mesh per worker process."""
import hashlib

import cupy as cp
import numpy as np
from cunibs.fem.solve import solve_placements_block
from cupyx.scipy.sparse import csr_matrix


def load_projection(path, mesh_path):
    from cunibs import mesh
    from cunibs.fem import TISSUE_CONDUCTIVITY

    with np.load(path, allow_pickle=False) as archive, open(mesh_path, "rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != archive["mesh_id"]:
            raise ValueError("Mesh differs from the projection input")
        data = dict(archive)

    # cuNIBS 0.6.1 caches the accepted volume tags at import time.
    for tag, value in zip(data["tags"], data["conductivity"], strict=True):
        if not 1 <= tag <= 999 or not np.isfinite(value) or value <= 0:
            raise ValueError(f"Invalid conductivity for tissue {tag}")
        mesh.VOLUME_KEY_TO_LABEL.setdefault(int(tag), f"simnibs_{tag}")
        TISSUE_CONDUCTIVITY[int(tag)] = float(value)
    mesh._VOLUME_KEYS = np.array(list(mesh.VOLUME_KEY_TO_LABEL), dtype=np.int32)
    return data


class CorticalSolver:
    def __init__(self, subject, coil, data, didt):
        self.ctx = subject.context
        self.positions = cp.asarray(coil.positions_m)
        self.moments = cp.asarray(coil.moments)
        self.didt = float(didt)
        if not np.isfinite(self.didt):
            raise ValueError("Expected finite didt")
        count = len(subject.element_order)
        if data["count"] != count:
            raise ValueError("Projection and head mesh have different tetrahedron counts")
        ptr = data["ptr"]
        weights = data["weights"].astype(np.float32)
        indices = data["indices"]
        if (ptr.dtype != np.int32 or indices.dtype != np.int32
                or ptr.ndim != 1 or len(ptr) < 2 or ptr[0] != 0
                or ptr[-1] != len(indices) or np.any(np.diff(ptr) <= 0)
                or indices.shape != weights.shape or indices.ndim != 1
                or np.any(indices < 0) or np.any(indices >= count)
                or not np.isfinite(weights).all()):
            raise ValueError("Invalid cortical projection")
        cols = np.argsort(subject.element_order).astype(np.int32)[indices]
        self.surface = csr_matrix(
            tuple(map(cp.asarray, (weights, cols, ptr))),
            shape=(len(ptr) - 1, count),
        )

    def solve(self, transform):
        result, = solve_placements_block(
            self.ctx, self.positions, self.moments, transform, self.didt,
            vectors=False, potential=False,
        )
        return (self.surface @ result["magnE"]).get()
