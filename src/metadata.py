"""Bambu 3MF metadata files: slice_info.config, model_settings.config, plate_1.json, project_settings.config."""
from __future__ import annotations

import json
from xml.sax.saxutils import quoteattr
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import trimesh
    from config import Settings

CLIENT_VERSION = "02.04.00.70"
PRINTER_MODEL_ID = "O1D"
TRAY_INFO_IDX = "GFA01"   # Bambu PLA Matte
FIRST_IDENTIFY_ID = 100


def meta(key: str, value: object, indent: int = 4) -> str:
    return f'{" " * indent}<metadata key="{key}" value={quoteattr(str(value))}/>\n'


def slice_info(summary: dict, names: list[str], settings: Settings) -> str:
    used_m = summary["filament_mm"] / 1000
    maps = " ".join([str(settings.filament_map)] * settings.filament_count)
    out = ['<?xml version="1.0" encoding="UTF-8"?>\n<config>\n  <header>\n',
           '    <header_item key="X-BBL-Client-Type" value="slicer"/>\n',
           f'    <header_item key="X-BBL-Client-Version" value="{CLIENT_VERSION}"/>\n  </header>\n  <plate>\n',
           meta("index", 1), meta("extruder_type", "0,0"), meta("nozzle_volume_type", "0,0"),
           meta("printer_model_id", PRINTER_MODEL_ID), meta("nozzle_diameters", "0.4,0.4"),
           meta("timelapse_type", 0), meta("prediction", int(summary["time"])),
           meta("weight", f"{summary['grams']:.2f}"), meta("pause_count", 0),
           meta("first_layer_time", int(summary.get("first_layer_time", 0))),
           meta("outside", "false"), meta("support_used", "false"), meta("label_object_enabled", "false"),
           meta("support_material_on_wipe_tower", "false"), meta("enable_filament_dynamic_map", "false"),
           meta("has_filament_switcher", "false"), meta("multi_nozzle_diameter_mode", "0"),
           meta("filament_maps", maps)]
    for k, name in enumerate(names):
        out.append(f'    <object identify_id="{FIRST_IDENTIFY_ID + k}" name={quoteattr(name)} skipped="false" />\n')
    out.append(f'    <filament id="{settings.filament_index + 1}" tray_info_idx="{TRAY_INFO_IDX}" type="PLA" '
               f'color="{settings.filament_color}" used_m="{used_m:.2f}" used_g="{summary["grams"]:.2f}" '
               f'group_id="{settings.filament_map % 2}" nozzle_diameter="0.40" volume_type="Standard" '
               'used_for_object="true" used_for_support="false" directly_used="true" '
               'total_load_time="0" total_unload_time="0"/>\n')
    out.append(f'    <nozzle id="{settings.filament_map % 2}" extruder_id="{settings.filament_map}" '
               'nozzle_diameter="0.4" volume_type="Standard"/>\n')
    out.append('  </plate>\n</config>\n')
    return "".join(out)


def model_settings(names: list[str], settings: Settings) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8"?>\n<config>\n']
    for k, name in enumerate(names, start=1):
        out.append(f'  <object id="{k}">\n' + meta("name", name) + meta("extruder", settings.filament_index + 1)
                   + f'    <part id="{k}" subtype="normal_part">\n' + meta("name", name, 6)
                   + meta("extruder", settings.filament_index + 1, 6) + '    </part>\n  </object>\n')
    out.append('  <plate>\n' + meta("plater_id", 1) + meta("plater_name", "") + meta("locked", "false")
               + meta("filament_map_mode", "Manual")
               + meta("filament_maps", " ".join([str(settings.filament_map)] * settings.filament_count))
               + meta("gcode_file", "Metadata/plate_1.gcode") + meta("thumbnail_file", "Metadata/plate_1.png")
               + meta("thumbnail_no_light_file", "Metadata/plate_no_light_1.png")
               + meta("pattern_bbox_file", "Metadata/plate_1.json"))
    for k in range(len(names)):
        out.append('    <model_instance>\n' + meta("object_id", k + 1, 6) + meta("instance_id", 0, 6)
                   + meta("identify_id", FIRST_IDENTIFY_ID + k, 6) + '    </model_instance>\n')
    out.append('  </plate>\n</config>\n')
    return "".join(out)


def plate_json(meshes: list[trimesh.Trimesh], names: list[str], settings: Settings) -> str:
    objects = []
    for k, (mesh, name) in enumerate(zip(meshes, names)):
        lo, hi = mesh.bounds
        objects.append({"area": round(float((hi[0] - lo[0]) * (hi[1] - lo[1])), 3),
                        "bbox": [round(float(v), 3) for v in (lo[0], lo[1], hi[0], hi[1])],
                        "id": FIRST_IDENTIFY_ID + k, "layer_height": settings.layer_height, "name": name})
    lows = [m.bounds[0] for m in meshes]
    highs = [m.bounds[1] for m in meshes]
    bbox_all = [min(low[0] for low in lows), min(low[1] for low in lows),
                max(high[0] for high in highs), max(high[1] for high in highs)]
    return json.dumps({"bbox_all": [round(float(v), 3) for v in bbox_all], "bbox_objects": objects,
                       "bed_type": "textured_plate", "filament_colors": [settings.filament_color],
                       "filament_ids": [settings.filament_index], "first_extruder": settings.filament_index,
                       "is_seq_print": False, "nozzle_diameter": settings.nozzle_diameter, "version": 2})


def project_settings(settings: Settings, config_values: dict) -> str:
    n = settings.filament_count
    values = {key: str(value) for key, value in config_values.items()}
    values.update({
        "printer_model": "Bambu Lab H2D", "printer_variant": "0.4", "printer_settings_id": "Bambu Lab H2D 0.4 nozzle",
        "nozzle_diameter": ["0.4", "0.4"], "filament_type": ["PLA"] * n,
        "filament_settings_id": ["Bambu PLA Matte @BBL H2D"] * n, "filament_ids": [TRAY_INFO_IDX] * n,
        "filament_vendor": ["Bambu Lab"] * n, "filament_colour": [settings.filament_color] * n,
        "filament_map": [str(settings.filament_map)] * n, "filament_map_mode": "Manual",
        "nozzle_temperature": [str(settings.nozzle_temp)] * n,
        "nozzle_temperature_initial_layer": [str(settings.nozzle_temp)] * n,
        "textured_plate_temp": [str(settings.bed_temp)] * n,
        "textured_plate_temp_initial_layer": [str(settings.bed_temp)] * n,
        "curr_bed_type": settings.bed_type, "layer_height": str(settings.layer_height),
        "initial_layer_print_height": str(settings.first_layer_height),
    })
    return json.dumps(values, indent=4)
