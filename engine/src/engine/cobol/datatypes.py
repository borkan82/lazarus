"""Rule-based mapping of COBOL PICTURE clauses to Python types.

The LLM never decides types on its own: every elementary item goes through
:func:`parse_pic`, and the result is handed to the translator as a fixed
contract. The reference table is ``docs/type-mapping.md``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from enum import Enum

MAX_DIGITS = 38  # GnuCOBOL's limit for numeric items

SUPPORTED_USAGES = frozenset({"DISPLAY", "COMP-3"})

_USAGE_ALIASES = {
    "COMPUTATIONAL": "COMP",
    "COMPUTATIONAL-1": "COMP-1",
    "COMPUTATIONAL-2": "COMP-2",
    "COMPUTATIONAL-3": "COMP-3",
    "COMPUTATIONAL-4": "COMP-4",
    "COMPUTATIONAL-5": "COMP-5",
    "COMPUTATIONAL-X": "COMP-X",
    "PACKED-DECIMAL": "COMP-3",
}

_REPEAT = re.compile(r"(.)\((\d+)\)")
_NUMERIC_SYMBOLS = frozenset("S9V")
_ALPHA_SYMBOLS = frozenset("XA9")
_EDIT_SYMBOLS = frozenset("9Z,.+-$")
_UNSUPPORTED_EDIT = {
    "CR": "credit symbol CR",
    "DB": "debit symbol DB",
    "*": "check protection *",
    "B": "insertion character B",
    "0": "insertion character 0",
    "/": "insertion character /",
}


class UnsupportedConstructError(Exception):
    """The COBOL source uses a construct the engine does not support yet."""

    def __init__(self, construct: str, detail: str = "") -> None:
        self.construct = construct
        self.detail = detail
        message = f"unsupported construct: {construct}"
        if detail:
            message += f" ({detail})"
        super().__init__(message)


class PictureError(ValueError):
    """A PICTURE string or data description that is not valid COBOL."""


class Category(Enum):
    ALPHABETIC = "alphabetic"
    ALPHANUMERIC = "alphanumeric"
    NUMERIC = "numeric"
    NUMERIC_EDITED = "numeric-edited"


class SignPosition(Enum):
    NONE = "none"
    TRAILING = "trailing"  # overpunched into the last digit: the COBOL default
    LEADING = "leading"  # overpunched into the first digit
    LEADING_SEPARATE = "leading separate"
    TRAILING_SEPARATE = "trailing separate"

    @property
    def separate(self) -> bool:
        return self in (SignPosition.LEADING_SEPARATE, SignPosition.TRAILING_SEPARATE)


@dataclass(frozen=True)
class PicType:
    """The fixed type of one elementary COBOL item."""

    picture: str
    expanded: str
    category: Category
    size: int
    digits: int = 0
    scale: int = 0
    signed: bool = False
    sign: SignPosition = SignPosition.NONE
    usage: str = "DISPLAY"  # or COMP-3: packed decimal, two digits a byte, sign in the last

    @property
    def integer_digits(self) -> int:
        return self.digits - self.scale

    @property
    def packed(self) -> bool:
        return self.usage == "COMP-3"

    @property
    def runtime_spec(self) -> str:
        """The PIC string cobol_runtime expects, sign clause included when not the default."""
        if self.sign in (SignPosition.NONE, SignPosition.TRAILING):
            return self.picture
        return f"{self.picture} {self.sign.value.upper()}"

    @property
    def python_type(self) -> str:
        return "Decimal" if self.category is Category.NUMERIC else "str"

    def describe(self) -> str:
        """One line for the translation prompt: the type and how it behaves."""
        if self.category in (Category.ALPHANUMERIC, Category.ALPHABETIC):
            return (
                f"str, fixed length {self.size}: pad on the right with spaces, "
                "cut off on the right when longer"
            )
        if self.category is Category.NUMERIC:
            sign = "signed" if self.signed else "unsigned (stores the absolute value)"
            if self.packed:
                return (
                    f"Decimal, {sign}, {self.integer_digits} integer digit(s), "
                    f"{self.scale} decimal place(s); stored packed (COMP-3, {self.size} bytes):"
                    " only its value is used, never its bytes"
                )
            return (
                f"Decimal, {sign}, {self.integer_digits} integer digit(s), "
                f"{self.scale} decimal place(s); as text: {self._text_form()}"
            )
        return (
            f"str of exactly {self.size} chars: a number with {self.scale} decimal "
            f"place(s) formatted with edit mask '{self.expanded}'"
        )

    def _text_form(self) -> str:
        form = f"{self.digits} digits with an implied decimal point"
        match self.sign:
            case SignPosition.NONE:
                return form
            case SignPosition.LEADING_SEPARATE:
                return f"'+' or '-' then {form} ({self.size} chars)"
            case SignPosition.TRAILING_SEPARATE:
                return f"{form} then '+' or '-' ({self.size} chars)"
            case SignPosition.LEADING:
                return f"{form}, sign overpunched into the first digit"
            case SignPosition.TRAILING:
                return f"{form}, sign overpunched into the last digit"


def normalise_usage(usage: str) -> str:
    word = usage.strip().upper()
    return _USAGE_ALIASES.get(word, word)


def expand_picture(picture: str) -> str:
    """Expand repetition factors: ``9(3)V99`` becomes ``999V99``."""
    pic = picture.strip().upper()
    if not pic:
        raise PictureError("empty PICTURE string")

    def repeat(match: re.Match[str]) -> str:
        count = int(match.group(2))
        if count == 0:
            raise PictureError(f"repetition factor 0 in PICTURE {picture!r}")
        return match.group(1) * count

    expanded = _REPEAT.sub(repeat, pic)
    if "(" in expanded or ")" in expanded:
        raise PictureError(f"malformed repetition factor in PICTURE {picture!r}")
    return expanded


def parse_pic(
    picture: str,
    *,
    usage: str = "DISPLAY",
    sign: SignPosition | None = None,
) -> PicType:
    """Map one PICTURE clause, with its USAGE and SIGN clauses, to a :class:`PicType`."""
    usage_word = normalise_usage(usage)
    if usage_word not in SUPPORTED_USAGES:
        raise UnsupportedConstructError(
            f"USAGE {usage_word}", "only USAGE DISPLAY and COMP-3 are supported so far"
        )

    pic = picture.strip().upper()
    expanded = expand_picture(pic)
    if "P" in expanded:
        raise UnsupportedConstructError("PICTURE symbol P", "decimal scaling")

    symbols = set(expanded)
    if usage_word == "COMP-3":
        if not symbols <= _NUMERIC_SYMBOLS:
            raise PictureError(f"COMP-3 needs a numeric PICTURE (9, S, V): {picture!r}")
        if sign is not None:
            raise PictureError(f"SIGN clause on a COMP-3 item: {picture!r}")
        display = _numeric(pic, expanded, None)
        # Two digits a byte and a half-byte for the sign: GnuCOBOL's size, even
        # when the PIC has an even number of digits (one half-byte stays unused).
        return replace(display, size=display.digits // 2 + 1, usage="COMP-3")
    if symbols <= _NUMERIC_SYMBOLS:
        return _numeric(pic, expanded, sign)
    if sign is not None:
        raise PictureError(f"SIGN clause on non-numeric PICTURE {picture!r}")
    if symbols <= _ALPHA_SYMBOLS:
        category = Category.ALPHABETIC if symbols == {"A"} else Category.ALPHANUMERIC
        return PicType(pic, expanded, category, size=len(expanded))
    return _numeric_edited(pic, expanded)


def _numeric(pic: str, expanded: str, sign: SignPosition | None) -> PicType:
    s_count = expanded.count("S")
    if s_count > 1 or (s_count == 1 and not expanded.startswith("S")):
        raise PictureError(f"S must appear once, as the first symbol: {pic!r}")
    if expanded.count("V") > 1:
        raise PictureError(f"V may appear only once: {pic!r}")

    body = expanded.removeprefix("S")
    integer_part, _, fraction_part = body.partition("V")
    digits = len(integer_part) + len(fraction_part)
    if digits == 0:
        raise PictureError(f"numeric PICTURE without digits: {pic!r}")
    if digits > MAX_DIGITS:
        raise PictureError(f"more than {MAX_DIGITS} digits: {pic!r}")

    signed = s_count == 1
    if sign is not None and not signed:
        raise PictureError(f"SIGN clause needs S in the PICTURE: {pic!r}")
    position = (sign or SignPosition.TRAILING) if signed else SignPosition.NONE
    size = digits + (1 if position.separate else 0)
    return PicType(
        pic,
        expanded,
        Category.NUMERIC,
        size=size,
        digits=digits,
        scale=len(fraction_part),
        signed=signed,
        sign=position,
    )


def _numeric_edited(pic: str, expanded: str) -> PicType:
    for symbol, name in _UNSUPPORTED_EDIT.items():
        if symbol in expanded:
            raise UnsupportedConstructError(f"edited PICTURE {pic}", name)
    other = set(expanded) - _EDIT_SYMBOLS
    if other:
        raise UnsupportedConstructError(
            f"edited PICTURE {pic}", f"symbols {''.join(sorted(other))} are not supported"
        )
    for symbol in "+-$":
        if expanded.count(symbol) > 1:
            raise UnsupportedConstructError(
                f"edited PICTURE {pic}", f"floating insertion with {symbol!r}"
            )
    if "+" in expanded and "-" in expanded:
        raise PictureError(f"both + and - in PICTURE {pic!r}")
    for symbol in "+-":
        index = expanded.find(symbol)
        if index not in (-1, 0, len(expanded) - 1):
            raise PictureError(f"{symbol!r} must be the first or last symbol: {pic!r}")
    dollar = expanded.find("$")
    if dollar not in (-1, 0) and not (dollar == 1 and expanded[0] in "+-"):
        raise PictureError(f"'$' must come first, or right after a leading sign: {pic!r}")
    if expanded.count(".") > 1:
        raise PictureError(f"more than one decimal point in PICTURE {pic!r}")
    first_nine = expanded.find("9")
    if first_nine != -1 and "Z" in expanded[first_nine:]:
        raise UnsupportedConstructError(f"edited PICTURE {pic}", "Z after 9")

    digit_positions = [c for c in expanded if c in "9Z"]
    if not digit_positions:
        raise PictureError(f"edited PICTURE without digit positions: {pic!r}")
    _, point, fraction = expanded.partition(".")
    scale = sum(1 for c in fraction if c in "9Z") if point else 0
    signed = "+" in expanded or "-" in expanded
    return PicType(
        pic,
        expanded,
        Category.NUMERIC_EDITED,
        size=len(expanded),
        digits=len(digit_positions),
        scale=scale,
        signed=signed,
    )
