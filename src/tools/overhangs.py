"""Overhang/bridge report: wall length per unsupported band and longest mid-air wall spans.

Usage: overhangs.py <input.step>
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import Settings  # noqa: E402
from main import merged_layers, orient_all, group_solids  # noqa: E402
from geometry import load_step, arrange  # noqa: E402
from regions import build_layer  # noqa: E402
from paths import BRIDGE  # noqa: E402
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from paths import Path as ExtrusionPath

BANDS = ((0.10, 0.25), (0.25, 0.50), (0.50, 0.75), (0.75, 0.999), (0.999, 1.01))
FULL = 0.999


def segment_lengths(path: ExtrusionPath) -> np.ndarray:
    closed = np.vstack([path.points, path.points[:1]])
    return np.linalg.norm(np.diff(closed, axis=0), axis=1)


def longest_full_span(path: ExtrusionPath) -> float:
    """Longest run of consecutive fully unsupported segments (wrapping around the loop)."""
    lengths, full = segment_lengths(path), path.unsupported >= FULL
    if full.all():
        return float(lengths.sum())
    start = int(np.argmin(full))
    best = run = 0.0
    for k in range(len(full)):
        i = (start + k) % len(full)
        run = run + lengths[i] if full[i] else 0.0
        best = max(best, run)
    return best


def main(step: str) -> None:
    settings = Settings()
    placed = arrange(orient_all(group_solids(load_step(step), settings)), settings.bed_center, settings.object_gap)
    layers = merged_layers(placed, settings)
    band_totals, spans, bridge_mm = np.zeros(len(BANDS)), [], 0.0
    for i in range(1, len(layers)):
        for island in build_layer(layers, i, settings):
            for wall in (*island.walls_inner, *island.walls_outer):
                lengths = segment_lengths(wall)
                for b, (low, high) in enumerate(BANDS):
                    band_totals[b] += lengths[(wall.unsupported > low) & (wall.unsupported <= high)].sum()
                spans.append((longest_full_span(wall), i, wall.role))
            bridge_mm += sum(f.length() for f in island.fills if f.role == BRIDGE)
    for (low, high), total in zip(BANDS, band_totals):
        label = "100% (mid-air)" if low >= FULL else f"{int(low * 100)}-{int(high * 100 + 0.5)}%"
        print(f"wall length unsupported {label:15s} {total / 1000:7.2f} m")
    print(f"bridge infill total {bridge_mm:.0f} mm")
    spans.sort(reverse=True)
    print("longest mid-air wall runs:", [(round(s, 1), f"layer {i}", r) for s, i, r in spans[:8]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    main(sys.argv[1])
