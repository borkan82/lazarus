from __future__ import annotations

from pathlib import Path

import pytest

from engine.cobol.data_division import read_program
from engine.cobol.datatypes import UnsupportedConstructError
from engine.cobol.procedure import read_paragraphs
from engine.pipeline import sample_text
from engine.translate import skeleton_php, skeleton_python
from engine.translate.skeleton import Assembled, Kind, Layout, build_layout

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


def layout_of(source: str) -> Layout:
    return build_layout(source, read_program(source), read_paragraphs(source))


def sample(name: str) -> Layout:
    return layout_of(sample_text(SAMPLES / name))


def program(data: str, procedure: str = "MAIN-PARA.\n    STOP RUN.\n") -> str:
    return (
        ">>SOURCE FORMAT FREE\nIDENTIFICATION DIVISION.\nPROGRAM-ID. T.\n"
        "DATA DIVISION.\nWORKING-STORAGE SECTION.\n" + data + "PROCEDURE DIVISION.\n" + procedure
    )


def test_invoice_layout() -> None:
    layout = sample("03-invoice")
    assert layout.program_id == "INVOICE"
    qty = next(f for f in layout.fields if f.cobol == "IN-QTY")
    assert (qty.kind, qty.spec, qty.record, qty.offset, qty.size) == (
        Kind.NUMERIC,
        "S9(3) LEADING SEPARATE",
        "ws_in_rec",
        6,
        4,
    )
    out = next(g for g in layout.groups if g.cobol == "WS-OUT-LINE")
    assert (out.size, out.start, out.is_record) == (41, 0, True)
    assert [f.cobol for f in out.fields][:3] == ["OUT-CODE", "FILLER", "OUT-QTY"]
    assert out.fields[3].initial == " X "
    (condition,) = layout.conditions
    assert (condition.ident, condition.parent.cobol, condition.value) == (
        "end_of_input",
        "WS-EOF",
        "Y",
    )
    assert layout.accepted == ("ws_in_rec",)
    standalone = next(f for f in layout.fields if f.cobol == "WS-SUBTOTAL")
    assert (standalone.record, standalone.has_value, standalone.initial) == ("", True, "0")


def test_nested_group_offsets() -> None:
    layout = layout_of(
        program(
            "01 WS-REC.\n  05 WS-HEAD PIC X(3) VALUE 'ABC'.\n  05 WS-INNER.\n"
            "    10 WS-A PIC 99.\n    10 WS-B PIC X(2).\n  05 WS-TAIL PIC 9.\n"
        )
    )
    inner = next(g for g in layout.groups if g.cobol == "WS-INNER")
    assert (inner.record, inner.start, inner.size, inner.is_record) == ("ws_rec", 3, 4, False)
    tail = next(f for f in layout.fields if f.cobol == "WS-TAIL")
    assert (tail.record, tail.offset) == ("ws_rec", 7)
    code = skeleton_python.render(layout).code
    assert "    return _ws_rec[3:7]" in code
    assert '    _ws_rec = _ws_rec[:7] + raw(ws_tail, "9") + _ws_rec[8:]' in code


@pytest.mark.parametrize(
    ("data", "procedure", "construct"),
    [
        ("01 WS-T.\n  05 WS-X PIC 9 OCCURS 3.\n", None, "OCCURS"),
        ("01 WS-X PIC 9 VALUE SPACES.\n", None, "VALUE SPACES on a numeric"),
        ("01 WS-X PIC X(3) VALUE 5.\n", None, "numeric VALUE on a text item"),
        ("01 WS-X PIC ZZ9 VALUE 'A'.\n", None, "text VALUE on a numeric or edited"),
        ("01 WS-X PIC X VALUE HIGH-VALUES.\n", None, "VALUE HIGH-VALUES"),
        ("01 WS-X PIC X.\n  88 WS-OK VALUE 'A' 'B'.\n", None, "level-88 VALUE"),
        ("01 WS-N PIC 9.\n", "MAIN-PARA.\n    ACCEPT WS-N.\n", "ACCEPT into a numeric"),
        ("01 WS-X PIC X(8).\n", "MAIN-PARA.\n    ACCEPT WS-X FROM DATE.\n", "ACCEPT ... FROM"),
    ],
)
def test_unsupported(data: str, procedure: str | None, construct: str) -> None:
    source = program(data, procedure) if procedure else program(data)
    with pytest.raises(UnsupportedConstructError, match="unsupported construct") as info:
        layout_of(source)
    assert construct in str(info.value)


