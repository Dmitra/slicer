"""Per-layer G-code statistics: extrusion length/segments/strokes per feature, travel count and length.

Usage: stats.py <file.gcode> [layer,layer,...]
"""
import math
import re
import sys
from collections import defaultdict

WORD = re.compile(r"([XYZEF])(-?[\d.]+)")


def collect(path: str) -> dict:
    layer, x, y, role, feed = -1, None, None, "", 0.0
    stats: dict = defaultdict(lambda: defaultdict(float))
    for line in open(path):
        if line.startswith("; CHANGE_LAYER"):
            layer += 1
            continue
        if line.startswith("; FEATURE:"):
            role = line.split(":", 1)[1].strip()
            stats[layer][f"{role} strokes"] += 1
            continue
        if not line.startswith("G1 ") or layer < 0:
            continue
        words = dict(WORD.findall(line))
        feed = float(words.get("F", feed))
        nx, ny = float(words.get("X", x or 0)), float(words.get("Y", y or 0))
        if x is not None and ("X" in words or "Y" in words):
            distance = math.hypot(nx - x, ny - y)
            if float(words.get("E", 0)) > 0:
                stats[layer][f"{role} mm"] += distance
                stats[layer][f"{role} segments"] += 1
            else:
                stats[layer]["travel mm"] += distance
                stats[layer]["travel moves"] += 1
        x, y = nx, ny
    return stats


def summarize(stats: dict) -> str:
    totals: dict = defaultdict(float)
    for layer in stats.values():
        for key, value in layer.items():
            totals[key] += value
    lines = [f"{key:32s} {value:12.0f}" for key, value in sorted(totals.items())]
    extrusion_mm = sum(v for k, v in totals.items() if k.endswith(" mm") and not k.startswith("travel"))
    segments = sum(v for k, v in totals.items() if k.endswith(" segments"))
    lines.append(f"{'mean extrusion segment mm':32s} {extrusion_mm / max(segments, 1):12.3f}")
    return "\n".join(lines)


if __name__ == "__main__":
    data = collect(sys.argv[1])
    print(summarize(data))
    for index in (int(v) for v in sys.argv[2].split(",")) if len(sys.argv) > 2 else []:
        print(f"layer {index}:", {k: round(v, 1) for k, v in sorted(data[index].items())})
