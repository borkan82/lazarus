"""COBOL runtime helpers for translated Python programs.

This file is copied next to every translation and runs inside the python
sandbox, so it uses the standard library only and imports nothing from the
engine. It reproduces GnuCOBOL's behaviour for USAGE DISPLAY data:

    store(value, "9(3)V99", rounded=False)  -> Decimal  value stored in a numeric item
    text(value, "X(20)")                    -> str      value stored in a text item
    edit(value, "ZZZ,ZZ9.99")               -> str      value moved to a numeric edited item
    show(value, "S9(3)V99")                 -> str      DISPLAY of a numeric item on its own
    raw(value, "S9(3)V99")                  -> str      the item's characters inside a record
    accept(size)                            -> str      ACCEPT: one input line, padded or cut
    unpack(line, "X(20)", "9(3)V99", ...)   -> list     split a record into its fields
    same(a, b)                              -> bool     text comparison, shorter side padded
    display(*parts)                         -> None     DISPLAY: parts joined, one newline

A numeric PIC may end with "LEADING SEPARATE" or "TRAILING SEPARATE", as in
"S9(3) LEADING SEPARATE". The rules match docs/type-mapping.md.
"""

from __future__ import annotations

import re
import sys
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from functools import lru_cache
from typing import NamedTuple, NoReturn

__all__ = [
    "InvalidNumeric",
    "accept",
    "display",
    "edit",
    "raw",
    "same",
    "show",
    "store",
    "text",
    "unpack",
]

_REPEAT = re.compile(r"(.)\((\d+)\)")
_EDIT_SYMBOLS = frozenset("9Z,.+-$")
# GnuCOBOL (ASCII) overpunch: a negative digit d is stored as chr(ord(d) + 0x40), 'p'..'y'.
_OVERPUNCH_NEGATIVE = {chr(ord("0") + d + 0x40): str(d) for d in range(10)}


class Pic(NamedTuple):
    kind: str  # "text", "numeric" or "edited"
    expanded: str
    size: int
    digits: int
    scale: int
    signed: bool
    sign: str  # "", "trailing", "leading", "leading separate", "trailing separate"


@lru_cache(maxsize=256)
def pic(spec: str) -> Pic:
    """Parse a PIC string such as "S9(7)V99", "X(20)" or "S9(3) LEADING SEPARATE"."""
    words = spec.upper().split()
    if not words:
        raise ValueError("empty PIC")
    picture, clause = words[0], " ".join(words[1:])
    expanded = _REPEAT.sub(lambda m: m.group(1) * int(m.group(2)), picture)
    symbols = set(expanded)

    if symbols <= set("S9V") and "9" in symbols:
        integer, _, fraction = expanded.removeprefix("S").partition("V")
        if "S" in integer or "V" in fraction or expanded.count("S") > 1:
            raise ValueError(f"invalid numeric PIC {spec!r}")
        signed = expanded.startswith("S")
        if clause not in ("", "LEADING", "TRAILING", "LEADING SEPARATE", "TRAILING SEPARATE"):
            raise ValueError(f"unknown sign clause in {spec!r}")
        if clause and not signed:
            raise ValueError(f"sign clause without S in {spec!r}")
        sign = (clause.lower() or "trailing") if signed else ""
        digits = len(integer) + len(fraction)
        size = digits + (1 if "separate" in sign else 0)
        return Pic("numeric", expanded, size, digits, len(fraction), signed, sign)

    if clause:
        raise ValueError(f"sign clause on non-numeric PIC {spec!r}")
    if symbols <= set("XA9"):
        return Pic("text", expanded, len(expanded), 0, 0, False, "")
    if symbols <= _EDIT_SYMBOLS:
        _, point, fraction = expanded.partition(".")
        digits = sum(1 for c in expanded if c in "9Z")
        scale = sum(1 for c in fraction if c in "9Z") if point else 0
        signed = "+" in symbols or "-" in symbols
        return Pic("edited", expanded, len(expanded), digits, scale, signed, "")
    raise ValueError(f"unsupported PIC {spec!r}")


