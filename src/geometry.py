"""STEP loading, tessellation, orientation choice and bed placement."""
import logging
import numpy as np
import trimesh
from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE, TopAbs_REVERSED
from OCP.TopoDS import TopoDS
from OCP.BRep import BRep_Tool
from OCP.TopLoc import TopLoc_Location
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Sphere
from meshfix import fill_holes

logger = logging.getLogger(__name__)
LINEAR_DEFLECTION = 0.005
ANGULAR_DEFLECTION = 0.08
OVERHANG_LIMIT_DEG = 45.0
BED_CONTACT_TOLERANCE = 0.05


def read_step_solids(path: str) -> list:
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise RuntimeError(f"Cannot read STEP file {path}")
    reader.TransferRoots()
    shape = reader.OneShape()
    solids = []
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        solids.append(TopoDS.Solid(explorer.Current()))
        explorer.Next()
    if not solids:
        raise RuntimeError("STEP file contains no solids")
    return solids


def tessellate(solid: object) -> trimesh.Trimesh:
    BRepMesh_IncrementalMesh(solid, LINEAR_DEFLECTION, False, ANGULAR_DEFLECTION, True)
    vertices, faces, offset, failed = [], [], 0, []
    explorer = TopExp_Explorer(solid, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face(explorer.Current())
        location = TopLoc_Location()
        triangulation = BRep_Tool.Triangulation_s(face, location)
        if triangulation is None or triangulation.NbTriangles() == 0:
            failed.append(face)
        else:
            transform = location.Transformation()
            nodes = [triangulation.Node(i).Transformed(transform) for i in range(1, triangulation.NbNodes() + 1)]
            vertices.extend((p.X(), p.Y(), p.Z()) for p in nodes)
            reversed_face = face.Orientation() == TopAbs_REVERSED
            for i in range(1, triangulation.NbTriangles() + 1):
                a, b, c = triangulation.Triangle(i).Get()
                tri = (a, c, b) if reversed_face else (a, b, c)
                faces.append(tuple(offset + k - 1 for k in tri))
            offset += len(nodes)
        explorer.Next()
    mesh = trimesh.Trimesh(np.array(vertices), np.array(faces), process=True)
    mesh.merge_vertices()
    if failed:
        mesh = repair_failed_faces(mesh, failed)
    trimesh.repair.fix_normals(mesh)
    return mesh


def repair_failed_faces(mesh: trimesh.Trimesh, failed: list) -> trimesh.Trimesh:
    spheres, other = [], 0
    for face in failed:
        surface = BRepAdaptor_Surface(face)
        if surface.GetType() != GeomAbs_Sphere:
            other += 1
            continue
        sphere = surface.Sphere()
        centre = sphere.Location()
        spheres.append((np.array([centre.X(), centre.Y(), centre.Z()]), sphere.Radius()))
    repaired, filled, left = fill_holes(mesh, spheres)
    logger.info("faces not meshed by OCC: %d (non-spherical %d); hole loops filled %d, left open %d",
                len(failed), other, filled, left)
    repaired.merge_vertices()
    return repaired


def load_step(path: str) -> list[trimesh.Trimesh]:
    return [tessellate(solid) for solid in read_step_solids(path)]


def candidate_rotations(mesh: trimesh.Trimesh, count: int = 12) -> list[np.ndarray]:
    """Rotations that put one of the largest planar face clusters (and the 6 axis directions) on the bed."""
    normals = [np.array(n, dtype=float) for n in
               ((0, 0, -1), (0, 0, 1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0))]
    facets = sorted(zip(mesh.facets_area, mesh.facets_normal), key=lambda item: -item[0])[:count]
    normals.extend(np.array(normal) for _, normal in facets)
    rotations, seen = [], []
    for normal in normals:
        normal = normal / np.linalg.norm(normal)
        if any(np.dot(normal, other) > 0.999 for other in seen):
            continue
        seen.append(normal)
        rotations.append(trimesh.geometry.align_vectors(normal, [0, 0, -1]))
    return rotations


def orientation_cost(mesh: trimesh.Trimesh) -> tuple[float, float, float]:
    """Area of downward faces steeper than the overhang limit that are not on the bed, minus bed contact."""
    z_min = mesh.bounds[0][2]
    centroids_z = mesh.triangles_center[:, 2]
    down = -mesh.face_normals[:, 2]
    on_bed = (centroids_z - z_min < BED_CONTACT_TOLERANCE) & (down > 0.99)
    overhang_limit = np.cos(np.radians(OVERHANG_LIMIT_DEG))
    steep = (down > overhang_limit) & ~on_bed
    weight = (down[steep] - overhang_limit) / (1 - overhang_limit)
    overhang_area = float(np.sum(mesh.area_faces[steep] * (0.5 + weight)))
    contact = float(np.sum(mesh.area_faces[on_bed]))
    height = float(mesh.extents[2])
    return overhang_area - 0.5 * contact + 0.05 * height, overhang_area, contact


def best_orientation(mesh: trimesh.Trimesh) -> tuple[np.ndarray, tuple, list]:
    scored = []
    for rotation in candidate_rotations(mesh):
        rotated = mesh.copy()
        rotated.apply_transform(rotation)
        scored.append((orientation_cost(rotated), rotation))
    scored.sort(key=lambda item: item[0][0])
    return scored[0][1], scored[0][0], [s[0] for s in scored]


def arrange(meshes: list[trimesh.Trimesh], center: tuple, gap: float) -> list[trimesh.Trimesh]:
    """Lay oriented meshes in a row along X, centred on the given bed point."""
    widths = [m.extents[0] for m in meshes]
    total = sum(widths) + gap * (len(meshes) - 1)
    x = center[0] - total / 2
    placed = []
    for mesh, width in zip(meshes, widths):
        moved = mesh.copy()
        lo, hi = moved.bounds
        moved.apply_translation([x - lo[0], center[1] - (lo[1] + hi[1]) / 2, -lo[2]])
        placed.append(moved)
        x += width + gap
    return placed
