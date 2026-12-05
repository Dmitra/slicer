"""Static checks of a generated .gcode / .gcode.3mf against the print plan.

Usage: validate.py <file.gcode.3mf>
Exit code 1 if any check fails.
"""
import hashlib
import math
import re
import sys
import zipfile
from dataclasses import dataclass, field

sys.path.insert(0, __file__.rsplit("/tools/", 1)[0])
from config import Settings, FILAMENT_AREA  # noqa: E402

WORD = re.compile(r"([XYZEFST])(-?[\d.]+)")
LEFT_NOZZLE_AREA = (0.0, 0.0, 325.0, 320.0)
FLOW_TOLERANCE = 1.02
MIN_WIDTH, MAX_WIDTH = 0.15, 0.85
RETRACT_TOLERANCE = 1e-5


@dataclass
class Report:
    failures: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def check(self, condition: bool, message: str) -> None:
        (self.notes if condition else self.failures).append(("ok   " if condition else "FAIL ") + message)


def print_section(lines: list) -> list:
    start = next(i for i, line in enumerate(lines) if line.startswith("; MACHINE_START_GCODE_END"))
    end = next(i for i, line in enumerate(lines) if line.startswith(";========== H2D end"))
    return lines[start:end]


def scan_moves(section: list, settings: Settings, report: Report) -> dict:
    x = y = None
    z, feed, retracted, layer_height = 0.0, 0.0, 0.0, settings.first_layer_height
    stats = {"max_flow": 0.0, "max_print_speed": 0.0, "max_travel_speed": 0.0,
             "bounds": [math.inf, math.inf, -math.inf, -math.inf], "layer_z": [], "z_off_layer": 0,
             "retract_errors": 0, "width_out_of_range": 0, "moves": 0}
    layer_z = None
    for line in section:
        if line.startswith("; LAYER_HEIGHT:"):
            layer_height = float(line.split(":")[1])
        if line.startswith("; Z_HEIGHT:"):
            layer_z = float(line.split(":")[1])
            stats["layer_z"].append(layer_z)
        if not line.startswith("G1 "):
            continue
        words = dict((k, float(v)) for k, v in WORD.findall(line))
        feed = words.get("F", feed)
        if "Z" in words and layer_z is not None:
            z = words["Z"]
            if abs(z - layer_z) > 1e-6 and z > layer_z + settings.z_hop + 1e-6:
                stats["z_off_layer"] += 1
        e = words.get("E", 0.0)
        nx, ny = words.get("X", x), words.get("Y", y)
        distance = math.hypot(nx - x, ny - y) if x is not None and nx is not None else 0.0
        if e < 0:
            retracted += -e
        elif e > 0 and distance == 0:
            retracted -= e
        if retracted < -RETRACT_TOLERANCE or retracted > settings.retract_length + RETRACT_TOLERANCE:
            stats["retract_errors"] += 1
        if distance > 0 and e > 0:
            check_extrusion(distance, e, feed, layer_height, settings, stats)
            grow(stats["bounds"], nx, ny)
        elif distance > 0:
            stats["max_travel_speed"] = max(stats["max_travel_speed"], feed / 60)
        x, y = nx, ny
        stats["moves"] += 1
    return stats


def check_extrusion(distance: float, e: float, feed: float, layer_height: float, settings: Settings,
                    stats: dict) -> None:
    volume = e * FILAMENT_AREA / settings.flow_ratio
    seconds = distance / (feed / 60)
    stats["max_flow"] = max(stats["max_flow"], volume / seconds)
    stats["max_print_speed"] = max(stats["max_print_speed"], feed / 60)
    area = volume / distance
    width = area / layer_height + layer_height * (1 - math.pi / 4)
    if not MIN_WIDTH <= width <= MAX_WIDTH * 1.6:
        stats["width_out_of_range"] += 1


