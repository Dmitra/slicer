"""Mesh -> per-layer planar regions (shapely MultiPolygons)."""
from __future__ import annotations

import logging
from dataclasses import dataclass
import numpy as np
import shapely
from shapely.geometry import Polygon, MultiPolygon, LineString
from trimesh.intersections import mesh_multiplane
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import trimesh
    from shapely.geometry.base import BaseGeometry

logger = logging.getLogger(__name__)
CLOSE_GAP_TOLERANCE = 0.05
MIN_LOOP_AREA = 0.01
SIMPLIFY_TOLERANCE = 0.005
SNAP_DECIMALS = 5


@dataclass(frozen=True)
class Layer:
    index: int
    z: float           # top of the layer (nozzle height)
    height: float
    region: MultiPolygon


def layer_heights(max_z: float, first: float, regular: float) -> list[float]:
    tops = [first]
    while tops[-1] + regular / 2 < max_z:
        tops.append(round(tops[-1] + regular, 4))
    return tops


def as_multipolygon(geometry: BaseGeometry) -> MultiPolygon:
    if geometry.is_empty:
        return MultiPolygon()
    if isinstance(geometry, Polygon):
        return MultiPolygon([geometry])
    if isinstance(geometry, MultiPolygon):
        return geometry
    parts = [g for g in getattr(geometry, "geoms", []) if isinstance(g, (Polygon, MultiPolygon))]
    return as_multipolygon(shapely.union_all(parts)) if parts else MultiPolygon()


def rings_from_segments(segments: np.ndarray) -> list[Polygon]:
    snapped = np.round(np.asarray(segments, dtype=float), SNAP_DECIMALS)
    lines = [LineString(seg) for seg in snapped if np.any(seg[0] != seg[1])]
    if not lines:
        return []
    merged = shapely.line_merge(shapely.MultiLineString(lines))
    pieces = list(getattr(merged, "geoms", [merged]))
    rings, open_chains = [], []
    for piece in pieces:
        coords = np.asarray(piece.coords)
        if len(coords) < 3:
            continue
        if np.linalg.norm(coords[0] - coords[-1]) > CLOSE_GAP_TOLERANCE:
            open_chains.append(piece.length)
            continue
        polygon = Polygon(coords)
        if not polygon.is_valid:
            polygon = shapely.make_valid(polygon)
        if polygon.area > MIN_LOOP_AREA:
            rings.append(polygon)
    if open_chains:
        logger.warning("dropped %d open outline chain(s), longest %.2f mm", len(open_chains), max(open_chains))
    return rings


def even_odd(rings: list[Polygon]) -> MultiPolygon:
    if not rings:
        return MultiPolygon()
    region = rings[0]
    for ring in rings[1:]:
        region = region.symmetric_difference(ring)
    return as_multipolygon(region.buffer(0).simplify(SIMPLIFY_TOLERANCE))


def slice_mesh(mesh: trimesh.Trimesh, first_height: float, layer_height: float) -> list[Layer]:
    tops = layer_heights(mesh.bounds[1][2], first_height, layer_height)
    heights = [first_height] + [layer_height] * (len(tops) - 1)
    planes = np.array([top - h / 2 for top, h in zip(tops, heights)])
    sections, _, _ = mesh_multiplane(mesh, plane_origin=[0, 0, 0], plane_normal=[0, 0, 1], heights=planes)
    layers = []
    for index, (segments, top, height) in enumerate(zip(sections, tops, heights)):
        region = even_odd(rings_from_segments(np.asarray(segments)[:, :, :2] if len(segments) else []))
        layers.append(Layer(index, top, height, region))
    return layers
