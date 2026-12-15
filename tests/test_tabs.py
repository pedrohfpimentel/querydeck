from decimal import Decimal

from querydeck.tabs import CELL_MAX_CHARS, render_cell


def test_numbers_are_right_aligned_including_decimal() -> None:
    for value in (42, 3.5, Decimal("1234.56")):
        cell = render_cell(value)
        assert cell.plain == str(value)
        assert cell.justify == "right"


def test_bool_and_null() -> None:
    assert render_cell(True).plain == "true"
    assert render_cell(None).plain == "NULL"


def test_long_text_is_cut_with_ellipsis() -> None:
    cell = render_cell("x" * 500)
    assert len(cell.plain) == CELL_MAX_CHARS
    assert cell.plain.endswith("…")


def test_short_text_and_newlines() -> None:
    assert render_cell("abc").plain == "abc"
    assert render_cell("a\nb").plain == "a ↵ b"
    exact = "y" * CELL_MAX_CHARS
    assert render_cell(exact).plain == exact
