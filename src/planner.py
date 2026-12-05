"""Order islands and paths inside each layer to minimise travel; pick seams and path directions."""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np
import shapely
from paths import rotate_closed, reverse_open, BRIDGE, INNER_WALL, OUTER_WALL
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from paths import Path, Island

SEAM_OVERHANG_PENALTY = 6.0   # mm of extra travel we accept to keep the seam off an overhang
SEAM_OVERHANG_LIMIT = 0.25
CLUSTER_MIN_RINGS = 3


@dataclass(frozen=True)
class Stroke:
    points: np.ndarray        # (N, 2) polyline in print order (closed loops repeat the start point)
    role: str
    width: float
    unsupported: np.ndarray   # per-segment fraction or None
    island: int
    closed: bool
    widths: np.ndarray = None # per-segment widths or None


def seam_index(path: Path, position: np.ndarray) -> int:
    distance = np.linalg.norm(path.points - position, axis=1)
    if path.unsupported is not None:
        around = np.maximum(path.unsupported, np.roll(path.unsupported, 1))
        distance = distance + SEAM_OVERHANG_PENALTY * (around > SEAM_OVERHANG_LIMIT)
    return int(np.argmin(distance))


def loop_stroke(path: Path, position: np.ndarray, island: int) -> Stroke:
    start = seam_index(path, position)
    points, unsupported, widths = rotate_closed(path, start)
    return Stroke(points, path.role, path.width, unsupported, island, True, widths)


def open_stroke(path: Path, position: np.ndarray, island: int) -> Stroke:
    if np.linalg.norm(path.points[-1] - position) < np.linalg.norm(path.points[0] - position):
        path = reverse_open(path)
    return Stroke(path.points, path.role, path.width, path.unsupported, island, False, path.widths)


def nearest_first(items: list[Path], position: np.ndarray, distance_fn: Callable,
                  emit: Callable) -> tuple[list[Stroke], np.ndarray]:
    """Greedy nearest-neighbour ordering; emit(item, position) returns the stroke and the new position."""
    pending, strokes = list(items), []
    while pending:
        best = min(range(len(pending)), key=lambda k: distance_fn(pending[k], position))
        stroke = emit(pending.pop(best), position)
        strokes.append(stroke)
        position = stroke.points[-1]
    return strokes, position


def loop_distance(path: Path, position: np.ndarray) -> float:
    return float(np.min(np.linalg.norm(path.points - position, axis=1)))


def open_distance(path: Path, position: np.ndarray) -> float:
    return float(min(np.linalg.norm(path.points[0] - position), np.linalg.norm(path.points[-1] - position)))


def any_distance(path: Path, position: np.ndarray) -> float:
    return loop_distance(path, position) if path.closed else open_distance(path, position)


def plan_cluster(paths: list[Path], index: int, position: np.ndarray) -> tuple[list[Stroke], np.ndarray]:
    """Inner walls, then outer walls (overhangs lean on the inner wall), then bridges, then other fill."""
    strokes = []
    emit = lambda path, pos: loop_stroke(path, pos, index) if path.closed else open_stroke(path, pos, index)
    groups = ([p for p in paths if p.role == INNER_WALL], [p for p in paths if p.role == OUTER_WALL],
              [p for p in paths if p.role == BRIDGE],
              [p for p in paths if p.role not in (INNER_WALL, OUTER_WALL, BRIDGE)])
    for group in groups:
        part, position = nearest_first(group, position, any_distance, emit)
        strokes.extend(part)
    return strokes, position


def ring_clusters(island: Island) -> list[list[Path]]:
    """Group an island's paths by the outline ring (exterior or hole) they are closest to."""
    paths = [*island.walls_inner, *island.walls_outer, *island.fills]
    rings = [island.outline.exterior, *island.outline.interiors]
    if not paths:
        return []
    if len(rings) < CLUSTER_MIN_RINGS:
        return [paths]
    probes = shapely.points([p.points[len(p.points) // 2] for p in paths])
    distance = shapely.distance(np.array(rings, dtype=object)[:, None], probes[None, :])
    owner = np.argmin(distance, axis=0)
    clusters = [[p for p, o in zip(paths, owner) if o == k] for k in range(len(rings))]
    return [c for c in clusters if c]


def cluster_distance(paths: list[Path], position: np.ndarray) -> float:
    walls = [p for p in paths if p.role == INNER_WALL] or paths
    return min(any_distance(p, position) for p in walls)


def plan_island(island: Island, index: int, position: np.ndarray) -> tuple[list[Stroke], np.ndarray]:
    strokes, pending = [], ring_clusters(island)
    while pending:
        best = min(range(len(pending)), key=lambda k: cluster_distance(pending[k], position))
        part, position = plan_cluster(pending.pop(best), index, position)
        strokes.extend(part)
    return strokes, position


def plan_layer(islands: list[Island], position: np.ndarray) -> tuple[list[Stroke], np.ndarray]:
    """Returns strokes for the layer and the final nozzle position."""
    pending = list(range(len(islands)))
    strokes = []
    while pending:
        point = shapely.Point(position)
        best = min(pending, key=lambda k: islands[k].outline.exterior.distance(point)
                   if not islands[k].outline.contains(point) else 0.0)
        pending.remove(best)
        part, position = plan_island(islands[best], best, np.asarray(position))
        strokes.extend(part)
    return strokes, position
