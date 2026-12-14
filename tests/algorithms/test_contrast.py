"""Tests for algorithms/contrast.py: WCAG contrast ratios."""

import pytest

from tracker.algorithms.contrast import (
    AA_LARGE_TEXT,
    contrast_ratio,
    parse_hex,
    passes_aa,
    relative_luminance,
)

# ---------------- parse_hex ----------------


def test_parse_hex_reads_each_channel() -> None:
    assert parse_hex("#E6EAF0") == (230, 234, 240)


def test_parse_hex_ignores_case_and_spaces() -> None:
    assert parse_hex("  #e6eaf0 ") == (230, 234, 240)


@pytest.mark.parametrize("bad", ["E6EAF0", "#FFF", "#GGGGGG", "#E6EAF0FF", "", "red"])
def test_parse_hex_refuses_other_forms(bad: str) -> None:
    with pytest.raises(ValueError, match="RRGGBB"):
        parse_hex(bad)


# ---------------- relative_luminance ----------------


def test_black_is_zero_and_white_is_one() -> None:
    assert relative_luminance((0, 0, 0)) == 0
    assert relative_luminance((255, 255, 255)) == pytest.approx(1)


def test_green_looks_brighter_than_blue() -> None:
    """Same strength, different color: the eye sees green as much brighter."""
    assert relative_luminance((0, 255, 0)) > relative_luminance((0, 0, 255))


def test_mid_gray_is_not_half() -> None:
    """Gamma: #808080 is only about 22% of white's light, not 50%."""
    assert relative_luminance((128, 128, 128)) == pytest.approx(0.2158, abs=1e-3)


# ---------------- contrast_ratio ----------------


def test_black_on_white_is_21() -> None:
    assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21)


def test_same_color_is_1() -> None:
    assert contrast_ratio("#131B28", "#131B28") == pytest.approx(1)


def test_order_does_not_matter() -> None:
    assert contrast_ratio("#E6EAF0", "#131B28") == contrast_ratio("#131B28", "#E6EAF0")


def test_known_value_from_webaim() -> None:
    """#777777 on white is the classic "just fails" gray: 4.48:1 (WebAIM checker)."""
    assert contrast_ratio("#777777", "#FFFFFF") == pytest.approx(4.48, abs=0.01)


# ---------------- passes_aa ----------------


def test_passes_aa_for_normal_text() -> None:
    assert passes_aa("#767676", "#FFFFFF")  # 4.54: the lightest gray that passes
    assert not passes_aa("#777777", "#FFFFFF")  # 4.48: just fails


def test_large_text_needs_only_3() -> None:
    assert not passes_aa("#949494", "#FFFFFF")  # about 3.03
    assert passes_aa("#949494", "#FFFFFF", minimum=AA_LARGE_TEXT)
