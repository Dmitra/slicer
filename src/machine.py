"""H2D machine G-code blocks rendered from the printer's own profile templates."""
from __future__ import annotations

import json
from pathlib import Path
from template import render
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from config import Settings

# Copied from Bambu Studio's bundled BBL profiles so the slicer has no runtime dependency on the app.
PROFILE_DIR = Path(__file__).resolve().parent / "profiles"
TEMPLATE_FILES = {
    "start": "Bambu Lab H2D 0.4 nozzle template machine_start_gcode.json",
    "end": "Bambu Lab H2D 0.4 nozzle template machine_end_gcode.json",
    "layer_change": "Bambu Lab H2D 0.4 nozzle template layer_change_gcode.json",
    "timelapse": "Bambu Lab H2D 0.4 nozzle template time_lapse_gcode.json",
    "wrapping": "Bambu Lab H2D 0.4 nozzle template wrapping_detection_gcode.json",
}
NOZZLE_TEMP_RANGE_HIGH = 240      # PLA flush temperature fallback (nozzle_temperature_range_high)
RETRACTION_DISTANCE_WHEN_CUT = 10  # H2D 0.4 machine profile
RETRACTION_DISTANCE_WHEN_EC = 10   # filament template
VITRIFICATION_TEMP = 45            # PLA
DEFAULT_FILAMENT_TEMP = 220        # Bambu PLA Matte default for the unused project filaments
NO_DYNAMIC_NOZZLE_MAP = -1         # H2D: NOZZLE_ID_FOR_GCODE() yields -1


def load_template(kind: str) -> str:
    data = json.loads((PROFILE_DIR / TEMPLATE_FILES[kind]).read_text())
    key = next(k for k in data if k.endswith("gcode"))
    return data[key]


def filament_list(settings: Settings, value: int, other: int) -> list[int]:
    return [value if i == settings.filament_index else other for i in range(settings.filament_count)]


def physical_first_filaments(settings: Settings) -> list[int]:
    """Index = physical extruder (0 right, 1 left); value = first filament on it or -1."""
    physical = settings.filament_map % 2
    return [settings.filament_index if i == physical else -1 for i in range(2)]


def base_variables(settings: Settings, plan_stats: dict) -> dict:
    temps = filament_list(settings, settings.nozzle_temp, DEFAULT_FILAMENT_TEMP)
    first = physical_first_filaments(settings)
    return {
        "overall_chamber_temperature": 0,
        "min_vitrification_temperature": VITRIFICATION_TEMP,
        "nozzle_diameter_at_nozzle_id": [settings.nozzle_diameter, settings.nozzle_diameter],
        "initial_no_support_nozzle_id": 0,
        "initial_no_support_filament_id": settings.filament_index,
        "initial_no_support_hotend": NO_DYNAMIC_NOZZLE_MAP,
        "is_all_bbl_filament": True,
        "cooling_filter_enabled": False,
        "filament_type": ["PLA"] * settings.filament_count,
        "bed_temperature_initial_layer_single": settings.bed_temp,
        "curr_bed_type": settings.bed_type,
        "nozzle_temperature_initial_layer": temps,
        "nozzle_temperature": temps,
        "filament_map": [settings.filament_map] * settings.filament_count,
        "max_print_z": int(-(-plan_stats["max_z"] // 1)),
        "flush_volumetric_speeds": [float(settings.filament_max_volumetric)] * settings.filament_count,
        "flush_temperatures": [NOZZLE_TEMP_RANGE_HIGH] * settings.filament_count,
        "filament_max_volumetric_speed": [float(settings.filament_max_volumetric)] * settings.filament_count,
        "long_retraction_when_ec": True,
        "retraction_distance_when_ec": RETRACTION_DISTANCE_WHEN_EC,
        "retraction_distances_when_cut": [RETRACTION_DISTANCE_WHEN_CUT] * settings.filament_count,
        "first_layer_print_min": list(plan_stats["first_layer_min"]),
        "first_layer_print_size": list(plan_stats["first_layer_size"]),
        "has_tpu_in_first_layer": False,
        "first_non_support_filaments": first,
        "first_filaments": first,
        "total_layer_count": plan_stats["layer_count"],
        "spiral_mode": False,
        "timelapse_type": 0,
        "has_timelapse_safe_pos": False,
        "timelapse_inline_photo": False,
        "farthest_point_timelapse_enabled": False,
        "most_used_physical_extruder_id": settings.filament_map % 2,
        "curr_physical_extruder_id": settings.filament_map % 2,
        "timelapse_pos_x": 0,
        "timelapse_pos_y": 0,
    }


def tidy(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.split("\n") if line.strip())


class MachineGcode:
    def __init__(self, settings: Settings, plan_stats: dict) -> None:
        self.variables = base_variables(settings, plan_stats)
        self.templates = {kind: load_template(kind) for kind in TEMPLATE_FILES}

    def start(self) -> str:
        return tidy(render(self.templates["start"], self.variables))

    def end(self, max_layer_z: float) -> str:
        return tidy(render(self.templates["end"], {**self.variables, "max_layer_z": max_layer_z}))

    def layer_change(self, layer_num: int, layer_z: float, max_layer_z: float) -> str:
        variables = {**self.variables, "layer_num": layer_num, "layer_z": layer_z, "max_layer_z": max_layer_z}
        blocks = [render(self.templates["layer_change"], variables)]
        blocks.append(render(self.templates["timelapse"], variables))
        blocks.append(render(self.templates["wrapping"], variables))
        return "\n".join(tidy(block) for block in blocks if block.strip())