@pytest.mark.parametrize(
    ("data", "procedure", "message"),
    [
        ("01 WS-X PIC X.\n", "DISPLAY.\n    STOP RUN.\n", "uses"),
        ("01 SET-WS-X PIC X.\n01 WS-X PIC X.\n", None, "both become set_ws_x"),
        ("01 WS-X PIC X.\n", "WS-X.\n    STOP RUN.\n", "both become ws_x"),
    ],
)
def test_name_collisions(data: str, procedure: str | None, message: str) -> None:
    source = program(data, procedure) if procedure else program(data)
    with pytest.raises(UnsupportedConstructError, match="name collision") as info:
        skeleton_python.check(layout_of(source))
    assert message in str(info.value)


def test_php_rejects_a_paragraph_named_like_a_builtin() -> None:
    source = program("01 WS-X PIC X.\n", "COUNT.\n    STOP RUN.\n")
    layout = layout_of(source)
    skeleton_python.check(layout)  # fine in Python
    with pytest.raises(UnsupportedConstructError, match="count"):
        skeleton_php.check(layout)


@pytest.mark.parametrize("renderer", [skeleton_python, skeleton_php])
def test_body_lines_are_tracked(renderer: object) -> None:
    layout = sample("01-payroll")
    bodies = {"CALC-PAY": "first()\nsecond()"}
    assembled: Assembled = renderer.render(layout, bodies)  # type: ignore[attr-defined]
    lines = assembled.code.splitlines()
    first, last = assembled.body_lines["CALC-PAY"]
    assert lines[first - 1].strip() == "first()"
    assert lines[last - 1].strip() == "second()"
    assert assembled.paragraph_at(first) == "CALC-PAY"
    assert assembled.paragraph_at(1) is None


def test_python_body_is_cleaned() -> None:
    reply = (
        "from cobol_runtime import store\n"
        "def calc_pay():\n"
        "    global ws_total\n"
        "    if in_hours > 40:\n"
        "        set_ws_reg_hours(40)\n"
    )
    assert skeleton_python.normalise_body(reply, "calc_pay") == (
        "if in_hours > 40:\n    set_ws_reg_hours(40)"
    )
    assert skeleton_python.normalise_body("   \n", "x") == "pass"


def test_php_body_is_cleaned() -> None:
    reply = (
        "<?php\ndeclare(strict_types=1);\nfunction calc_pay(): void\n{\n"
        "    global $ws_total;\n    set_ws_total(add($ws_total, 1));\n}\n"
    )
    assert skeleton_php.normalise_body(reply, "calc_pay") == "set_ws_total(add($ws_total, 1));"


def test_python_error_maps_to_the_innermost_paragraph() -> None:
    assembled = Assembled("", {"MAIN-PARA": (10, 14), "CALC-PAY": (20, 25)})
    stderr = (
        "Traceback (most recent call last):\n"
        '  File "/work/s/python/translated.py", line 40, in <module>\n'
        '  File "/work/s/python/translated.py", line 12, in main_para\n'
        '  File "/work/s/python/translated.py", line 22, in calc_pay\n'
        '  File "/work/s/python/translated.py", line 3, in set_ws_x\n'
        "ValueError: boom\n"
    )
    assert skeleton_python.error_paragraph(stderr, assembled) == "CALC-PAY"
    assert skeleton_python.error_paragraph("SyntaxError", assembled) is None


def test_php_error_maps_to_the_first_paragraph_named() -> None:
    assembled = Assembled("", {"MAIN-PARA": (10, 14), "CALC-PAY": (20, 25)})
    stderr = (
        "PHP Fatal error:  Uncaught Error: Call to undefined function move() in "
        "/work/s/php/translated.php:22\nStack trace:\n"
        "#0 /work/s/php/translated.php(12): calc_pay()\n"
    )
    assert skeleton_php.error_paragraph(stderr, assembled) == "CALC-PAY"
    parse = "PHP Parse error: syntax error in /work/s/php/translated.php on line 13\n"
    assert skeleton_php.error_paragraph(parse, assembled) == "MAIN-PARA"


@pytest.mark.parametrize("renderer", [skeleton_python, skeleton_php])
def test_api_listing_names_every_helper(renderer: object) -> None:
    listing: str = renderer.api_listing(sample("03-invoice"))  # type: ignore[attr-defined]
    for name in (
        "set_in_qty",
        "accept_ws_in_rec()",
        "display(ws_out_line())",
        "end_of_input()",
        "set_end_of_input()",
        "stop_run()",
        "price_line()",
    ):
        assert name in listing
    assert '"S9(3) LEADING SEPARATE"' in listing or "'S9(3) LEADING SEPARATE'" in listing


