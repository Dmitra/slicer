import pytest

from template import render, format_value


@pytest.mark.unit
def test_substitutes_brackets_and_expressions():
    # Arrange
    variables = {"tool": 2, "temps": [220, 220, 200], "z": 0.68}

    # Act
    text = render("T[tool] M104 S{temps[tool]} Z{z + 0.4}", variables)

    # Assert
    assert text == "T2 M104 S200 Z1.08"


@pytest.mark.unit
def test_selects_elsif_branch_only():
    template = "{if x > 2}big{elsif x > 0}small{else}none{endif}"

    assert render(template, {"x": 1}) == "small"
    assert render(template, {"x": 5}) == "big"
    assert render(template, {"x": 0}) == "none"


@pytest.mark.unit
def test_nested_ternary_and_logical_operators():
    variables = {"first": [-1, 2], "other": [-1, -1], "on": True, "name": "PLA"}
    template = "L{(first[0] != -1 ? first[0] : (other[0] != -1 ? other[0] : 0))}" \
               "{if on && !(name == \"TPU\") || false} ok{endif}"

    assert render(template, variables) == "L0 ok"


@pytest.mark.unit
def test_multiline_condition_is_supported():
    template = "{if (a == 1)\n ||  (a == 2)}yes{endif}"

    assert render(template, {"a": 2}) == "yes"


@pytest.mark.unit
def test_nested_if_inside_inactive_branch_is_skipped():
    template = "{if false}{if missing_variable}x{endif}{else}y{endif}"

    assert render(template, {}) == "y"


@pytest.mark.unit
def test_float_formatting_drops_trailing_zeros():
    assert format_value(498.89830000) == "498.8983"
    assert format_value(2.0) == "2"
    assert format_value(-0.02) == "-0.02"


@pytest.mark.unit
def test_unbalanced_if_raises():
    with pytest.raises(ValueError):
        render("{if 1}open", {})
