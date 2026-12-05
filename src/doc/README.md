# STEP → Bambu H2D slicer

A small, self-contained slicer that turns a STEP file directly into a Bambu Lab H2D
`.gcode.3mf` (plus a plain `.gcode`). No slicer application is used at runtime; the H2D
start/end/layer-change G-code templates were copied from Bambu Studio's bundled printer
profile (`profiles/`) and are evaluated by `template.py`.

Target: **H2D, 0.4 mm nozzles, left nozzle, AMS slot 3 (project filament 3), Bambu PLA Matte
at 200 °C, Textured PEI plate at 55 °C**. Tuned for overhang/bridge quality with minimum travel.

## Setup

```sh
python3.11 -m venv .venv            # cadquery-ocp has no wheels for very new Pythons
.venv/bin/pip install -r requirements.txt pytest ruff
```

## Usage

```sh
.venv/bin/python main.py "../Voronoi 7.step" "../Voronoi 7"   # writes Voronoi 7.gcode and Voronoi 7.gcode.3mf
.venv/bin/python tools/validate.py "../Voronoi 7.gcode.3mf"   # static checks, exit 1 on failure
.venv/bin/python -m pytest                                    # unit + end-to-end tests
```

Diagnostics:

| Tool | What it shows |
|------|---------------|
| `tools/validate.py` | MD5, filament/nozzle/temperature codes, bounds, Z order, retraction balance, max flow/speed |
| `tools/fillcheck.py` | extruded vs sliced volume per layer (over/under-fill) |
| `tools/coverage.py` | extrusion footprint coverage and spill vs the model cross-section |
| `tools/overhangs.py` | wall length per overhang band, longest mid-air wall runs |
| `tools/stats.py` | strokes, segments, travel per layer |
| `tools/preview.py` | PNG render of layers, coloured by feature; slowed overhang walls highlighted |

## Pipeline

1. `geometry.py` – read STEP with OpenCascade, tessellate (0.005 mm deflection). Faces OCC fails to mesh
   (spherical rib nodes in Fusion exports) are rebuilt by `meshfix.py` on the exact sphere.
   Each solid gets the orientation with the least >45° overhang; touching solids stay together.
2. `layers.py` – 0.20 mm first layer, then 0.16 mm; even-odd slicing of the mesh.
3. `walls.py` – 3 walls (0.42 outer, 0.60 inner: spans a 3.2 mm rib exactly). Segments narrow where the
   opposite side of a thin rib is closer than a line, instead of overlapping. Every segment carries its
   unsupported fraction relative to the layer below.
4. `regions.py`, `infill.py`, `medial.py` – bridge / top / bottom / solid / sparse classification; narrow
   networks get concentric loops + variable-width centre lines; bridges cross the shortest span.
5. `planner.py` – nearest-neighbour island order; islands with many holes are processed cell by cell
   (inner walls → outer wall → bridges → fill), seams at the nearest point that is not on an overhang.
6. `writer.py`, `emit.py` – retraction with wipe only when leaving the island; no Z hop (user's preset);
   overhang slowdown 0/30/10/10 mm/s by quartile; part fan 100 % on layers with ≥50 % overhangs or bridges.
7. `package.py`, `metadata.py` – Bambu `.gcode.3mf` (plate_1.gcode, uppercase MD5, slice_info, thumbnails).

## Known limitations

- No support generation, brim, or object labels (no "skip object" on the printer).
- Time estimate uses a simple trapezoid motion model; the printer's own estimate will differ.
- Machine start G-code is the H2D template rendered for this single-filament, left-nozzle job only.
