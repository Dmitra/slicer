"""Fill tessellation holes left by B-rep faces that OpenCascade could not mesh (spherical rib nodes).

The hole boundary is projected stereographically from the point of the sphere opposite the hole,
triangulated in that plane together with interior sample points, and lifted back onto the exact sphere.
"""
from __future__ import annotations

import numpy as np
import shapely
from scipy.spatial import Delaunay
from trimesh.grouping import group_rows
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import trimesh

FIT_TOLERANCE = 0.01
SAMPLE_STEP = 0.04         # in stereographic (unit sphere) coordinates
BOUNDARY_CLEARANCE = 0.03


def boundary_loops(mesh: trimesh.Trimesh) -> list[np.ndarray]:
    """Ordered vertex cycles of the open boundary, following the faces' edge direction."""
    boundary = mesh.edges[group_rows(mesh.edges_sorted, require_count=1)]
    following = {int(a): int(b) for a, b in boundary}
    loops, seen = [], set()
    for start in following:
        if start in seen:
            continue
        loop, vertex = [], start
        while vertex not in seen and vertex in following:
            seen.add(vertex)
            loop.append(vertex)
            vertex = following[vertex]
        if vertex == start and len(loop) >= 3:
            loops.append(np.array(loop))
    return loops


def plane_basis(normal: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    helper = np.array([1.0, 0, 0]) if abs(normal[0]) < 0.9 else np.array([0, 1.0, 0])
    e1 = np.cross(normal, helper)
    e1 /= np.linalg.norm(e1)
    return e1, np.cross(normal, e1)


def project(points: np.ndarray, centre: np.ndarray, radius: float, pole: np.ndarray, basis: tuple) -> np.ndarray:
    unit = (points - centre) / radius
    along = unit @ pole
    flat = unit - along[:, None] * pole
    scale = 1.0 / (1.0 - along)
    return np.stack([flat @ basis[0], flat @ basis[1]], axis=1) * scale[:, None]


def lift(plane_points: np.ndarray, centre: np.ndarray, radius: float, pole: np.ndarray, basis: tuple) -> np.ndarray:
    q = np.sum(plane_points ** 2, axis=1)
    vector = plane_points[:, :1] * basis[0] + plane_points[:, 1:] * basis[1]
    unit = (2 * vector + (q - 1)[:, None] * pole) / (q + 1)[:, None]
    return centre + radius * unit


def interior_samples(region: shapely.Geometry) -> np.ndarray:
    inner = region.buffer(-BOUNDARY_CLEARANCE)
    if inner.is_empty:
        return np.empty((0, 2))
    minx, miny, maxx, maxy = inner.bounds
    xs, ys = np.meshgrid(np.arange(minx, maxx, SAMPLE_STEP), np.arange(miny, maxy, SAMPLE_STEP))
    grid = np.stack([xs.ravel(), ys.ravel()], axis=1)
    return grid[shapely.contains_xy(inner, grid[:, 0], grid[:, 1])]


def fill_sphere(mesh: trimesh.Trimesh, loops: list[np.ndarray], centre: np.ndarray,
                radius: float) -> tuple[np.ndarray, np.ndarray]:
    """Return (new_vertices, new_faces) closing the given loops on one sphere."""
    loop_points = [mesh.vertices[loop] for loop in loops]
    normal = np.concatenate(loop_points).mean(axis=0) - centre
    normal /= np.linalg.norm(normal)
    pole, basis = -normal, plane_basis(-normal)
    flat_loops = [project(p, centre, radius, pole, basis) for p in loop_points]
    region = shapely.Polygon(flat_loops[0])
    for flat in flat_loops[1:]:
        region = region.symmetric_difference(shapely.Polygon(flat))
    samples = interior_samples(region)
    flat_all = np.vstack(flat_loops + [samples])
    triangles = Delaunay(flat_all).simplices
    centroids = flat_all[triangles].mean(axis=1)
    triangles = triangles[shapely.contains_xy(region, centroids[:, 0], centroids[:, 1])]
    loop_indices = np.concatenate(loops)
    base = len(mesh.vertices)
    index_map = np.concatenate([loop_indices, base + np.arange(len(samples))])
    faces = index_map[triangles]
    return lift(samples, centre, radius, pole, basis), orient_like_neighbours(mesh, faces, loops[0])


def orient_like_neighbours(mesh: trimesh.Trimesh, faces: np.ndarray, loop: np.ndarray) -> np.ndarray:
    """A boundary edge a->b of the mesh must appear as b->a in the patch."""
    a, b = loop[0], loop[1]
    for face in faces:
        for k in range(3):
            if face[k] == a and face[(k + 1) % 3] == b:
                return faces[:, ::-1]
            if face[k] == b and face[(k + 1) % 3] == a:
                return faces
    return faces


def fill_holes(mesh: trimesh.Trimesh, spheres: list[tuple[np.ndarray, float]]) -> tuple[trimesh.Trimesh, int, int]:
    """spheres: list of (centre, radius) of faces that failed to mesh. Returns (mesh, filled, unfilled)."""
    import trimesh
    loops = boundary_loops(mesh)
    vertices, faces, used = [mesh.vertices], [mesh.faces], set()
    offset = len(mesh.vertices)
    for centre, radius in spheres:
        on_sphere = [i for i, loop in enumerate(loops) if i not in used and np.max(
            np.abs(np.linalg.norm(mesh.vertices[loop] - centre, axis=1) - radius)) < FIT_TOLERANCE]
        if not on_sphere:
            continue
        used.update(on_sphere)
        new_vertices, new_faces = fill_sphere(mesh, [loops[i] for i in on_sphere], centre, radius)
        new_faces = np.where(new_faces >= len(mesh.vertices), new_faces - len(mesh.vertices) + offset, new_faces)
        vertices.append(new_vertices)
        faces.append(new_faces)
        offset += len(new_vertices)
    repaired = trimesh.Trimesh(np.vstack(vertices), np.vstack(faces), process=False)
    return repaired, len(used), len(loops) - len(used)
