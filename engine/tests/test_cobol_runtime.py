"""Tests for the runtime that translated programs use.

Expected values marked "GnuCOBOL" were measured with GnuCOBOL 3.1.2 in the
gnucobol sandbox; the others come from the sample expected outputs.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import pytest

from engine.cobol.data_division import read_program
from engine.cobol.datatypes import Category, SignPosition, parse_pic
from engine.runtime import cobol_runtime as rt

D = Decimal


# --- store -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "spec", "rounded", "expected"),
    [
        (D("1242.4375"), "9(6)V99", True, D("1242.44")),
        (D("416.245"), "9(6)V99", True, D("416.25")),  # half up, not banker's
        (D("361.725"), "9(6)V99", True, D("361.73")),
        (D("16.558575"), "9(5)V99", False, D("16.55")),  # truncated, not rounded
        (D("173.745"), "S9(7)V99", True, D("173.75")),
        (D("-0.125"), "S9V99", True, D("-0.13")),  # half away from zero
        (D("-0.125"), "S9V99", False, D("-0.12")),  # truncation toward zero
        (12345, "9(3)V99", False, D("345.00")),  # GnuCOBOL: high-order digits dropped
        (D("-25.98"), "9(5)V99", False, D("25.98")),  # unsigned keeps the absolute value
        (D("-0.001"), "S9V99", False, D("0.00")),  # no negative zero
        ("7", "99", False, D("7")),
    ],
)
def test_store(value: Decimal | int | str, spec: str, rounded: bool, expected: Decimal) -> None:
    result = rt.store(value, spec, rounded=rounded)
    assert result == expected
    assert not result.is_signed() or result != 0


def test_store_rejects_float_and_non_numeric_pics() -> None:
    with pytest.raises(TypeError, match="float"):
        rt.store(1.5, "9V9")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="numeric PIC"):
        rt.store(1, "X(3)")


# --- text / same -------------------------------------------------------------


def test_text_pads_and_cuts() -> None:
    assert rt.text("AB", "X(5)") == "AB   "
    assert rt.text("ABCDEFG", "X(3)") == "ABC"
    assert rt.text("TAX 8.25%", 10) == "TAX 8.25% "


def test_same_pads_the_shorter_side() -> None:
    assert rt.same("END" + " " * 17, "END")
    assert not rt.same("ENDERS", "END")


# --- edit --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "mask", "expected"),
    [
        (D("855.00"), "ZZZ,ZZ9.99", "    855.00"),
        (D("1242.44"), "ZZZ,ZZ9.99", "  1,242.44"),
        (D("0"), "ZZZ,ZZ9.99", "      0.00"),
        (D("2513.69"), "Z,ZZZ,ZZ9.99", "    2,513.69"),
        (D("38.00"), "ZZ9.99", " 38.00"),
        (4, "ZZZ9", "   4"),
        (D("5"), "-ZZ9", "   5"),
        (D("-2"), "-ZZ9", "-  2"),
        (D("-25.98"), "-ZZZ,ZZ9.99", "-     25.98"),
        (D("-25.98"), "ZZZ,ZZ9.99", "     25.98"),  # no sign symbol: sign is lost
        (5, "Z9", " 5"),
        (10, "Z9", "10"),
        (D("0"), "ZZZ.ZZ", "      "),  # GnuCOBOL
        (D("0.05"), "ZZZ.ZZ", "   .05"),  # GnuCOBOL
        (D("-12.3"), "ZZ9.99-", " 12.30-"),  # GnuCOBOL
        (7, "$ZZ9", "$  7"),  # GnuCOBOL
        (7, "+ZZ9", "+  7"),  # GnuCOBOL
        (D("-0.001"), "+ZZ9", "+  0"),  # GnuCOBOL: truncated to zero, so positive
        (D("1234567.891"), "ZZZ,ZZ9.99", "234,567.89"),  # high-order digits dropped
    ],
)
def test_edit(value: Decimal | int, mask: str, expected: str) -> None:
    assert rt.edit(value, mask) == expected
    assert len(rt.edit(value, mask)) == len(expected)


def test_edit_needs_an_edited_mask() -> None:
    with pytest.raises(ValueError, match="edited PIC"):
        rt.edit(1, "9(3)")


# --- raw / show (GnuCOBOL) ---------------------------------------------------


@pytest.mark.parametrize(
    ("value", "spec", "expected"),
    [
        (D("1.5"), "9(3)V99", "00150"),
        (D("-1.5"), "S9(3)V99", "0015p"),
        (D("1.5"), "S9(3)V99", "00150"),
        (-12, "S9(3) LEADING SEPARATE", "-012"),
        (12, "S9(3) TRAILING SEPARATE", "012+"),
        (-12, "S9(3) LEADING", "p12"),  # "012" with the first digit overpunched
        (1, "99", "01"),
        ("AB", "X(4)", "AB  "),
    ],
)
def test_raw(value: Decimal | int | str, spec: str, expected: str) -> None:
    assert rt.raw(value, spec) == expected


@pytest.mark.parametrize(
    ("value", "spec", "expected"),
    [
        (D("1.5"), "9(3)V99", "001.50"),
        (D("-1.5"), "S9(3)V99", "-001.50"),
        (D("1.5"), "S9(3)V99", "+001.50"),
        (7, "99", "07"),
        (-12, "S9(3) LEADING SEPARATE", "-012"),
        (12, "S9(3) TRAILING SEPARATE", "012+"),
    ],
)
def test_show(value: Decimal | int, spec: str, expected: str) -> None:
    assert rt.show(value, spec) == expected


# --- accept / unpack / display -----------------------------------------------


def test_accept_pads_and_returns_spaces_at_end_of_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("AB\r\n"))
    assert rt.accept(5) == "AB   "
    assert rt.accept(5) == "     "  # GnuCOBOL


def test_unpack_payroll_record() -> None:
    line = "BOB MARTINEZ        0455002575"
    assert rt.unpack(line, "X(20)", "9(3)V99", "9(3)V99") == [
        "BOB MARTINEZ        ",
        D("45.50"),
        D("25.75"),
    ]


def test_unpack_end_line_gives_zero_for_numeric_fields() -> None:
    name, hours, rate = rt.unpack("END", "X(20)", "9(3)V99", "9(3)V99")
    assert rt.same(str(name), "END")
    assert (hours, rate) == (D("0"), D("0"))


def test_unpack_leading_separate_sign() -> None:
    assert rt.unpack("WID001-0020001299", "X(6)", "S9(3) LEADING SEPARATE", "9(5)V99") == [
        "WID001",
        D("-2"),
        D("12.99"),
    ]


def test_unpack_overpunched_sign_round_trips() -> None:
    assert rt.unpack(rt.raw(D("-1.5"), "S9(3)V99"), "S9(3)V99") == [D("-1.50")]


def test_unpack_keeps_bad_numeric_data_until_it_is_used() -> None:
    record, balance = rt.unpack("END", "X(3)", "9(7)V99")[0], rt.unpack("END", "9(7)V99")[0]
    assert record == "END"
    assert isinstance(balance, rt.InvalidNumeric)
    assert "END" in repr(balance)


@pytest.mark.parametrize(
    "use",
    [
        lambda x: x + 1,
        lambda x: 1 + x,
        lambda x: x * 2,
        lambda x: x > 40,
        lambda x: x == 0,
        lambda x: -x,
        lambda x: bool(x),
        lambda x: f"{x}",
        lambda x: rt.store(x, "9(5)"),
        lambda x: rt.edit(x, "ZZ9"),
    ],
)
def test_using_invalid_numeric_data_fails_loudly(use: Callable[[object], object]) -> None:
    (bad,) = rt.unpack("12A45", "9(5)")
    with pytest.raises(ValueError, match=r"invalid numeric data '12A45' for PIC '9\(5\)' was used"):
        use(bad)


def test_display(capsys: pytest.CaptureFixture[str]) -> None:
    rt.display("A", "  ", rt.edit(7, "ZZ9"))
    assert capsys.readouterr().out == "A    7\n"


# --- PIC parsing agrees with the type-mapping rules --------------------------

PICS = [
    "X(20)",
    "A(3)",
    "9(3)V99",
    "S9(7)V99",
    "99",
    "ZZZ,ZZ9.99",
    "-ZZ9",
    "Z,ZZZ,ZZ9.99",
    "-Z,ZZZ,ZZ9.99",
    "$ZZ9",
    "ZZ9.99-",
]


@pytest.mark.parametrize("spec", PICS)
def test_runtime_pic_agrees_with_datatypes(spec: str) -> None:
    rules = parse_pic(spec)
    runtime = rt.pic(spec)
    assert runtime.size == rules.size
    assert runtime.scale == rules.scale
    assert runtime.digits == (rules.digits if rules.category is not Category.ALPHANUMERIC else 0)
    assert runtime.signed == rules.signed


@pytest.mark.parametrize("sample", ["01-payroll", "02-savings", "03-invoice"])
def test_runtime_accepts_every_spec_the_type_table_shows(sample: str) -> None:
    source = (Path(__file__).resolve().parents[2] / "samples" / sample / "program.cbl").read_text()
    stack = list(read_program(source))
    while stack:
        item = stack.pop()
        stack.extend(item.children)
        if item.pic is not None:
            assert rt.pic(item.pic.runtime_spec).size == item.pic.size, item.name


def test_runtime_sign_clause_agrees_with_datatypes() -> None:
    rules = parse_pic("S9(3)", sign=SignPosition.LEADING_SEPARATE)
    assert rt.pic("S9(3) LEADING SEPARATE").size == rules.size == 4


@pytest.mark.parametrize("spec", ["", "9(3) LEADING SEPARATE", "X(3) LEADING", "ZZ9CR", "S9V9V9"])
def test_runtime_rejects_bad_pics(spec: str) -> None:
    with pytest.raises(ValueError):
        rt.pic(spec)
