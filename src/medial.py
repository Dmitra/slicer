"""Variable-width centre lines for thin regions (medial axis from a Voronoi diagram of the outline)."""
import numpy as np
import shapely
from paths import Path, GAP
from walls import polygons_of

SAMPLE_STEP = 0.15
MIN_WIDTH = 0.2
MAX_WIDTH = 0.8
MIN_AREA = 0.1
MIN_LENGTH = 0.4
SPUR_LENGTH = 0.5


def medial_lines(polygon: shapely.Polygon) -> list[shapely.LineString]:
    boundary = shapely.segmentize(polygon.boundary, SAMPLE_STEP)
    points = shapely.MultiPoint(shapely.get_coordinates(boundary))
    edges = shapely.voronoi_polygons(points, only_edges=True)
    inner = polygon.buffer(-0.01)
    shapely.prepare(inner)
    kept = [e for e in getattr(edges, "geoms", [edges]) if inner.contains(e)]
    if not kept:
        return []
    merged = shapely.line_merge(shapely.MultiLineString(kept))
    return [line for line in getattr(merged, "geoms", [merged]) if line.length > 0]


def prune_spurs(lines: list[shapely.LineString], polygon: shapely.Polygon) -> list[shapely.LineString]:
    """Drop short dangling branches that run into corners."""
    if len(lines) < 2:
        return lines
    ends = [np.asarray(line.coords)[[0, -1]] for line in lines]
    all_ends = np.vstack(ends)
    kept = []
    for line, (a, b) in zip(lines, ends):
        if line.length >= SPUR_LENGTH:
            kept.append(line)
            continue
        joined = [np.sum(np.linalg.norm(all_ends - p, axis=1) < 1e-6) > 1 for p in (a, b)]
        if all(joined):
            kept.append(line)
    return kept


def axis_line(polygon: shapely.Polygon, role: str) -> list[Path]:
    """Fallback for disc-like blobs whose medial axis collapses: one line along the long axis."""
    rectangle = np.asarray(polygon.minimum_rotated_rectangle.exterior.coords)[:4]
    edges = np.diff(np.vstack([rectangle, rectangle[:1]]), axis=0)
    longest = edges[np.argmax(np.linalg.norm(edges, axis=1))]
    length = float(np.linalg.norm(longest))
    centre = np.asarray(polygon.centroid.coords)[0]
    direction = longest / length
    clipped = polygon.intersection(shapely.LineString([centre - direction * length, centre + direction * length]))
    if clipped.geom_type != "LineString" or clipped.length < MIN_LENGTH / 2:
        return []
    width = float(np.clip(polygon.area / clipped.length, MIN_WIDTH, MAX_WIDTH))
    coords = np.asarray(clipped.coords)[:, :2]
    return [Path(coords, role, width, widths=np.full(len(coords) - 1, width))]


def centre_line_paths(region: shapely.Geometry, role: str = GAP, min_length: float = MIN_LENGTH) -> list[Path]:
    paths = []
    for polygon in polygons_of(region):
        if polygon.area < MIN_AREA or polygon.buffer(-MIN_WIDTH / 2).is_empty:
            continue
        lines = prune_spurs(medial_lines(polygon), polygon)
        if not lines or max(line.length for line in lines) < min_length:
            paths.extend(axis_line(polygon, role))
            continue
        for line in lines:
            line = line.simplify(0.02)
            if line.length < min_length:
                continue
            coords = np.asarray(line.coords)[:, :2]
            mids = (coords[:-1] + coords[1:]) / 2
            widths = 2 * shapely.distance(polygon.boundary, shapely.points(mids))
            widths = np.clip(widths, MIN_WIDTH, MAX_WIDTH)
            paths.append(Path(coords, role, float(np.median(widths)), widths=widths))
    return paths
