"""Footprint check: union of planned extrusion lines (buffered by half width) vs the model cross-section.

Usage: coverage.py <input.step> [layer,layer,...]
Reports per layer how much of the slice is covered by extrusion and how much extrusion spills outside it.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import numpy as np
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import Settings  # noqa: E402
from main import merged_layers, orient_all, group_solids  # noqa: E402
from geometry import load_step, arrange  # noqa: E402
from regions import build_layer  # noqa: E402
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from paths import Path as ExtrusionPath

DEFAULT_LAYERS = "0,4,8,12,14,20,40,60,84,100,120,140,156,171,180,186"


def footprint(path: ExtrusionPath) -> shapely.Geometry:
    points = np.vstack([path.points, path.points[:1]]) if path.closed else path.points
    widths = path.widths if path.widths is not None else np.full(len(points) - 1, path.width)
    pieces = [shapely.LineString(points[k:k + 2]).buffer(w / 2, cap_style="flat")
              for k, w in enumerate(widths[:len(points) - 1]) if np.any(points[k] != points[k + 1])]
    return shapely.union_all(pieces)


def main(step: str, which: str) -> None:
    settings = Settings()
    placed = arrange(orient_all(group_solids(load_step(step), settings)), settings.bed_center, settings.object_gap)
    layers = merged_layers(placed, settings)
    print(f"{'layer':>5} {'z':>6} {'slice mm2':>10} {'covered':>8} {'spill':>7}")
    for index in (int(v) for v in which.split(",")):
        region = layers[index].region
        paths = [p for island in build_layer(layers, index, settings)
                 for p in (*island.walls_inner, *island.walls_outer, *island.fills)]
        printed = shapely.union_all([footprint(p) for p in paths])
        covered = printed.intersection(region).area / region.area
        spill = printed.difference(region).area / region.area
        print(f"{index:5d} {layers[index].z:6.2f} {region.area:10.1f} {covered:8.1%} {spill:7.1%}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else DEFAULT_LAYERS)