def _number(value: Decimal | int | str) -> Decimal:
    if isinstance(value, InvalidNumeric):
        value.fail()
    if isinstance(value, float):  # never accept binary floating point
        raise TypeError("float is not allowed: use Decimal")
    return value if isinstance(value, Decimal) else Decimal(value)


def _fit(value: Decimal | int | str, digits: int, scale: int, *, rounded: bool) -> Decimal:
    """Cut or round to ``scale`` decimals and keep the low-order integer digits."""
    number = _number(value)
    rounding = ROUND_HALF_UP if rounded else ROUND_DOWN  # HALF_UP = half away from zero
    number = number.quantize(Decimal(1).scaleb(-scale), rounding=rounding)
    limit = Decimal(10) ** (digits - scale)
    magnitude = abs(number) % limit
    if number < 0 and magnitude:
        return -magnitude
    return magnitude  # zero is always positive, as in COBOL


def store(value: Decimal | int | str, spec: str, *, rounded: bool = False) -> Decimal:
    """The value a numeric item holds after MOVE / COMPUTE / ADD ... into it."""
    p = pic(spec)
    if p.kind != "numeric":
        raise ValueError(f"store() needs a numeric PIC, got {spec!r}")
    result = _fit(value, p.digits, p.scale, rounded=rounded)
    return result if p.signed else abs(result)


def text(value: str, spec: str | int) -> str:
    """The value a text item holds: padded with spaces or cut on the right."""
    size = spec if isinstance(spec, int) else pic(spec).size
    return str(value)[:size].ljust(size)


def edit(value: Decimal | int | str, mask: str) -> str:
    """Format a number with a numeric edited PICTURE such as "ZZZ,ZZ9.99" or "-ZZ9"."""
    p = pic(mask)
    if p.kind != "edited":
        raise ValueError(f"edit() needs an edited PIC, got {mask!r}")
    number = _fit(value, p.digits, p.scale, rounded=False)
    negative = number < 0
    digits = f"{abs(number):0{p.digits + 1}.{p.scale}f}".replace(".", "")[-p.digits :]

    if number == 0 and "9" not in p.expanded:
        return " " * p.size  # an all-Z picture shows zero as spaces

    out: list[str] = []
    position = 0
    started = False  # True once a digit is printed (no more zero suppression)
    for symbol in p.expanded:
        if symbol in "9Z":
            digit = digits[position]
            position += 1
            if symbol == "9" or digit != "0" or started:
                started = True
                out.append(digit)
            else:
                out.append(" ")
        elif symbol == ",":
            out.append("," if started else " ")
        elif symbol == ".":
            started = True
            out.append(".")
        elif symbol == "-":
            out.append("-" if negative else " ")
        elif symbol == "+":
            out.append("-" if negative else "+")
        else:  # "$"
            out.append("$")
    return "".join(out)


def raw(value: Decimal | int | str | InvalidNumeric, spec: str) -> str:
    """The characters of a numeric item as stored (and shown inside a group).

    An InvalidNumeric gives back the characters it was read from, as COBOL
    keeps them: a record that held "END" still shows "END".
    """
    if isinstance(value, InvalidNumeric):
        return value.field
    p = pic(spec)
    if p.kind == "text":
        return text(str(value), p.size)
    if p.kind == "edited":
        return edit(value, spec)
    number = store(value, spec)
    digits = f"{abs(number):0{p.digits + 1}.{p.scale}f}".replace(".", "")[-p.digits :]
    negative = number < 0
    match p.sign:
        case "":
            return digits
        case "leading separate":
            return ("-" if negative else "+") + digits
        case "trailing separate":
            return digits + ("-" if negative else "+")
        case "trailing":
            return digits[:-1] + _overpunch(digits[-1], negative)
        case _:  # "leading"
            return _overpunch(digits[0], negative) + digits[1:]


def _overpunch(digit: str, negative: bool) -> str:
    return chr(ord(digit) + 0x40) if negative else digit


