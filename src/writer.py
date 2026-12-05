"""G-code emission: travel with retraction/wipe/lift decisions, extrusion, fans and time bookkeeping."""
from __future__ import annotations

import numpy as np
import shapely
from config import FILAMENT_AREA
from motion import stroke_speeds, stroke_flow_area, polyline_time, straight_time, acceleration
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from shapely.geometry.base import BaseGeometry
    from config import Settings
    from planner import Stroke

Z_SPEED = 30.0
Z_ACCEL = 500.0


def fmt(value: float, digits: int = 3) -> str:
    text = f"{value:.{digits}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def split_exactly(total: float, weights: np.ndarray, digits: int = 5) -> list[float]:
    """Split `total` proportionally to weights so the rounded parts add up exactly to the rounded total."""
    parts = [round(total * w / weights.sum(), digits) for w in weights[:-1]]
    return parts + [round(total - sum(parts), digits)]


def walk(points: np.ndarray, distance: float) -> np.ndarray:
    """Points along a polyline from its first point up to the given length."""
    out, left = [points[0]], distance
    for a, b in zip(points[:-1], points[1:]):
        step = float(np.linalg.norm(b - a))
        if step >= left:
            out.append(a + (b - a) * (left / step))
            return np.array(out)
        out.append(b)
        left -= step
    return np.array(out)