# --- REDEFINES -------------------------------------------------------------------


def test_redefines_layout_shares_one_record() -> None:
    layout = sample("07-ledger")
    by_name = {f.cobol: f for f in layout.fields}
    records = {r.ident: r for r in layout.records}
    assert set(records) == {"tran_rec", "ws_date", "ws_out_line"}, "no record of its own"
    assert [f.cobol for f in records["tran_rec"].parts] == ["TRAN-TYPE", "TRAN-BODY"]
    assert [f.cobol for f in records["ws_date"].parts] == ["WS-DATE"]

    sale = by_name["SALE-PRICE"]
    assert (sale.record, sale.offset, sale.view) == ("tran_rec", 4, True)
    end = by_name["END-MARK"]
    assert (end.record, end.offset, end.view) == ("tran_rec", 0, True)
    assert (by_name["WS-DD"].record, by_name["WS-DD"].offset) == ("ws_date", 6)
    assert by_name["WS-DATE"].record == "ws_date" and not by_name["WS-DATE"].view
    assert by_name["WS-EOF"].record == "", "an item nothing redefines stays standalone"

    overlaps = layout.overlaps
    assert overlaps["ws_dd"] == ("ws_date",)
    assert overlaps["ws_date"] == ("ws_yyyy", "ws_mm", "ws_dd")
    assert overlaps["tran_type"] == ("end_mark",)
    assert set(overlaps["tran_body"]) >= {"sale_qty", "refund_amt", "tran_date", "end_mark"}
    assert "tran_type" not in overlaps["sale_qty"]
    group = {g.ident: g for g in layout.groups}
    assert [f.cobol for f in group["tran_rec"].members] == ["TRAN-TYPE", "TRAN-BODY"]
    assert "sale_qty" in overlaps["tran_rec"], "MOVE into the record re-reads every layout"


def test_without_redefines_nothing_is_re_read() -> None:
    assert sample("03-invoice").overlaps == {}
    assert all(not f.view for f in sample("03-invoice").fields)


def test_redefines_setters_re_read_what_they_overwrite() -> None:
    layout = sample("07-ledger")
    python = skeleton_python.render(layout).code
    assert 'ws_yyyy, = unpack(_ws_date[0:4], "9(4)")' in python  # first value, from the record
    assert (
        "def set_ws_dd(value, rounded=False):\n"
        "    global ws_dd, _ws_date, ws_date\n"
        '    ws_dd = store(value, "99", rounded=rounded)\n'
        '    _ws_date = _ws_date[:6] + raw(ws_dd, "99") + _ws_date[8:]\n'
        '    ws_date, = unpack(_ws_date[0:8], "9(8)")\n'
    ) in python
    php = skeleton_php.render(layout).code
    assert "    [$ws_date] = unpack_record(substr($_ws_date, 0, 8), '9(8)');\n}" in php


def test_redefines_of_an_unsupported_kind_in_the_layout() -> None:
    data = "01 A.\n   05 A1 PIC X(4).\n01 FILLER REDEFINES A.\n   05 F1 PIC X(4).\n"
    with pytest.raises(UnsupportedConstructError, match="FILLER group or REDEFINES at level 01"):
        layout_of(program(data))


def test_comp3_fields_are_kept_by_value_outside_the_record() -> None:
    layout = sample("08-loans")
    by_name = {f.cobol: f for f in layout.fields}
    balance = by_name["WS-BALANCE"]
    assert balance.packed and balance.record == "", "no record characters to patch"
    assert all(by_name[n].packed for n in ("WS-INTEREST", "WS-TOTAL-INT", "WS-COUNT"))
    out_amt = by_name["OUT-AMT"]
    assert (out_amt.record, out_amt.offset) == ("ws_state", 13), "after 5 packed bytes"
    groups = {g.ident for g in layout.groups}
    assert "ws_out" in groups and "ws_state" not in groups, "no helpers for a packed group"

    python = skeleton_python.render(layout).code
    assert "def set_ws_balance(" in python and "def ws_state(" not in python
    assert '_ws_state = "".join((\n    "     ",\n    text(out_type, "X(8)"),' in python, (
        "the 5 packed bytes are a placeholder of spaces"
    )
    php = skeleton_php.render(layout).code
    assert "function set_ws_balance(" in php and "function ws_state(" not in php
    assert "$_ws_state = implode('', [\n    '     ',\n" in php
