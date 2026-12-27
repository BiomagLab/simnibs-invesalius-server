"""Prepare the cortical projection and isotropic tissue table for one CHARM mesh."""
import argparse
import hashlib

import numpy as np
from scipy.sparse import csr_matrix
from simnibs import read_msh
from simnibs.utils.cond_utils import standard_cond


def projection(mesh):
    # Evaluate a linear least-squares patch at each cortical vertex (SimNIBS SPR).
    elements = mesh.elm
    triangles = (elements.tag1 == 1002) & (elements.elm_type == 2)
    used = np.unique(elements.node_number_list[triangles, :3]) - 1
    if not len(used):
        raise ValueError("Missing gray matter surface (1002)")
    coords = mesh.nodes.node_coord
    tet = elements.node_number_list[elements.elm_type == 4] - 1
    index = np.full(len(coords), -1, np.int32)
    index[used] = np.arange(len(used))
    rows = index[tet]
    col, k = np.where(rows >= 0)
    row = rows[col, k]
    centers = coords[tet[col]].mean(axis=1) - coords[used[row]]
    x = np.column_stack([np.ones(len(row)), centers])
    gram = np.empty((len(used), 4, 4))
    for i in range(4):
        for j in range(4):
            gram[:, i, j] = np.bincount(row, x[:, i] * x[:, j], minlength=len(used))
    weights = np.einsum("ij,ij->i", x, np.linalg.inv(gram)[row, 0])
    matrix = csr_matrix((weights, (row, col)), shape=(len(used), len(tet)))
    np.testing.assert_allclose(matrix.sum(axis=1), 1, atol=1e-6)
    return matrix


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mesh")
    parser.add_argument("output")
    args = parser.parse_args()
    mesh = read_msh(args.mesh)
    tags = np.unique(mesh.elm.tag1[mesh.elm.elm_type == 4])
    tissue = standard_cond()
    values = []
    for tag in tags:
        if not 1 <= tag <= len(tissue) or tissue[tag - 1].value is None:
            parser.error(f"No default SimNIBS conductivity for tissue {tag}")
        values.append(tissue[tag - 1].value)
    scalp = (mesh.elm.elm_type == 2) & (mesh.elm.tag1 == 1005)
    vertices = np.unique(mesh.elm.node_number_list[scalp, :3]) - 1
    if not len(vertices):
        parser.error("Missing scalp surface (1005)")
    matrix = projection(mesh)
    with open(args.mesh, "rb") as source:
        mesh_id = hashlib.file_digest(source, "sha256").hexdigest()
    with open(args.output, "xb") as f:
        np.savez(f, weights=matrix.data, indices=matrix.indices, ptr=matrix.indptr,
                 count=matrix.shape[1], mesh_id=mesh_id, tags=tags, conductivity=values,
                 scalp=mesh.nodes.node_coord[vertices])
    print(f"{matrix.shape[0]} cortical vertices, {len(tags)} tissues, mesh {mesh_id}")


if __name__ == "__main__":
    main()
