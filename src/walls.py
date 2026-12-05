"""Perimeter loops with per-segment overhang (unsupported fraction) annotation."""
from __future__ import annotations

import numpy as np
import shapely
from scipy.spatial import cKDTree
from shapely.geometry import Polygon, MultiPolygon
from config import line_spacing
from paths import Path, OUTER_WALL, INNER_WALL
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from shapely.geometry.base import BaseGeometry
    from config import Settings

LOOP_SIMPLIFY = 0.01
MAX_SEGMENT = 1.0
MIN_LOOP_LENGTH = 1.0
COVER_EPSILON = 0.01
ACROSS_ARC_FACTOR = 2.0
JOIN = dict(join_style="round", quad_segs=6)


def polygons_of(geometry: BaseGeometry) -> list[Polygon]:
    if geometry.is_empty:
        return []
    if isinstance(geometry, Polygon):
        return [geometry]
    if isinstance(geometry, MultiPolygon):
        return list(geometry.geoms)
    return [g for g in getattr(geometry, "geoms", []) if isinstance(g, Polygon) and not g.is_empty]


def densify(points: np.ndarray) -> np.ndarray:
    out = [points[0]]
    closed = np.vstack([points, points[:1]])
    for a, b in zip(closed[:-1], closed[1:]):
        pieces = int(np.ceil(np.linalg.norm(b - a) / MAX_SEGMENT))
        for k in range(1, pieces):
            out.append(a + (b - a) * k / pieces)
        out.append(b)
    return np.array(out[:-1])


def rings(geometry: BaseGeometry) -> list[np.ndarray]:
    loops = []
    for polygon in polygons_of(geometry.simplify(LOOP_SIMPLIFY)):
        for ring in [polygon.exterior, *polygon.interiors]:
            if ring.length < MIN_LOOP_LENGTH:
                continue
            loops.append(densify(np.asarray(ring.coords)[:-1, :2]))
    return loops


def unsupported_fraction(points: np.ndarray, width: float, support: BaseGeometry | None) -> np.ndarray:
    """Fraction of the line width hanging outside the layer below, at each segment midpoint."""
    if support is None:
        return np.zeros(len(points))
    mids = (points + np.roll(points, -1, axis=0)) / 2
    distance = shapely.distance(support.boundary, shapely.points(mids))
    inside = shapely.contains_xy(support, mids[:, 0], mids[:, 1])
    signed = np.where(inside, -distance, distance)
    return np.clip((signed + width / 2) / width, 0.0, 1.0)


def wall_offsets(loops: int, outer_width: float, inner_width: float, height: float) -> tuple[list[float], float]:
    outer_spacing = line_spacing(outer_width, height)
    inner_spacing = line_spacing(inner_width, height)
    offsets = [outer_width / 2]
    for k in range(loops - 1):
        offsets.append(outer_width / 2 + (outer_spacing + inner_spacing) / 2 + k * inner_spacing)
    return offsets, inner_spacing


def across_distance(loops: list[np.ndarray], spacing: float) -> list[np.ndarray]:
    """Per-segment distance to the nearest line of the same depth across the rib (other loop or far
    part of the same loop). Returns a list of arrays aligned with each loop's segments."""
    mids, owner, arc, lengths = [], [], [], []
    for k, points in enumerate(loops):
        nxt = np.roll(points, -1, axis=0)
        seg = np.linalg.norm(nxt - points, axis=1)
        mids.append((points + nxt) / 2)
        owner.append(np.full(len(points), k))
        arc.append(np.cumsum(seg) - seg / 2)
        lengths.append(seg.sum())
    mids, owner, arc = np.vstack(mids), np.concatenate(owner), np.concatenate(arc)
    total = np.array(lengths)[owner]
    tree = cKDTree(mids)
    result = np.full(len(mids), np.inf)
    for i, neighbours in enumerate(tree.query_ball_point(mids, spacing)):
        if len(neighbours) <= 1:
            continue
        neighbours = np.asarray(neighbours)
        gap = np.abs(arc[neighbours] - arc[i])
        along = np.minimum(gap, total[i] - gap)
        far = (owner[neighbours] != owner[i]) | (along > ACROSS_ARC_FACTOR * spacing)
        if np.any(far):
            result[i] = np.min(np.linalg.norm(mids[neighbours[far]] - mids[i], axis=1))
    splits = np.cumsum([len(p) for p in loops])[:-1]
    return np.split(result, splits)


def depth_paths(loops: list[np.ndarray], role: str, width: float, height: float,
                support: BaseGeometry | None) -> list[Path]:
    """Closed paths for one wall depth, narrowed where opposite sides of a thin rib come closer than a line."""
    if not loops:
        return []
    spacing = line_spacing(width, height)
    squash = width - spacing
    paths = []
    for points, across in zip(loops, across_distance(loops, spacing)):
        widths = np.minimum(width, (np.minimum(across, spacing) + spacing) / 2 + squash)
        narrowed = widths if np.any(widths < width - 1e-6) else None
        paths.append(Path(points, role, width, True, unsupported_fraction(points, width, support), narrowed))
    return paths


def make_walls(island: Polygon, settings: Settings, height: float, first_layer: bool,
               support: BaseGeometry | None) -> tuple[tuple, tuple, BaseGeometry, BaseGeometry]:
    widths = settings.widths
    outer_w = widths.first_layer if first_layer else widths.outer_wall
    inner_w = widths.first_layer if first_layer else widths.inner_wall
    offsets, inner_spacing = wall_offsets(settings.wall_loops, outer_w, inner_w, height)
    outer = depth_paths(rings(island.buffer(-offsets[0], **JOIN)), OUTER_WALL, outer_w, height, support)
    inner = []
    for offset in offsets[1:]:
        inner.extend(depth_paths(rings(island.buffer(-offset, **JOIN)), INNER_WALL, inner_w, height, support))
    infill_offset = offsets[-1] + inner_spacing / 2 - settings.infill_wall_overlap * inner_spacing
    infill_area = island.buffer(-infill_offset, **JOIN)
    spacing_of = {OUTER_WALL: line_spacing(outer_w, height), INNER_WALL: inner_spacing}
    covered = shapely.union_all([shapely.LinearRing(w.points).buffer(spacing_of[w.role] / 2 + COVER_EPSILON)
                                 for w in outer + inner] + [infill_area])
    return tuple(inner), tuple(outer), infill_area, covered
