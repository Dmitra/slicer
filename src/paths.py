"""Extrusion path primitives shared by the generators, planner and writer."""
from dataclasses import dataclass
import numpy as np

OUTER_WALL = "Outer wall"
INNER_WALL = "Inner wall"
SPARSE = "Sparse infill"
SOLID = "Internal solid infill"
TOP = "Top surface"
BOTTOM = "Bottom surface"
BRIDGE = "Bridge"
GAP = "Gap infill"


@dataclass(frozen=True)
class Path:
    points: np.ndarray            # (N, 2); closed paths do not repeat the first point
    role: str
    width: float
    closed: bool = False
    unsupported: np.ndarray = None  # per-segment unsupported fraction (walls only)
    widths: np.ndarray = None       # per-segment extrusion width (variable-width centre lines)

    def length(self) -> float:
        pts = np.vstack([self.points, self.points[:1]]) if self.closed else self.points
        return float(np.sum(np.linalg.norm(np.diff(pts, axis=0), axis=1)))


@dataclass(frozen=True)
class Island:
    walls_inner: tuple   # Paths, ordered later by the planner
    walls_outer: tuple
    fills: tuple         # open Paths (infill, bridges, gap fill)
    outline: object      # shapely Polygon of the island, used for travel decisions


def rotate_closed(path: Path, start_index: int) -> tuple[np.ndarray, np.ndarray | None, np.ndarray | None]:
    """Return points starting at start_index and closed back on it, plus matching per-segment data."""
    points = np.roll(path.points, -start_index, axis=0)
    points = np.vstack([points, points[:1]])
    unsupported = None if path.unsupported is None else np.roll(path.unsupported, -start_index)
    widths = None if path.widths is None else np.roll(path.widths, -start_index)
    return points, unsupported, widths


def reverse_open(path: Path) -> Path:
    unsupported = None if path.unsupported is None else path.unsupported[::-1].copy()
    widths = None if path.widths is None else path.widths[::-1].copy()
    return Path(path.points[::-1].copy(), path.role, path.width, False, unsupported, widths)