def grow(bounds: list[float], x: float, y: float) -> None:
    bounds[0], bounds[1] = min(bounds[0], x), min(bounds[1], y)
    bounds[2], bounds[3] = max(bounds[2], x), max(bounds[3], y)


def check_machine(text: str, settings: Settings, report: Report) -> None:
    report.check("T2 H-1" in text and not re.search(r"^T[013-9]\b", text, re.M), "only filament 3 (T2) is selected")
    report.check("M104 S200 T1" in text and "G151 P1 M" in text, "left nozzle (T1) heated to 200 C")
    report.check("M620 S2A H-1" in text, "AMS switch to filament index 2 (slot 3 by default mapping)")
    report.check("M140 S55" in text and "M190 S55" in text, "bed 55 C (Textured PEI)")
    report.check("G29.1 Z-0.02" in text, "Textured PEI z-trim applied")
    report.check("M1002 set_filament_type:PLA" in text, "filament type PLA declared")
    report.check(not re.search(r"\b(nan|inf)\b", text, re.I), "no NaN/inf values")
    report.check("{" not in text.split("; EXECUTABLE_BLOCK_START", 1)[1], "no unrendered template placeholders")


def validate(path: str) -> Report:
    settings, report = Settings(), Report()
    with zipfile.ZipFile(path) as archive:
        gcode = archive.read("Metadata/plate_1.gcode")
        md5 = archive.read("Metadata/plate_1.gcode.md5").decode()
        slice_info = archive.read("Metadata/slice_info.config").decode()
        names = archive.namelist()
    report.check(hashlib.md5(gcode).hexdigest().upper() == md5, "plate_1.gcode.md5 matches")
    report.check('filament id="3"' in slice_info and 'type="PLA"' in slice_info, "slice_info lists filament 3 PLA")
    report.check(all(n in names for n in ("Metadata/plate_1.png", "3D/3dmodel.model", "[Content_Types].xml")),
                 "package contains thumbnail, model and content types")
    text = gcode.decode()
    check_machine(text, settings, report)
    lines = text.split("\n")
    layers = sum(1 for line in lines if line.startswith("; CHANGE_LAYER"))
    report.check(layers == sum(1 for line in lines if line.startswith("M991 S0 P") and "notify" in line),
                 f"{layers} layers, each with M991 layer notification")
    stats = scan_moves(print_section(lines), settings, report)
    x0, y0, x1, y1 = stats["bounds"]
    area = LEFT_NOZZLE_AREA
    report.check(area[0] <= x0 and x1 <= area[2] and area[1] <= y0 and y1 <= area[3],
                 f"extrusions inside left-nozzle area: X {x0:.1f}..{x1:.1f}, Y {y0:.1f}..{y1:.1f}")
    zs = stats["layer_z"]
    report.check(all(b > a for a, b in zip(zs, zs[1:])) and abs(zs[0] - settings.first_layer_height) < 1e-6,
                 f"layer Z strictly increasing from {zs[0]} to {zs[-1]}")
    report.check(stats["z_off_layer"] == 0, f"every Z move stays at its layer height + z-hop "
                 f"({stats['z_off_layer']} off)")
    report.check(stats["retract_errors"] == 0, f"retraction state balanced ({stats['retract_errors']} errors)")
    report.check(stats["max_flow"] <= settings.filament_max_volumetric * FLOW_TOLERANCE,
                 f"max volumetric flow {stats['max_flow']:.1f} mm3/s (limit {settings.filament_max_volumetric})")
    report.check(stats["max_print_speed"] <= max(settings.speeds.sparse_infill, settings.speeds.solid_infill) + 1,
                 f"max print speed {stats['max_print_speed']:.0f} mm/s")
    report.check(stats["width_out_of_range"] == 0, f"implied line widths plausible ({stats['width_out_of_range']} off)")
    return report


if __name__ == "__main__":
    result = validate(sys.argv[1])
    for line in result.notes + result.failures:
        print(line)
    sys.exit(1 if result.failures else 0)
