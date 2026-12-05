"""Print settings: Bambu H2D 0.4 nozzle, Bambu PLA Matte, tuned for overhang/bridge quality."""
from dataclasses import dataclass, field
import math

FILAMENT_DIAMETER = 1.75
FILAMENT_AREA = math.pi * (FILAMENT_DIAMETER / 2) ** 2


@dataclass(frozen=True)
class Speeds:
    """mm/s. Values from '0.16mm Balanced Quality @BBL H2D'; bridges use the PLA filament cap."""
    first_layer: float = 50
    first_layer_infill: float = 105
    outer_wall: float = 60
    inner_wall: float = 150
    sparse_infill: float = 180
    solid_infill: float = 180
    top_surface: float = 150
    gap_fill: float = 50
    bridge: float = 25
    travel: float = 500
    first_layer_travel: float = 250
    # Overhang slowdown by unsupported fraction of the line width (quartiles), 0 = no slowdown.
    # Matches the user's H2D project for this design (overhang_1_4..4_4 = 0/30/10/10).
    overhang_quartiles: tuple = (0, 30, 10, 10)
    min_print: float = 20


@dataclass(frozen=True)
class Accelerations:
    """mm/s^2."""
    default: int = 4000
    outer_wall: int = 2000
    top_surface: int = 2000
    first_layer: int = 500
    travel: int = 9000
    first_layer_travel: int = 6000


@dataclass(frozen=True)
class Widths:
    outer_wall: float = 0.42
    inner_wall: float = 0.60     # 0.42 + 2 x 0.6 per side spans the 3.23 mm Voronoi ribs exactly
    sparse_infill: float = 0.45
    solid_infill: float = 0.42
    top_surface: float = 0.42
    first_layer: float = 0.50
    bridge: float = 0.42


@dataclass(frozen=True)
class Settings:
    layer_height: float = 0.16
    first_layer_height: float = 0.20
    wall_loops: int = 3
    top_layers: int = 6
    bottom_layers: int = 4
    sparse_density: float = 0.15
    infill_wall_overlap: float = 0.15
    flow_ratio: float = 0.98
    bridge_flow: float = 1.0
    thick_bridges: bool = False      # user's project: thick_bridges = 0
    nozzle_diameter: float = 0.4
    nozzle_temp: int = 200
    bed_temp: int = 55
    retract_length: float = 0.4
    retract_speed: float = 30
    deretract_speed: float = 30
    retract_min_travel: float = 1.0
    wipe_distance: float = 1.0
    z_hop: float = 0.0               # user's H2D preset is 'no Z hop'; > 0 enables slope lift
    z_hop_min_travel: float = 2.0
    fan_min: int = 60
    fan_max: int = 80
    fan_overhang: int = 100
    aux_fan: int = 75
    chamber_fan_pwm: int = 150
    fan_cooling_layer_time: float = 100
    slow_down_layer_time: float = 4
    overhang_fan_threshold: float = 0.5
    filament_density: float = 1.32
    filament_max_volumetric: float = 25
    filament_index: int = 2          # 0-based project filament -> AMS slot 3 by default mapping
    filament_count: int = 3
    filament_map: int = 1            # 1 = left extruder, 2 = right extruder
    filament_color: str = "#FFFFFF"
    bed_type: str = "Textured PEI Plate"
    bed_center: tuple = (162.5, 160.0)  # centre of the left nozzle's reachable area (x 0..325)
    object_gap: float = 10.0
    speeds: Speeds = field(default_factory=Speeds)
    accel: Accelerations = field(default_factory=Accelerations)
    widths: Widths = field(default_factory=Widths)


def line_area(width: float, height: float) -> float:
    """Cross-section of a squashed extrusion (rectangle with semicircular ends)."""
    return height * (width - height * (1 - math.pi / 4))


def line_spacing(width: float, height: float) -> float:
    return width - height * (1 - math.pi / 4)


def bridge_area(width: float) -> float:
    return math.pi * (width / 2) ** 2
