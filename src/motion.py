"""Per-segment speed/flow selection and a trapezoidal motion time model."""
from __future__ import annotations

import math
import numpy as np
from config import line_area, bridge_area
from paths import OUTER_WALL, INNER_WALL, SPARSE, SOLID, TOP, BOTTOM, BRIDGE, GAP
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from config import Settings, Speeds, Accelerations
    from planner import Stroke

JERK = 9.0
OVERHANG_BANDS = (0.10, 0.25, 0.50, 0.75)


def base_speed(role: str, speeds: Speeds, first_layer: bool) -> float:
    if first_layer:
        return speeds.first_layer if role in (OUTER_WALL, INNER_WALL, GAP) else speeds.first_layer_infill
    return {OUTER_WALL: speeds.outer_wall, INNER_WALL: speeds.inner_wall, SPARSE: speeds.sparse_infill,
            SOLID: speeds.solid_infill, BOTTOM: speeds.solid_infill, TOP: speeds.top_surface,
            BRIDGE: speeds.bridge, GAP: speeds.gap_fill}[role]


def acceleration(role: str, accel: Accelerations, first_layer: bool) -> float:
    if first_layer:
        return accel.first_layer
    return accel.outer_wall if role == OUTER_WALL else accel.top_surface if role == TOP else accel.default


def overhang_speed(fraction: np.ndarray, nominal: float, quartiles: tuple) -> np.ndarray:
    """Bambu-style slowdown: 10-25 % -> q1, 25-50 % -> q2, 50-75 % -> q3, >= 75 % -> q4."""
    speed = np.full(len(fraction), nominal, dtype=float)
    for low, cap in zip(OVERHANG_BANDS, quartiles):
        if cap > 0:
            speed = np.where(fraction > low, np.minimum(speed, cap), speed)
    return speed


def stroke_flow_area(stroke: Stroke, height: float, thick_bridges: bool = False) -> np.ndarray:
    """Cross-section per segment (array)."""
    segments = len(stroke.points) - 1
    if stroke.role == BRIDGE and thick_bridges:
        return np.full(segments, bridge_area(stroke.width))
    if stroke.widths is not None:
        return np.array([line_area(w, height) for w in stroke.widths[:segments]])
    return np.full(segments, line_area(stroke.width, height))


def stroke_speeds(stroke: Stroke, height: float, settings: Settings, first_layer: bool,
                  slowdown: float = 1.0) -> np.ndarray:
    segments = len(stroke.points) - 1
    nominal = base_speed(stroke.role, settings.speeds, first_layer)
    area = stroke_flow_area(stroke, height, settings.thick_bridges)
    speeds = np.minimum(nominal, settings.filament_max_volumetric / area)
    if stroke.unsupported is not None and not first_layer:
        speeds = np.minimum(speeds, overhang_speed(stroke.unsupported[:segments], nominal,
                                                   settings.speeds.overhang_quartiles))
    if slowdown < 1.0:
        speeds = np.maximum(np.minimum(speeds, settings.speeds.min_print), speeds * slowdown)
    return speeds


def segment_time(distance: float, v_max: float, accel: float, v_in: float, v_out: float) -> float:
    v_in, v_out = min(v_in, v_max), min(v_out, v_max)
    d_acc = (v_max ** 2 - v_in ** 2) / (2 * accel)
    d_dec = (v_max ** 2 - v_out ** 2) / (2 * accel)
    if d_acc + d_dec <= distance:
        return (v_max - v_in) / accel + (v_max - v_out) / accel + (distance - d_acc - d_dec) / v_max
    peak = math.sqrt(max((2 * accel * distance + v_in ** 2 + v_out ** 2) / 2, 0.0))
    peak = max(peak, v_in, v_out)
    return max((peak - v_in) / accel + (peak - v_out) / accel, distance / peak if peak else 0.0)


def polyline_time(points: np.ndarray, speeds: np.ndarray, accel: float) -> float:
    vectors = np.diff(points, axis=0)
    lengths = np.linalg.norm(vectors, axis=1)
    if len(lengths) == 0:
        return 0.0
    units = vectors / np.maximum(lengths, 1e-9)[:, None]
    cosines = np.clip(np.sum(units[:-1] * units[1:], axis=1), -1, 1)
    junction = np.maximum(JERK, np.minimum(speeds[:-1], speeds[1:]) * np.maximum(cosines, 0))
    entry = np.concatenate([[JERK], junction])
    exit_ = np.concatenate([junction, [JERK]])
    return float(sum(segment_time(d, v, accel, a, b) for d, v, a, b in zip(lengths, speeds, entry, exit_) if d > 0))


def straight_time(distance: float, v_max: float, accel: float) -> float:
    return segment_time(distance, v_max, accel, JERK, JERK) if distance > 0 else 0.0
