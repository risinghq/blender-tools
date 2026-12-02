"""Voronoi fracture of a closed mesh into convex-cut shards, and the area
each pair of shards shares."""

from dataclasses import dataclass

import bmesh
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

# A cut face lies on its bisector within this many body sizes.
ON_PLANE = 1e-5
SEED_TRIES = 1000


@dataclass
class Shard:
    """One cell of the fracture: its mesh data centred on its vertices'
    mean, that centre in the source's space, and its volume."""

    bm: object
    centre: np.ndarray
    volume: float


def closed(bm):
    """Whether every edge of bm joins exactly two faces, so it has an
    inside to fill with seeds."""
    return bool(bm.faces) and all(len(e.link_faces) == 2 for e in bm.edges)


def seeds(bm, count, rng):
    """count random points inside bm, a closed mesh."""
    tree = BVHTree.FromBMesh(bm)
    co = np.array([v.co for v in bm.verts])
    low, high = co.min(axis=0), co.max(axis=0)
    found = []
    for _ in range(count * SEED_TRIES):
        p = Vector(rng.uniform(low, high))
        hit, normal, _, _ = tree.find_nearest(p)
        if hit is not None and (p - hit).dot(normal) < 0:
            found.append(np.array(p))
            if len(found) == count:
                return np.array(found)
    raise ValueError("the mesh has too little inside to place the pieces")


def _cell(source, points, i, inside):
    """Cut source down to the points nearer points[i] than any other seed,
    closing each cut with faces of material inside."""
    bm = source.copy()
    p = points[i]
    for j in np.argsort(np.linalg.norm(points - p, axis=1))[1:]:
        q = points[j]
        co = np.array([v.co for v in bm.verts])
        # A bisector past the cell's farthest vertex cuts nothing, nor does
        # any farther one.
        if np.linalg.norm(q - p) / 2 > np.linalg.norm(co - p, axis=1).max():
            break
        normal = (q - p) / np.linalg.norm(q - p)
        bmesh.ops.bisect_plane(
            bm,
            geom=bm.verts[:] + bm.edges[:] + bm.faces[:],
            dist=1e-6,
            plane_co=(p + q) / 2,
            plane_no=normal,
            clear_outer=True,
        )
        rim = [e for e in bm.edges if e.is_boundary]
        if rim:
            for face in bmesh.ops.holes_fill(bm, edges=rim, sides=0)["faces"]:
                face.material_index = inside
        if not bm.verts:
            break
    return bm


def _contacts(cells, points, size):
    """Area each pair of cells (i, j), i < j, shares: the faces of cell i
    on the bisector of i and j, facing j. Each side counts half."""
    shared = {}
    for i, bm in enumerate(cells):
        away = points - points[i]
        dist = np.linalg.norm(away, axis=1)
        dist[i] = np.inf
        normals = away / dist[:, None]
        mids = (points + points[i]) / 2
        for face in bm.faces:
            centre = np.array(face.calc_center_median())
            on = np.abs(np.einsum("ij,ij->i", centre - mids, normals))
            on[i] = np.inf
            j = int(np.argmin(on))
            if on[j] < ON_PLANE * size and np.array(face.normal) @ normals[j] > 0.999:
                key = (min(i, j), max(i, j))
                shared[key] = shared.get(key, 0.0) + face.calc_area() / 2
    return shared


def fracture(mesh, scale, pieces, rng, inside):
    """Split mesh, scaled by scale, into pieces shards. Returns the shards
    and the area each pair (i, j) shares. Cut faces take material index
    inside. Refuses a mesh that is not closed."""
    source = bmesh.new()
    source.from_mesh(mesh)
    try:
        if not closed(source):
            raise ValueError(f"{mesh.name} is not a closed mesh, so it cannot break into pieces")
        bmesh.ops.scale(source, vec=(scale, scale, scale), verts=source.verts)
        points = seeds(source, pieces, rng)
        cells = [_cell(source, points, i, inside) for i in range(pieces)]
    finally:
        source.free()
    co = np.array([v.co for c in cells for v in c.verts])
    shared = _contacts(cells, points, float(np.ptp(co, axis=0).max()))
    shards = []
    for bm in cells:
        centre = np.array([v.co for v in bm.verts]).mean(axis=0)
        bmesh.ops.translate(bm, vec=Vector(-centre), verts=bm.verts)
        shards.append(Shard(bm, centre, abs(bm.calc_volume())))
    return shards, shared
