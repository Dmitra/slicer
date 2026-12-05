"""Render selected layers of a G-code file to PNG (extrusions coloured by feature, travels in red)."""
import re
import sys
from PIL import Image, ImageDraw

COLORS = {"Outer wall": (255, 140, 0), "Inner wall": (230, 200, 40), "Overhang wall": (40, 40, 255),
          "Sparse infill": (160, 40, 40), "Internal solid infill": (160, 60, 200), "Top surface": (230, 60, 60),
          "Bottom surface": (90, 160, 90), "Bridge": (60, 120, 255), "Gap infill": (255, 255, 255)}
WORD = re.compile(r"([XYZEF])(-?[\d.]+)")


def parse_layers(path: str) -> list[list[tuple]]:
    layers, current, x, y, role, f = [], None, None, None, "", 0
    for line in open(path):
        if line.startswith("; CHANGE_LAYER"):
            current = []
            layers.append(current)
        elif line.startswith("; FEATURE:"):
            role = line.split(":", 1)[1].strip()
        elif line.startswith("G1 ") and current is not None:
            words = dict(WORD.findall(line))
            if "X" not in words and "Y" not in words:
                continue
            nx, ny = float(words.get("X", x if x is not None else 0)), float(words.get("Y", y if y is not None else 0))
            f = float(words.get("F", f))
            if x is not None and ("X" in words or "Y" in words):
                extruding = float(words.get("E", 0)) > 0
                current.append((x, y, nx, ny, role if extruding else "travel", f))
            x, y = nx, ny
    return layers


def render(moves: list[tuple], out: str, scale: float = 8, pad: float = 5) -> None:
    xs = [m[0] for m in moves] + [m[2] for m in moves]
    ys = [m[1] for m in moves] + [m[3] for m in moves]
    x0, y0 = min(xs) - pad, min(ys) - pad
    w, h = int((max(xs) + pad - x0) * scale), int((max(ys) + pad - y0) * scale)
    image = Image.new("RGB", (w, h), (20, 20, 20))
    draw = ImageDraw.Draw(image)
    tx = lambda x, y: ((x - x0) * scale, h - (y - y0) * scale)
    for a, b, c, d, role, f in moves:
        if role == "travel":
            draw.line([tx(a, b), tx(c, d)], fill=(255, 0, 0), width=1)
        else:
            color = COLORS.get(role, (200, 200, 200))
            if role in ("Outer wall", "Inner wall") and f <= 1800:
                color = (0, 220, 255) if f <= 600 else (0, 160, 120)
            draw.line([tx(a, b), tx(c, d)], fill=color, width=max(1, int(0.4 * scale)))
    image.save(out)


def crop(moves: list[tuple], box: list[float]) -> list[tuple]:
    x0, y0, x1, y1 = box
    inside = lambda x, y: x0 <= x <= x1 and y0 <= y <= y1
    return [m for m in moves if inside(m[0], m[1]) or inside(m[2], m[3])]


if __name__ == "__main__":
    layers = parse_layers(sys.argv[1])
    scale = float(sys.argv[4]) if len(sys.argv) > 4 else 8
    box = [float(v) for v in sys.argv[5].split(",")] if len(sys.argv) > 5 else None
    for index in sys.argv[3].split(","):
        moves = layers[int(index)]
        render(crop(moves, box) if box else moves, f"{sys.argv[2]}_L{index}.png", scale)