class GcodeWriter:
    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self.lines = []
        self.position = None
        self.z = 0.0
        self.feed = None
        self.accel = None
        self.retracted = 0.0
        self.elapsed = 0.0
        self.extruded = 0.0
        self.last_stroke = None
        self.travel_distance = 0.0
        self.travel_time = 0.0
        self.retractions = 0
        self.lifts = 0
        self.progress_marks = []
        self.role_time = {}

    def mark_progress(self, layer_index: int) -> None:
        self.progress_marks.append((len(self.lines), self.elapsed, layer_index))
        self.lines.append(None)

    def finalize(self) -> list[str]:
        total = self.elapsed
        lines = list(self.lines)
        for index, elapsed, _ in self.progress_marks:
            percent = int(100 * elapsed / total) if total else 0
            remaining = int(round((total - elapsed) / 60))
            lines[index] = f"M73 P{percent} R{remaining}"
        return lines

    def emit(self, line: str, seconds: float = 0.0) -> None:
        self.lines.append(line)
        self.elapsed += seconds

    def raw(self, text: str) -> None:
        self.lines.extend(text.rstrip("\n").split("\n"))

    def set_accel(self, value: float) -> None:
        if value != self.accel:
            self.emit(f"M204 S{int(value)}")
            self.accel = value

    def feed_word(self, speed: float) -> str:
        value = int(round(speed * 60))
        if value == self.feed:
            return ""
        self.feed = value
        return f" F{value}"

    def retract(self) -> None:
        if self.retracted > 0:
            return
        length = self.s.retract_length
        wipe = self.wipe_points()
        if wipe is not None and len(wipe) > 1:
            span = np.linalg.norm(np.diff(wipe, axis=0), axis=1)
            speed = min(self.s.speeds.travel, span.sum() / (length / self.s.retract_speed))
            for point, piece, e in zip(wipe[1:], span, split_exactly(length, span)):
                self.emit(f"G1 X{fmt(point[0])} Y{fmt(point[1])} E-{fmt(e, 5)}{self.feed_word(speed)}",
                          piece / speed)
            self.position = wipe[-1]
        else:
            self.emit(f"G1 E-{fmt(length, 5)}{self.feed_word(self.s.retract_speed)}", length / self.s.retract_speed)
        self.retracted = length
        self.retractions += 1

    def wipe_points(self) -> np.ndarray | None:
        stroke = self.last_stroke
        if stroke is None or self.s.wipe_distance <= 0:
            return None
        path = stroke.points if stroke.closed else stroke.points[::-1]
        if stroke.closed:
            path = np.vstack([path[-1:], path[1:]])
        return walk(path, self.s.wipe_distance)

    def deretract(self) -> None:
        if self.retracted <= 0:
            return
        speed = self.s.deretract_speed
        self.emit(f"G1 E{fmt(self.retracted, 5)}{self.feed_word(speed)}", self.retracted / speed)
        self.retracted = 0.0

    def move_z(self, z: float, speed: float = Z_SPEED) -> None:
        self.emit(f"G1 Z{fmt(z)}{self.feed_word(speed)}", straight_time(abs(z - self.z), speed, Z_ACCEL))
        self.z = z

    def travel(self, target: np.ndarray, area: BaseGeometry | None, first_layer: bool) -> None:
        target = np.asarray(target, dtype=float)
        if self.position is None:
            self.emit(f"G1 X{fmt(target[0])} Y{fmt(target[1])}{self.feed_word(self.s.speeds.travel)}", 1.0)
            self.position = target
            return
        distance = float(np.linalg.norm(target - self.position))
        if distance < 1e-3:
            return
        accel = self.s.accel.first_layer_travel if first_layer else self.s.accel.travel
        speed = self.s.speeds.first_layer_travel if first_layer else self.s.speeds.travel
        inside = area is not None and area.contains(shapely.LineString([self.position, target]))
        needs_retract = not inside and distance >= self.s.retract_min_travel
        if needs_retract:
            self.retract()
        lift = needs_retract and self.s.z_hop > 0 and distance >= self.s.z_hop_min_travel and not first_layer
        self.set_accel(accel)
        if lift:
            self.lift_travel(target, speed, accel)
        else:
            seconds = straight_time(float(np.linalg.norm(target - self.position)), speed, accel)
            self.emit(f"G1 X{fmt(target[0])} Y{fmt(target[1])}{self.feed_word(speed)}", seconds)
            self.travel_time += seconds
        self.travel_distance += distance
        self.position = target

    def lift_travel(self, target: np.ndarray, speed: float, accel: float) -> None:
        """Slope lift: rise during the first millimetre of travel, drop vertically at the target."""
        start = self.position
        vector = target - start
        distance = float(np.linalg.norm(vector))
        ramp = start + vector * min(1.0, distance / 2) / distance
        hop_z = self.z + self.s.z_hop
        rise = max(straight_time(self.s.z_hop, Z_SPEED, Z_ACCEL), straight_time(min(1.0, distance / 2), speed, accel))
        self.emit(f"G1 X{fmt(ramp[0])} Y{fmt(ramp[1])} Z{fmt(hop_z)}{self.feed_word(speed)}", rise)
        cruise = straight_time(float(np.linalg.norm(target - ramp)), speed, accel)
        self.emit(f"G1 X{fmt(target[0])} Y{fmt(target[1])}", cruise)
        drop = straight_time(self.s.z_hop, Z_SPEED, Z_ACCEL)
        self.emit(f"G1 Z{fmt(self.z)}{self.feed_word(Z_SPEED)}", drop)
        self.travel_time += rise + cruise + drop
        self.lifts += 1

    def extrude(self, stroke: Stroke, height: float, first_layer: bool, slowdown: float) -> None:
        speeds = stroke_speeds(stroke, height, self.s, first_layer, slowdown)
        area = stroke_flow_area(stroke, height, self.s.thick_bridges)
        flow = self.s.flow_ratio * (self.s.bridge_flow if stroke.role == "Bridge" else 1.0)
        self.set_accel(acceleration(stroke.role, self.s.accel, first_layer))
        self.deretract()
        points = stroke.points
        lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
        self.emit(f";TYPE:{stroke.role}")
        self.emit(f"; FEATURE: {stroke.role}")
        self.emit(f"; LINE_WIDTH: {fmt(stroke.width, 3)}")
        for point, length, speed, section in zip(points[1:], lengths, speeds, area):
            if length < 1e-4:
                continue
            e = section * length / FILAMENT_AREA * flow
            self.extruded += e
            self.emit(f"G1 X{fmt(point[0])} Y{fmt(point[1])} E{fmt(e, 5)}{self.feed_word(speed)}")
        seconds = polyline_time(points, speeds, self.accel)
        self.elapsed += seconds
        self.role_time[stroke.role] = self.role_time.get(stroke.role, 0.0) + seconds
        self.position = points[-1]
        self.last_stroke = stroke
