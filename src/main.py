"""STEP -> Bambu H2D .gcode.3mf. Usage: main.py <input.step> <output-stem>"""
from __future__ import annotations

import logging
import sys
import time
import numpy as np
import shapely
from config import Settings, FILAMENT_AREA
from geometry import load_step, best_orientation, arrange
from layers import slice_mesh, Layer, as_multipolygon
from regions import build_layer
from planner import plan_layer
from machine import MachineGcode
from writer import GcodeWriter, fmt
from emit import emit_layer
from document import header_block, config_block
from package import write_package
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import trimesh

logger = logging.getLogger("slicer")
TOUCH_DISTANCE = 0.05
PURGE_END = (290.0, -0.5)
FIRST_TRAVEL_CLEARANCE = 0.4   # travel from the purge line to the part above first-layer height


def touching(a: trimesh.Trimesh, b: trimesh.Trimesh, settings: Settings) -> bool:
    """True when two solids touch/overlap in their assembly position (checked on a few slices)."""
    gap = np.maximum(a.bounds[0] - b.bounds[1], b.bounds[0] - a.bounds[1])
    if np.any(gap > TOUCH_DISTANCE):
        return False
    probe = [layer.region for layer in slice_mesh(a, 0.2, 0.5)]
    other = [layer.region for layer in slice_mesh(b, 0.2, 0.5)]
    return any(not p.is_empty and not q.is_empty and p.distance(q) < TOUCH_DISTANCE for p, q in zip(probe, other))


def group_solids(meshes: list[trimesh.Trimesh], settings: Settings) -> list[trimesh.Trimesh]:
    groups = []
    for mesh in meshes:
        for group in groups:
            if any(touching(mesh, other, settings) for other in group):
                group.append(mesh)
                break
        else:
            groups.append([mesh])
    return [m[0] if len(m) == 1 else __import__("trimesh").util.concatenate(m) for m in groups]


def orient_all(meshes: list[trimesh.Trimesh]) -> list[trimesh.Trimesh]:
    oriented = []
    for mesh in meshes:
        rotation, cost, _ = best_orientation(mesh)
        moved = mesh.copy()
        moved.apply_transform(rotation)
        oriented.append(moved)
        logger.info("object %d: overhang area %.0f mm2, bed contact %.0f mm2, size %s", len(oriented),
                    cost[1], cost[2], np.round(moved.extents, 1).tolist())
    return oriented


def merged_layers(meshes: list[trimesh.Trimesh], settings: Settings) -> list[Layer]:
    per_object = [slice_mesh(m, settings.first_layer_height, settings.layer_height) for m in meshes]
    count = max(len(layers) for layers in per_object)
    reference = max(per_object, key=len)
    merged = []
    for i in range(count):
        regions = [layers[i].region for layers in per_object if i < len(layers)]
        merged.append(Layer(i, reference[i].z, reference[i].height, as_multipolygon(shapely.union_all(regions))))
    return merged


def plan_all(layers: list[Layer], settings: Settings) -> list[tuple]:
    plans, position = [], np.array(PURGE_END)
    for i in range(len(layers)):
        islands = build_layer(layers, i, settings)
        strokes, position = plan_layer(islands, position)
        plans.append((islands, strokes))
    return plans


def plan_stats(layers: list[Layer], plans: list[tuple]) -> dict:
    first = layers[0].region.bounds
    return {"max_z": layers[-1].z, "layer_count": len(layers),
            "first_layer_min": (round(first[0], 3), round(first[1], 3)),
            "first_layer_size": (round(first[2] - first[0], 3), round(first[3] - first[1], 3))}


def generate(layers: list[Layer], plans: list[tuple], settings: Settings) -> tuple[GcodeWriter, dict]:
    stats = plan_stats(layers, plans)
    machine = MachineGcode(settings, stats)
    writer = GcodeWriter(settings)
    writer.mark_progress(-1)
    writer.raw(machine.start())
    writer.raw("; MACHINE_START_GCODE_END\n; filament start gcode\n"
               f"M106 P3 S{settings.chamber_fan_pwm}\n"
               "G90\nG21\nM83 ; use relative distances for extrusion\nM981 S1 P20000 ;open spaghetti detector")
    writer.emit(f"G1 Z{fmt(layers[0].z + FIRST_TRAVEL_CLEARANCE)} F1800")
    writer.z = layers[0].z + FIRST_TRAVEL_CLEARANCE
    writer.retracted = 0.0
    for layer, (islands, strokes) in zip(layers, plans):
        emit_layer(writer, layer, strokes, islands, machine, layer.z, settings)
    writer.retract()
    writer.raw("M106 S0\nM106 P2 S0\nM981 S0 P20000 ; close spaghetti detector\n; filament end gcode \nM106 P3 S0")
    writer.raw(machine.end(layers[-1].z))
    return writer, stats


def first_layer_time(writer: GcodeWriter) -> float:
    marks = {layer: elapsed for _, elapsed, layer in writer.progress_marks}
    return marks.get(1, writer.elapsed) - marks.get(0, 0.0)


def main(step_path: str, out_stem: str) -> dict:
    started = time.time()
    settings = Settings()
    logger.info("loading %s", step_path)
    solids = load_step(step_path)
    logger.info("%d solid(s)", len(solids))
    objects = orient_all(group_solids(solids, settings))
    placed = arrange(objects, settings.bed_center, settings.object_gap)
    layers = merged_layers(placed, settings)
    logger.info("%d layers, sliced in %.1fs", len(layers), time.time() - started)
    plans = plan_all(layers, settings)
    writer, stats = generate(layers, plans, settings)
    body = writer.finalize()
    filament_mm = writer.extruded
    grams = filament_mm * FILAMENT_AREA / 1000 * settings.filament_density
    summary = {"time": writer.elapsed, "filament_mm": filament_mm, "grams": grams, "layers": len(layers),
               "max_z": stats["max_z"], "travel_mm": writer.travel_distance, "travel_s": writer.travel_time,
               "retractions": writer.retractions, "lifts": writer.lifts, "first_layer": stats,
               "first_layer_time": first_layer_time(writer)}
    gcode = "\n".join([header_block(summary, settings), config_block(settings), "; EXECUTABLE_BLOCK_START",
                       *body, "; EXECUTABLE_BLOCK_END", ""])
    write_package(out_stem, gcode, placed, summary, settings)
    logger.info("done in %.1fs: est. %.1f min, %.1f g, travel %.1f m / %.1f min, %d retractions, %d lifts",
                time.time() - started, writer.elapsed / 60, grams, writer.travel_distance / 1000,
                writer.travel_time / 60, writer.retractions, writer.lifts)
    for role, seconds in sorted(writer.role_time.items(), key=lambda item: -item[1]):
        logger.info("  %-24s %6.1f min", role, seconds / 60)
    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    main(sys.argv[1], sys.argv[2])
