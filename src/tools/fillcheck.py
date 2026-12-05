"""Compare extruded volume per layer (from G-code E) with the sliced cross-section volume.

Usage: fillcheck.py <file.gcode> <input.step>
Prints the layers with the largest relative over/under-fill.
"""
import logging
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import Settings, FILAMENT_AREA  # noqa: E402
from main import merged_layers, orient_all, group_solids  # noqa: E402
from geometry import load_step, arrange  # noqa: E402

E_WORD = re.compile(r" E(-?[\d.]+)")


def extruded_per_layer(path: str) -> list:
    volumes, current = [], None
    for line in open(path):
        if line.startswith("; CHANGE_LAYER"):
            current = 0.0
            volumes.append(0.0)
        elif current is not None and line.startswith("G1 ") and " X" in line:
            match = E_WORD.search(line)
            if match and float(match.group(1)) > 0:
                volumes[-1] += float(match.group(1)) * FILAMENT_AREA
    return volumes


def main(gcode: str, step: str) -> None:
    settings = Settings()
    placed = arrange(orient_all(group_solids(load_step(step), settings)), settings.bed_center, settings.object_gap)
    layers = merged_layers(placed, settings)
    extruded = extruded_per_layer(gcode)
    rows = []
    for layer, volume in zip(layers, extruded):
        target = layer.region.area * layer.height
        ratio = volume / settings.flow_ratio / target if target else math.nan
        rows.append((layer.index, layer.z, target, volume / settings.flow_ratio, ratio))
    total_target = sum(r[2] for r in rows)
    total_done = sum(r[3] for r in rows)
    print(f"total: sliced {total_target:.0f} mm3, extruded (flow-corrected) {total_done:.0f} mm3, "
          f"ratio {total_done / total_target:.3f}")
    print("worst under-fill layers:")
    for row in sorted(rows, key=lambda r: r[4])[:8]:
        print(f"  layer {row[0]:3d} z={row[1]:6.2f} sliced {row[2]:7.1f} extruded {row[3]:7.1f} ratio {row[4]:.3f}")
    print("worst over-fill layers:")
    for row in sorted(rows, key=lambda r: -r[4])[:5]:
        print(f"  layer {row[0]:3d} z={row[1]:6.2f} sliced {row[2]:7.1f} extruded {row[3]:7.1f} ratio {row[4]:.3f}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    main(sys.argv[1], sys.argv[2])
