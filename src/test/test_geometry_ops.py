import numpy as np
import pytest
import shapely
import trimesh

from config import Settings
from layers import slice_mesh
from meshfix import fill_holes
from motion import overhang_speed, segment_time
from walls import make_walls
from writer import split_exactly


@pytest.mark.unit
def test_split_exactly_sums_to_total():
    weights = np.array([0.31, 0.27, 0.42, 0.003])

    parts = split_exactly(0.4, weights)

    assert round(sum(parts), 5) == 0.4
    assert len(parts) == len(weights)


@pytest.mark.unit
def test_segment_time_matches_constant_speed_for_long_moves():
    # 100 mm at 100 mm/s, entering and leaving at full speed
    assert segment_time(100.0, 100.0, 5000.0, 100.0, 100.0) == pytest.approx(1.0)


@pytest.mark.unit
def test_overhang_bands_with_zero_cap_mean_no_slowdown():
    fractions = np.array([0.0, 0.2, 0.4, 0.6, 1.0])

    speeds = overhang_speed(fractions, 60.0, (0, 30, 10, 10))

    assert speeds.tolist() == [60.0, 60.0, 30.0, 10.0, 10.0]


@pytest.mark.unit
def test_slicing_box_with_hole_uses_even_odd_fill():
    box = trimesh.creation.box((20, 10, 4))
    hole = trimesh.creation.cylinder(radius=2, height=6)
    mesh = box.difference(hole) if trimesh.boolean._engines else None
    if mesh is None:
        pytest.skip("no boolean engine available")
    mesh.apply_translation([0, 0, 2])

    layers = slice_mesh(mesh, 0.2, 0.2)

    assert layers[5].region.area == pytest.approx(200 - np.pi * 4, rel=0.01)


@pytest.mark.unit
def test_slicing_box_area_and_layer_count():
    mesh = trimesh.creation.box((20, 10, 4))
    mesh.apply_translation([0, 0, 2])

    layers = slice_mesh(mesh, 0.2, 0.16)

    assert len(layers) == 25
    assert all(layer.region.area == pytest.approx(200, rel=1e-6) for layer in layers)


@pytest.mark.unit
def test_hole_in_sphere_is_closed_on_the_sphere():
    # Arrange: unit-ish sphere with a cap of faces removed
    sphere = trimesh.creation.icosphere(subdivisions=4, radius=1.616)
    keep = sphere.triangles_center[:, 2] < 1.2
    open_mesh = trimesh.Trimesh(sphere.vertices, sphere.faces[keep], process=True)
    assert not open_mesh.is_watertight

    # Act
    repaired, filled, left = fill_holes(open_mesh, [(np.zeros(3), 1.616)])
    repaired.merge_vertices()

    # Assert
    assert (filled, left) == (1, 0)
    assert repaired.is_watertight
    radii = np.linalg.norm(repaired.vertices, axis=1)
    assert np.allclose(radii, 1.616, atol=1e-6)
    assert repaired.volume == pytest.approx(sphere.volume, rel=0.01)


@pytest.mark.unit
def test_walls_narrow_instead_of_overlapping_on_thin_rib():
    # A 2.8 mm rib is a bit narrower than 3 loops per side (about 3.2 mm)
    settings = Settings()
    rib = shapely.box(0, 0, 40, 2.8)

    inner, outer, _, _ = make_walls(rib, settings, 0.16, False, None)

    innermost = [w for w in inner if w.widths is not None]
    assert innermost, "the innermost loop should be narrowed"
    assert min(w.widths.min() for w in innermost) < settings.widths.inner_wall
    assert all(w.widths is None for w in outer)


@pytest.mark.unit
def test_walls_keep_nominal_width_on_wide_region():
    settings = Settings()

    inner, outer, infill, _ = make_walls(shapely.box(0, 0, 30, 30), settings, 0.16, False, None)

    assert len(outer) == 1 and len(inner) == settings.wall_loops - 1
    assert all(w.widths is None for w in (*inner, *outer))
    assert infill.area > 500
