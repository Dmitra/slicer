import logging

import pytest

from config import Settings, FILAMENT_AREA
import main as slicer_main
import make_test_step
import validate


@pytest.mark.integration
def test_synthetic_tray_slices_into_valid_h2d_package(tmp_path):
    # Arrange: open tray with round wall holes plus a separate hook
    step = tmp_path / "tray.step"
    make_test_step.main(str(step))
    logging.disable(logging.INFO)

    # Act
    summary = slicer_main.main(str(step), str(tmp_path / "tray"))
    report = validate.validate(str(tmp_path / "tray.gcode.3mf"))

    # Assert
    assert report.failures == []
    assert summary["layers"] == 187
    tray_and_hook_mm3 = 120 * 50 * 30 - 116 * 46 * 28   # shell before holes, upper bound
    extruded_mm3 = summary["filament_mm"] * FILAMENT_AREA / Settings().flow_ratio
    assert 0.6 * tray_and_hook_mm3 < extruded_mm3 < 1.05 * tray_and_hook_mm3
    assert summary["lifts"] == 0
