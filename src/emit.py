"""Layer-level emission: fan policy, minimum layer time, strokes -> G-code."""
from __future__ import annotations

import numpy as np
import shapely
from motion import stroke_speeds, polyline_time, acceleration, straight_time
from paths import BRIDGE
from writer import fmt
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from config import Settings
    from layers import Layer
    from machine import MachineGcode
    from paths import Island
    from planner import Stroke
    from writer import GcodeWriter
    from shapely.geometry.base import BaseGeometry

PWM_MAX = 255
TRAVEL_INSIDE_MARGIN = 0.05


def pwm(percent: float) -> int:
    return int(round(PWM_MAX * percent / 100))


def has_overhang(strokes: list[Stroke], threshold: float) -> bool:
    for stroke in strokes:
        if stroke.role == BRIDGE:
            return True
        if stroke.unsupported is not None and np.any(stroke.unsupported >= threshold):
            return True
    return False


def estimate_layer_time(strokes: list[Stroke], height: float, settings: Settings, first_layer: bool) -> float:
    total, position = 0.0, None
    for stroke in strokes:
        if position is not None:
            total += straight_time(float(np.linalg.norm(stroke.points[0] - position)), settings.speeds.travel,
                                   settings.accel.travel)
        speeds = stroke_speeds(stroke, height, settings, first_layer)
        total += polyline_time(stroke.points, speeds, acceleration(stroke.role, settings.accel, first_layer))
        position = stroke.points[-1]
    return total


def fan_percent(layer_index: int, layer_time: float, overhang: bool, settings: Settings) -> int:
    if layer_index == 0:
        return 0
    if overhang:
        return settings.fan_overhang
    if layer_time <= settings.slow_down_layer_time:
        return settings.fan_max
    if layer_time >= settings.fan_cooling_layer_time:
        return settings.fan_min
    span = settings.fan_cooling_layer_time - settings.slow_down_layer_time
    ratio = (layer_time - settings.slow_down_layer_time) / span
    return int(round(settings.fan_max - (settings.fan_max - settings.fan_min) * ratio))


def travel_area(islands: list[Island], index: int, cache: dict) -> BaseGeometry:
    """Island outline grown by a hair and prepared, so 'travel stays inside' checks are cheap."""
    if index not in cache:
        area = islands[index].outline.buffer(TRAVEL_INSIDE_MARGIN)
        shapely.prepare(area)
        cache[index] = area
    return cache[index]


def emit_layer(writer: GcodeWriter, layer: Layer, strokes: list[Stroke], islands: list[Island], machine: MachineGcode,
               max_z: float, settings: Settings) -> float:
    first_layer = layer.index == 0
    estimate = estimate_layer_time(strokes, layer.height, settings, first_layer)
    slowdown = min(1.0, estimate / settings.slow_down_layer_time) if estimate > 0 else 1.0
    fan = fan_percent(layer.index, estimate, has_overhang(strokes, settings.overhang_fan_threshold), settings)
    writer.emit("; CHANGE_LAYER")
    writer.emit(f"; Z_HEIGHT: {fmt(layer.z)}")
    writer.emit(f"; LAYER_HEIGHT: {fmt(layer.height)}")
    writer.retract()
    writer.raw(machine.layer_change(layer.index, layer.z, max_z))
    writer.mark_progress(layer.index)
    writer.emit(f"M106 S{pwm(fan)}")
    if layer.index == 1:
        writer.emit(f"M106 P2 S{pwm(settings.aux_fan)}")
        writer.emit("; open powerlost recovery")
        writer.emit("M1007 S1")
    if layer.index == 0 and strokes:
        writer.travel(strokes[0].points[0], None, first_layer)
    writer.move_z(layer.z)
    travel_areas = {}
    for stroke in strokes:
        same_island = writer.last_stroke is not None and writer.last_stroke.island == stroke.island
        area = travel_area(islands, stroke.island, travel_areas) if same_island else None
        writer.travel(stroke.points[0], area, first_layer)
        writer.extrude(stroke, layer.height, first_layer, slowdown)
    return max(estimate, settings.slow_down_layer_time if slowdown < 1 else estimate)
