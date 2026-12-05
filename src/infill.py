"""Line infill: hatching on a fixed global grid, zig-zag linking, bridge direction, gap fill."""
from __future__ import annotations

import math
import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import MultiLineString
from paths import Path
from medial import centre_line_paths
from walls import polygons_of
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from shapely.geometry.base import BaseGeometry

MIN_SEGMENT = 0.3
LINK_TOLERANCE = 0.05
BRIDGE_ANGLE_STEP = 15
FILL_SIMPLIFY = 0.015
LEFTOVER_MIN_LENGTH = 1.0
MIN_CONCENTRIC_LOOP = 8.0     # inside large networks; junction blobs are left to the centre lines
COMPACT_REGION_AREA = 15.0


def rotate_points(points: np.ndarray, angle_deg: float) -> np.ndarray:
    a = math.radians(angle_deg)
    c, s = math.cos(a), math.sin(a)
    return points @ np.array([[c, s], [-s, c]])


def hatch(region: BaseGeometry, angle_deg: float, spacing: float) -> list[tuple]:
    """Segments (p0, p1, scanline) of lines k*spacing on a grid rotated by angle, clipped to region."""
    if region.is_empty:
        return []
    rotated = affinity.rotate(region, -angle_deg, origin=(0, 0))
    minx, miny, maxx, maxy = rotated.bounds
    first, last = math.floor(miny / spacing), math.ceil(maxy / spacing)
    rows = [k for k in range(first, last + 1)]
    lines = MultiLineString([[(minx - 1, k * spacing), (maxx + 1, k * spacing)] for k in rows])
    clipped = rotated.intersection(lines)
    segments = []
    for piece in getattr(clipped, "geoms", [clipped]):
        if piece.geom_type != "LineString" or piece.length < MIN_SEGMENT:
            continue
        coords = np.asarray(piece.coords)[:, :2]
        row = round(coords[0][1] / spacing)
        ends = rotate_points(coords[[0, -1]], angle_deg)
        segments.append((ends[0], ends[1], row))
    return segments


def link_inside(a: np.ndarray, b: np.ndarray, prepared_area: BaseGeometry) -> bool:
    return prepared_area.contains(shapely.LineString([a, b]))


def find_link(end: np.ndarray, row: int, segments: list[tuple], used: list[bool], max_link: float,
              area: BaseGeometry) -> tuple[int, bool] | None:
    best, best_dist = None, max_link
    for j, (p0, p1, other_row) in enumerate(segments):
        if used[j] or abs(other_row - row) != 1:
            continue
        for flip, start in ((False, p0), (True, p1)):
            dist = float(np.linalg.norm(start - end))
            if dist < best_dist and link_inside(end, start, area):
                best, best_dist = (j, flip), dist
    return best


def link_segments(segments: list[tuple], region: BaseGeometry, max_link: float) -> list[np.ndarray]:
    """Greedy zig-zag chaining of hatch segments through short links that stay inside the region."""
    order = sorted(range(len(segments)), key=lambda i: (segments[i][2], segments[i][0][0]))
    segments = [segments[i] for i in order]
    area = region.buffer(LINK_TOLERANCE)
    shapely.prepare(area)
    used = [False] * len(segments)
    chains = []
    for i, (p0, p1, row) in enumerate(segments):
        if used[i]:
            continue
        used[i] = True
        chain, end, current_row = [p0, p1], p1, row
        while True:
            found = find_link(end, current_row, segments, used, max_link, area)
            if found is None:
                break
            j, flip = found
            used[j] = True
            a, b, current_row = segments[j]
            a, b = (b, a) if flip else (a, b)
            chain.extend([a, b])
            end = b
        chains.append(np.array(chain))
    return chains


def fill_paths(region: BaseGeometry, role: str, width: float, angle: float, spacing: float,
               link_factor: float = 2.5) -> list[Path]:
    segments = hatch(region, angle, spacing)
    chains = link_segments(segments, region, spacing * link_factor) if segments else []
    return [Path(chain, role, width) for chain in chains]


def span_score(region: BaseGeometry, angle: float) -> float:
    segments = hatch(region, angle, 0.4)
    if not segments:
        return math.inf
    lengths = sorted(np.linalg.norm(p1 - p0) for p0, p1, _ in segments)
    return lengths[int(0.9 * (len(lengths) - 1))]


def bridge_angle(unsupported: BaseGeometry) -> int:
    """Direction that crosses the unsupported area along its shortest span."""
    angles = range(0, 180, BRIDGE_ANGLE_STEP)
    return min(angles, key=lambda a: span_score(unsupported, a))


def gap_fill(gaps: BaseGeometry, height: float) -> list[Path]:
    return centre_line_paths(gaps)


def concentric_paths(region: BaseGeometry, role: str, width: float, spacing: float, height: float) -> list[Path]:
    """Full-width loops where the region is at least two lines wide, centre lines for the remainder."""
    paths, remaining = [], region
    min_loop = MIN_SEGMENT * 3 if region.area < COMPACT_REGION_AREA else MIN_CONCENTRIC_LOOP
    while True:
        core = remaining.buffer(-spacing, join_style="round", quad_segs=6)
        if core.is_empty:
            break
        loop_area = core.buffer(spacing / 2, join_style="round", quad_segs=6)
        for polygon in polygons_of(loop_area.simplify(FILL_SIMPLIFY)):
            for ring in [polygon.exterior, *polygon.interiors]:
                if ring.length >= min_loop:
                    paths.append(Path(np.asarray(ring.coords)[:-1, :2], role, width, closed=True))
        remaining = core
    covered = shapely.union_all([shapely.LinearRing(p.points).buffer(spacing / 2) for p in paths]) if paths else None
    rest = region if covered is None else region.difference(covered)
    return paths + centre_line_paths(rest, role, LEFTOVER_MIN_LENGTH)
