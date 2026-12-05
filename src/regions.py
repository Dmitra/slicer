"""Per-layer surface classification and island assembly (walls + infill + bridges + gap fill)."""
from __future__ import annotations

import shapely
from shapely.geometry import MultiPolygon
from config import line_spacing
from paths import Island, SPARSE, SOLID, TOP, BOTTOM, BRIDGE
from walls import make_walls, polygons_of
from infill import fill_paths, bridge_angle, gap_fill, concentric_paths
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from shapely.geometry.base import BaseGeometry
    from shapely.geometry import Polygon
    from config import Settings
    from layers import Layer
    from paths import Path

SUPPORT_MARGIN = 0.1
BRIDGE_ANCHOR = 1.2
MIN_BRIDGE_AREA = 0.3
SOLID_FROM_SPARSE_AREA = 15.0
SOLID_FROM_SPARSE_WIDTH = 3.0
SURFACE_MIN_AREA = 0.05
NARROW_WIDTH = 2.0
WIDE_AREA_FRACTION = 0.5


def intersect_layers(layers: list[Layer], indices: range) -> BaseGeometry:
    regions = [layers[i].region if 0 <= i < len(layers) else MultiPolygon() for i in indices]
    return shapely.intersection_all(regions) if regions else MultiPolygon()


def clean(geometry: BaseGeometry) -> BaseGeometry:
    return shapely.union_all([p for p in polygons_of(geometry) if p.area > SURFACE_MIN_AREA])


def mostly_narrow(polygon: Polygon, width: float) -> bool:
    """True when less than half of the area is wider than `width` (e.g. a network of thin ribs)."""
    wide = polygon.buffer(-width / 2).buffer(width / 2)
    return wide.area < WIDE_AREA_FRACTION * polygon.area


def narrow_or_small(polygon: Polygon) -> bool:
    return polygon.area < SOLID_FROM_SPARSE_AREA or mostly_narrow(polygon, SOLID_FROM_SPARSE_WIDTH)


def classify(infill_area: BaseGeometry, layers: list[Layer], i: int, settings: Settings) -> dict:
    """Split the layer's infill area into bridge / top / bottom / solid / sparse regions."""
    if i == 0:
        return {BOTTOM: infill_area}
    below = layers[i - 1].region
    above_one = layers[i + 1].region if i + 1 < len(layers) else MultiPolygon()
    unsupported = clean(infill_area.difference(below.buffer(SUPPORT_MARGIN)))
    bridge = MultiPolygon()
    if unsupported.area > MIN_BRIDGE_AREA:
        bridge = clean(unsupported.buffer(BRIDGE_ANCHOR).intersection(infill_area))
    rest = infill_area.difference(bridge)
    top_surface = clean(rest.difference(above_one))
    rest = rest.difference(top_surface)
    shell_above = intersect_layers(layers, range(i + 1, i + 1 + settings.top_layers))
    shell_below = intersect_layers(layers, range(i - settings.bottom_layers, i))
    solid = clean(rest.difference(shell_above.intersection(shell_below)))
    sparse = rest.difference(solid)
    promoted = [p for p in polygons_of(sparse) if narrow_or_small(p)]
    if promoted:
        solid = shapely.union_all([solid, *promoted])
        sparse = sparse.difference(shapely.union_all(promoted))
    return {BRIDGE: bridge, TOP: top_surface, SOLID: clean(solid), SPARSE: clean(sparse),
            "unsupported": unsupported}


def split_narrow(region: BaseGeometry) -> tuple[list[Polygon], BaseGeometry]:
    parts = polygons_of(region)
    narrow = [p for p in parts if mostly_narrow(p, NARROW_WIDTH)]
    wide = [p for p in parts if not mostly_narrow(p, NARROW_WIDTH)]
    return narrow, shapely.union_all(wide) if wide else MultiPolygon()


def region_paths(kind: str, region: BaseGeometry, layer: Layer, settings: Settings, first_layer: bool) -> list[Path]:
    if region.is_empty:
        return []
    narrow, wide = split_narrow(region)
    paths = []
    for part in narrow:
        role, width = (BOTTOM, settings.widths.first_layer) if first_layer else (
            (TOP, settings.widths.top_surface) if kind == TOP else (SOLID, settings.widths.solid_infill))
        paths.extend(concentric_paths(part, role, width, line_spacing(width, layer.height), layer.height))
    return paths + wide_paths(kind, wide, layer, settings, first_layer)


def wide_paths(kind: str, region: BaseGeometry, layer: Layer, settings: Settings, first_layer: bool) -> list[Path]:
    if region.is_empty:
        return []
    h, w = layer.height, settings.widths
    alternate = 45 if layer.index % 2 == 0 else 135
    if first_layer:
        return fill_paths(region, BOTTOM, w.first_layer, alternate, line_spacing(w.first_layer, h))
    if kind == SPARSE:
        return fill_paths(region, SPARSE, w.sparse_infill, alternate, w.sparse_infill / settings.sparse_density,
                          link_factor=1.6)
    if kind == TOP:
        return fill_paths(region, TOP, w.top_surface, alternate, line_spacing(w.top_surface, h))
    return fill_paths(region, SOLID, w.solid_infill, alternate, line_spacing(w.solid_infill, h))


def bridge_paths(classes: dict, layer: Layer, settings: Settings) -> list[Path]:
    paths = []
    unsupported = classes.get("unsupported", MultiPolygon())
    for part in polygons_of(classes.get(BRIDGE, MultiPolygon())):
        span = unsupported.intersection(part)
        angle = bridge_angle(span if not span.is_empty else part)
        width = settings.widths.bridge
        spacing = width if settings.thick_bridges else line_spacing(width, layer.height)
        paths.extend(fill_paths(part, BRIDGE, width, angle, spacing))
    return paths


def build_island(polygon: Polygon, layers: list[Layer], i: int, settings: Settings) -> Island:
    layer = layers[i]
    first_layer = i == 0
    support = layers[i - 1].region if i > 0 else None
    inner, outer, infill_area, covered = make_walls(polygon, settings, layer.height, first_layer, support)
    fills = []
    if not infill_area.is_empty:
        classes = classify(infill_area, layers, i, settings)
        fills.extend(bridge_paths(classes, layer, settings))
        for kind in (TOP, SOLID, SPARSE, BOTTOM):
            fills.extend(region_paths(kind, classes.get(kind, MultiPolygon()), layer, settings, first_layer))
    gaps = polygon.buffer(-0.05).difference(covered)
    fills.extend(gap_fill(gaps, layer.height))
    return Island(inner, outer, tuple(fills), polygon)


def build_layer(layers: list[Layer], i: int, settings: Settings) -> list[Island]:
    return [build_island(p, layers, i, settings) for p in layers[i].region.geoms]
