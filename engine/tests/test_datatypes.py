from __future__ import annotations

import pytest

from engine.cobol.datatypes import (
    Category,
    PictureError,
    SignPosition,
    UnsupportedConstructError,
    expand_picture,
    parse_pic,
)


@pytest.mark.parametrize(
    ("picture", "expanded"),
    [
        ("9(3)V99", "999V99"),
        ("x(4)", "XXXX"),
        ("S9(2)V9(3)", "S99V999"),
        ("ZZ,ZZ9.99", "ZZ,ZZ9.99"),
    ],
)
def test_expand_picture(picture: str, expanded: str) -> None:
    assert expand_picture(picture) == expanded


@pytest.mark.parametrize("picture", ["", "9(0)", "9(3", "X)"])
def test_expand_picture_rejects_malformed(picture: str) -> None:
    with pytest.raises(PictureError):
        expand_picture(picture)


def test_alphanumeric() -> None:
    pic = parse_pic("X(20)")
    assert pic.category is Category.ALPHANUMERIC
    assert pic.size == 20
    assert pic.python_type == "str"


def test_alphabetic() -> None:
    assert parse_pic("A(5)").category is Category.ALPHABETIC


def test_unsigned_decimal() -> None:
    pic = parse_pic("9(3)V99")
    assert pic.category is Category.NUMERIC
    assert (pic.digits, pic.scale, pic.integer_digits) == (5, 2, 3)
    assert pic.size == 5
    assert not pic.signed
    assert pic.sign is SignPosition.NONE
    assert pic.python_type == "Decimal"


def test_integer_is_decimal_too() -> None:
    pic = parse_pic("9(4)")
    assert pic.python_type == "Decimal"
    assert pic.scale == 0


def test_signed_defaults_to_trailing_overpunch() -> None:
    pic = parse_pic("S9(7)V99")
    assert pic.signed
    assert pic.sign is SignPosition.TRAILING
    assert pic.size == 9


def test_sign_leading_separate_adds_one_byte() -> None:
    pic = parse_pic("S9(3)", sign=SignPosition.LEADING_SEPARATE)
    assert pic.size == 4
    assert "'+' or '-' then" in pic.describe()


def test_sign_clause_needs_s() -> None:
    with pytest.raises(PictureError):
        parse_pic("9(3)", sign=SignPosition.LEADING_SEPARATE)


@pytest.mark.parametrize("picture", ["9S99", "SS99", "9V9V9", "S", "V"])
def test_invalid_numeric(picture: str) -> None:
    with pytest.raises(PictureError):
        parse_pic(picture)


def test_too_many_digits() -> None:
    with pytest.raises(PictureError):
        parse_pic("9(39)")


@pytest.mark.parametrize("usage", ["COMP", "BINARY", "COMP-5", "COMPUTATIONAL-1", "COMP-2"])
def test_binary_and_float_usages_are_unsupported(usage: str) -> None:
    with pytest.raises(UnsupportedConstructError, match="USAGE"):
        parse_pic("S9(5)V99", usage=usage)


@pytest.mark.parametrize("usage", ["COMP-3", "COMPUTATIONAL-3", "PACKED-DECIMAL"])
def test_packed_decimal_keeps_the_value_rules_of_its_pic(usage: str) -> None:
    packed = parse_pic("S9(5)V99", usage=usage)
    display = parse_pic("S9(5)V99")
    assert packed.packed and packed.usage == "COMP-3"
    assert packed.size == 4, "7 digits and a sign: 4 bytes"
    assert (packed.digits, packed.scale, packed.signed) == (7, 2, True)
    assert packed.runtime_spec == display.runtime_spec == "S9(5)V99"
    assert packed.python_type == "Decimal"
    assert "stored packed (COMP-3, 4 bytes)" in packed.describe()


@pytest.mark.parametrize(("picture", "size"), [("9", 1), ("9(4)", 3), ("S9(5)", 3), ("9(18)", 10)])
def test_packed_sizes(picture: str, size: int) -> None:
    assert parse_pic(picture, usage="COMP-3").size == size


def test_packed_needs_a_numeric_picture_and_no_sign_clause() -> None:
    with pytest.raises(PictureError, match="COMP-3 needs a numeric PICTURE"):
        parse_pic("X(4)", usage="COMP-3")
    with pytest.raises(PictureError, match="COMP-3 needs a numeric PICTURE"):
        parse_pic("ZZ9.99", usage="COMP-3")
    with pytest.raises(PictureError, match="SIGN clause on a COMP-3 item"):
        parse_pic("S9(3)", usage="COMP-3", sign=SignPosition.LEADING_SEPARATE)


def test_scaling_p_is_unsupported() -> None:
    with pytest.raises(UnsupportedConstructError, match="PICTURE symbol P"):
        parse_pic("99PPP")


@pytest.mark.parametrize(
    ("picture", "size", "digits", "scale", "signed"),
    [
        ("ZZZ,ZZ9.99", 10, 8, 2, False),
        ("-ZZ9", 4, 3, 0, True),
        ("ZZ9.99-", 7, 5, 2, True),
        ("$Z,ZZ9.99", 9, 6, 2, False),
        ("+$ZZ9", 5, 3, 0, True),
        ("Z9", 2, 2, 0, False),
    ],
)
def test_numeric_edited(picture: str, size: int, digits: int, scale: int, signed: bool) -> None:
    pic = parse_pic(picture)
    assert pic.category is Category.NUMERIC_EDITED
    assert (pic.size, pic.digits, pic.scale, pic.signed) == (size, digits, scale, signed)
    assert pic.python_type == "str"


@pytest.mark.parametrize(
    "picture",
    ["ZZ9.99CR", "ZZ9.99DB", "***9.99", "99B99", "99/99/99", "--,--9.99", "$$$9", "9ZZ"],
)
def test_unsupported_edited(picture: str) -> None:
    with pytest.raises(UnsupportedConstructError):
        parse_pic(picture)


@pytest.mark.parametrize("picture", ["Z-Z9", "Z9.9.9", "+ZZ9-", "Z$9"])
def test_invalid_edited(picture: str) -> None:
    with pytest.raises(PictureError):
        parse_pic(picture)


def test_unsupported_error_names_the_construct() -> None:
    with pytest.raises(UnsupportedConstructError) as info:
        parse_pic("S9(5)", usage="COMP")
    assert info.value.construct == "USAGE COMP"
    assert str(info.value).startswith("unsupported construct: USAGE COMP")
