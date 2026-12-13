"""Tests for the Python runtime that translated programs use.

The value cases come from runtime_vectors.json, which the PHP runtime is
checked against too (test_runtime_php.py). Entries noted "GnuCOBOL" there were
measured with GnuCOBOL 3.1.2 in the gnucobol sandbox.
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from engine.cobol.data_division import read_program
from engine.cobol.datatypes import Category, SignPosition, parse_pic
from engine.pipeline import sample_text
from engine.runtime import cobol_runtime as rt

D = Decimal
VECTORS: dict[str, Any] = json.loads(
    (Path(__file__).parent / "runtime_vectors.json").read_text(encoding="utf-8")
)

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
ALL_SAMPLES = sorted(p.name for p in SAMPLES.iterdir() if (p / "program.cbl").is_file())


def ids(cases: list[list[Any]]) -> list[str]:
    return [" ".join(str(part) for part in case[:3]) for case in cases]


# --- shared vectors ------------------------------------------------------------


@pytest.mark.parametrize("case", VECTORS["store"], ids=ids(VECTORS["store"]))
def test_store(case: list[Any]) -> None:
    value, spec, rounded, expected, _note = case
    result = rt.store(D(value), spec, rounded=rounded)
    assert result == D(expected)
    assert result.as_tuple().exponent == D(expected).as_tuple().exponent  # same decimals
    assert not (result.is_signed() and result == 0)  # no negative zero


@pytest.mark.parametrize("case", VECTORS["edit"], ids=ids(VECTORS["edit"]))
def test_edit(case: list[Any]) -> None:
    value, mask, expected, _note = case
    assert rt.edit(D(value), mask) == expected


@pytest.mark.parametrize("case", VECTORS["raw"], ids=ids(VECTORS["raw"]))
def test_raw(case: list[Any]) -> None:
    value, spec, expected, _note = case
    argument = value if spec.startswith("X") else D(value)
    assert rt.raw(argument, spec) == expected


@pytest.mark.parametrize("case", VECTORS["show"], ids=ids(VECTORS["show"]))
def test_show(case: list[Any]) -> None:
    value, spec, expected, _note = case
    assert rt.show(D(value), spec) == expected


@pytest.mark.parametrize("case", VECTORS["text"], ids=ids(VECTORS["text"]))
def test_text(case: list[Any]) -> None:
    value, spec, expected = case
    assert rt.text(value, spec) == expected


@pytest.mark.parametrize("case", VECTORS["same"], ids=ids(VECTORS["same"]))
def test_same(case: list[Any]) -> None:
    left, right, expected = case
    assert rt.same(left, right) is expected


@pytest.mark.parametrize("case", VECTORS["unpack"], ids=ids(VECTORS["unpack"]))
def test_unpack(case: list[Any]) -> None:
    line, specs, expected = case
    values = rt.unpack(line, *specs)
    assert len(values) == len(expected)
    for value, want in zip(values, expected, strict=True):
        if isinstance(want, dict):
            assert isinstance(value, rt.InvalidNumeric)
            assert value.field == want["invalid"]
        elif isinstance(value, Decimal):
            assert value == D(want)
        else:
            assert value == want


def test_raw_keeps_the_characters_of_invalid_numeric_data() -> None:
    (bad,) = rt.unpack("12A45", "9(5)")
    assert rt.raw(bad, "9(5)") == "12A45"
    with pytest.raises(ValueError, match="was used"):
        rt.edit(bad, "ZZ9")  # type: ignore[arg-type]  # wrong on purpose


@pytest.mark.parametrize("spec", VECTORS["bad_pic"])
def test_runtime_rejects_bad_pics(spec: str) -> None:
    with pytest.raises(ValueError):
        rt.pic(spec)


# --- Python only ---------------------------------------------------------------


def test_store_rejects_float_and_non_numeric_pics() -> None:
    with pytest.raises(TypeError, match="float"):
        rt.store(1.5, "9V9")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="numeric PIC"):
        rt.store(1, "X(3)")


def test_edit_needs_an_edited_mask() -> None:
    with pytest.raises(ValueError, match="edited PIC"):
        rt.edit(1, "9(3)")


def test_edit_keeps_the_mask_width() -> None:
    for value, mask, expected, _note in VECTORS["edit"]:
        assert len(rt.edit(D(value), mask)) == len(expected) == len(mask)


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


def test_accept_pads_and_returns_spaces_at_end_of_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("AB\r\n"))
    assert rt.accept(5) == "AB   "
    assert rt.accept(5) == "     "  # GnuCOBOL


def test_display(capsys: pytest.CaptureFixture[str]) -> None:
    rt.display("A", "  ", rt.edit(7, "ZZ9"))
    assert capsys.readouterr().out == "A    7\n"


# --- PIC parsing agrees with the type-mapping rules ------------------------------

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


@pytest.mark.parametrize("sample", ALL_SAMPLES)
def test_runtime_accepts_every_spec_the_type_table_shows(sample: str) -> None:
    source = sample_text(SAMPLES / sample)
    stack = list(read_program(source))
    while stack:
        item = stack.pop()
        stack.extend(item.children)
        if item.pic is not None:
            spec = rt.pic(item.pic.runtime_spec)
            assert (spec.digits, spec.scale) == (item.pic.digits, item.pic.scale)
            # A COMP-3 field is kept by value: its runtime spec is the plain
            # PIC, so only a DISPLAY field has the same size in characters.
            if not item.pic.packed:
                assert spec.size == item.pic.size, item.name


def test_runtime_sign_clause_agrees_with_datatypes() -> None:
    rules = parse_pic("S9(3)", sign=SignPosition.LEADING_SEPARATE)
    assert rt.pic("S9(3) LEADING SEPARATE").size == rules.size == 4