def show(value: Decimal | int | str, spec: str) -> str:
    """DISPLAY of one numeric item on its own, as GnuCOBOL prints it.

    Decimals get a visible point and signed items a leading sign:
    PIC 9(3)V99 holding 1.5 shows "001.50", PIC S9(3)V99 holding -1.5 shows
    "-001.50", PIC 99 holding 7 shows "07". Separate signs stay where they are.
    """
    p = pic(spec)
    if p.kind != "numeric":
        return raw(value, spec)
    number = store(value, spec)
    digits = f"{abs(number):0{p.digits + 1}.{p.scale}f}".replace(".", "")[-p.digits :]
    body = digits[: p.digits - p.scale] + ("." + digits[p.digits - p.scale :] if p.scale else "")
    sign = "-" if number < 0 else "+"
    match p.sign:
        case "":
            return body
        case "trailing separate":
            return body + sign
        case _:
            return sign + body


def accept(size: int) -> str:
    """ACCEPT: read one line of standard input. At end of input, all spaces."""
    line = sys.stdin.readline()
    return text(line.rstrip("\r\n"), size)


class InvalidNumeric:
    """A numeric field whose characters are not a number (e.g. "END" in 9(7)V99).

    COBOL keeps such characters without complaint and only misbehaves when the
    field is used. This placeholder does the same, but fails loudly on use
    instead of computing a garbage value.
    """

    __slots__ = ("field", "spec")

    def __init__(self, field: str, spec: str) -> None:
        self.field = field
        self.spec = spec

    def __repr__(self) -> str:
        return f"InvalidNumeric({self.field!r}, {self.spec!r})"

    def fail(self, *_: object) -> NoReturn:
        raise ValueError(f"invalid numeric data {self.field!r} for PIC {self.spec!r} was used")


_FAILING_DUNDERS = (
    "add", "radd", "sub", "rsub", "mul", "rmul", "truediv", "rtruediv",
    "floordiv", "rfloordiv", "mod", "rmod", "pow", "rpow", "neg", "pos", "abs",
    "eq", "ne", "lt", "le", "gt", "ge", "int", "float", "bool", "format", "str",
)  # fmt: skip
for _name in _FAILING_DUNDERS:
    setattr(InvalidNumeric, f"__{_name}__", InvalidNumeric.fail)


def unpack(line: str, *specs: str) -> list[Decimal | str | InvalidNumeric]:
    """Split a fixed-width record into its fields, in order.

    Text fields come back as str, numeric fields as Decimal with the implied
    decimal point applied: "04550" for 9(3)V99 is Decimal("45.50"). A numeric
    field holding non-digits comes back as InvalidNumeric, which raises when used.
    """
    values: list[Decimal | str | InvalidNumeric] = []
    record = text(line, sum(pic(spec).size for spec in specs))
    offset = 0
    for spec in specs:
        p = pic(spec)
        field = record[offset : offset + p.size]
        offset += p.size
        values.append(_parse_numeric(field, p, spec) if p.kind == "numeric" else field)
    return values


def _parse_numeric(field: str, p: Pic, spec: str) -> Decimal | InvalidNumeric:
    negative = False
    digits = field
    if p.sign in ("leading separate", "trailing separate"):
        sign_char = field[0] if p.sign == "leading separate" else field[-1]
        digits = field[1:] if p.sign == "leading separate" else field[:-1]
        negative = sign_char == "-"
    elif p.sign in ("trailing", "leading"):
        index = -1 if p.sign == "trailing" else 0
        punched = _OVERPUNCH_NEGATIVE.get(digits[index])
        if punched is not None:
            negative = True
            digits = digits[:-1] + punched if index == -1 else punched + digits[1:]
    digits = digits.replace(" ", "0")  # GnuCOBOL reads spaces in numeric data as zeros
    if not (digits.isascii() and digits.isdigit()):
        return InvalidNumeric(field, spec)
    number = Decimal(digits).scaleb(-p.scale)
    return -number if negative and number else number


def same(left: str, right: str) -> bool:
    """COBOL text comparison: the shorter side is padded with spaces."""
    size = max(len(left), len(right))
    return left.ljust(size) == right.ljust(size)


def display(*parts: str) -> None:
    """DISPLAY: write the parts joined without separators, then a newline."""
    sys.stdout.write("".join(parts) + "\n")
