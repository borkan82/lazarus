from __future__ import annotations

from pathlib import Path

import pytest

from engine.cobol.data_division import (
    normalise_source,
    read_program,
    render_type_table,
    tokenize,
)
from engine.cobol.datatypes import PictureError, SignPosition, UnsupportedConstructError
from engine.pipeline import sample_text

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
ALL_SAMPLES = sorted(p.name for p in SAMPLES.iterdir() if (p / "program.cbl").is_file())


def program(data: str, procedure: str = "           STOP RUN.") -> str:
    """Wrap data entries (Area B, already indented) in a minimal fixed-format program."""
    return "\n".join(
        [
            "       IDENTIFICATION DIVISION.",
            "       PROGRAM-ID. T.",
            "       DATA DIVISION.",
            "       WORKING-STORAGE SECTION.",
            data,
            "       PROCEDURE DIVISION.",
            "       MAIN-PARA.",
            procedure,
        ]
    )


def test_normalise_drops_sequence_comments_and_identification_area() -> None:
    first = "000100 IDENTIFICATION DIVISION.".ljust(72) + "IGNORED"
    assert len(first) == 79
    source = f"{first}\n000200*comment\n000300/page eject\n"
    assert normalise_source(source) == [(1, "IDENTIFICATION DIVISION.")]


def test_free_format() -> None:
    source = ">>SOURCE FORMAT FREE\n*> comment\nDATA DIVISION.\n"
    assert normalise_source(source) == [(3, "DATA DIVISION.")]


def test_continuation_lines_are_unsupported() -> None:
    with pytest.raises(UnsupportedConstructError, match="continuation line"):
        normalise_source("       01 A PIC X(5) VALUE 'AB\n      -    'CD'.\n")


def test_tokenize_splits_periods_but_not_inside_literals_or_numbers() -> None:
    tokens = tokenize([(1, "01 A PIC 9V9 VALUE 1.5."), (2, "MOVE 'A. B' TO X.")])
    assert [t.text for t in tokens] == [
        "01", "A", "PIC", "9V9", "VALUE", "1.5", ".",
        "MOVE", "'A. B'", "TO", "X", ".",
    ]  # fmt: skip
    assert tokens[8].literal


def test_payroll_sample_records_and_offsets() -> None:
    items = read_program((SAMPLES / "01-payroll" / "program.cbl").read_text())
    names = [item.name for item in items]
    assert names[:3] == ["WS-IN-REC", "WS-EOF", "WS-REG-HOURS"]

    record = items[0]
    assert record.is_group
    assert record.size == 30
    assert [c.name for c in record.children] == ["IN-NAME", "IN-HOURS", "IN-RATE"]

    out_line = next(item for item in items if item.name == "WS-OUT-LINE")
    assert out_line.size == 20 + 2 + 6 + 2 + 10
    assert out_line.children[1].name == "FILLER"
    assert out_line.children[1].value == "SPACES"


def test_type_table_shows_positions_and_types() -> None:
    items = read_program((SAMPLES / "01-payroll" / "program.cbl").read_text())
    table = render_type_table(items)
    assert table.startswith("WORKING-STORAGE SECTION")
    assert '05 IN-HOURS [chars 21-25] PIC "9(3)V99": Decimal, unsigned' in table
    assert '05 OUT-GROSS [chars 31-40] PIC "ZZZ,ZZ9.99": str of exactly 10 chars' in table
    assert '01 WS-EOF [chars 1-1] PIC "X": str, fixed length 1' in table
    assert "initial VALUE 'N'" in table


def test_invoice_sample_sign_clause_and_condition() -> None:
    items = read_program((SAMPLES / "03-invoice" / "program.cbl").read_text())
    qty = items[0].children[1]
    assert qty.name == "IN-QTY"
    assert qty.pic is not None
    assert qty.pic.sign is SignPosition.LEADING_SEPARATE
    assert qty.pic.runtime_spec == "S9(3) LEADING SEPARATE"
    assert items[0].size == 17
    assert '05 IN-QTY [chars 7-10] PIC "S9(3) LEADING SEPARATE"' in render_type_table(items)

    eof = items[1]
    assert eof.children[0].is_condition
    assert eof.children[0].name == "END-OF-INPUT"
    assert eof.size == 1
    assert "88 END-OF-INPUT: condition, true when the parent = 'Y'" in render_type_table(items)


@pytest.mark.parametrize("sample", ALL_SAMPLES)
def test_all_samples_are_supported(sample: str) -> None:
    assert read_program(sample_text(SAMPLES / sample))


def test_occurs() -> None:
    data = "\n".join(
        [
            "       01  WS-TABLE.",
            "           05  WS-ROW    OCCURS 3 TIMES.",
            "               10  WS-CODE   PIC X(2).",
            "               10  WS-AMT    PIC 9(3)V99.",
        ]
    )
    items = read_program(program(data))
    assert items[0].size == 21
    assert items[0].children[0].occurs == 3
    assert "OCCURS 3 (a list of 3, each 7 chars)" in render_type_table(items)


@pytest.mark.parametrize(
    ("data", "procedure", "construct"),
    [
        ("       01  A PIC S9(5) COMP-5.", "           STOP RUN.", "USAGE COMP-5"),
        ("       01  A PIC 9(5) USAGE IS BINARY.", "           STOP RUN.", "USAGE BINARY"),
        (
            "       01  A PIC X(4).\n       01  B REDEFINES A PIC 9(5).",
            "           STOP RUN.",
            "REDEFINES larger than the item it redefines",
        ),
        ("       COPY CUSTREC.", "           STOP RUN.", "COPY"),
        ("       01  A PIC X.", "           GO TO MAIN-PARA.", "GO TO"),
        ("       01  A PIC X.", "           EXEC SQL SELECT 1 END-EXEC.", "EXEC SQL"),
        ("       01  A PIC X.", "           CALL 'SUB'.", "CALL"),
        ("       01  A PIC X(3) JUSTIFIED RIGHT.", "           STOP RUN.", "JUSTIFIED clause"),
        (
            "       01  T.\n           05  R PIC X OCCURS 5 INDEXED BY I.",
            "           STOP RUN.",
            "OCCURS ... INDEXED",
        ),
        ("       01  A PIC ZZ9.99CR.", "           STOP RUN.", "edited PICTURE"),
    ],
)
def test_unsupported_constructs_fail_clearly(data: str, procedure: str, construct: str) -> None:
    with pytest.raises(UnsupportedConstructError, match="unsupported construct") as info:
        read_program(program(data, procedure))
    assert info.value.construct.startswith(construct)
    assert "line" in info.value.detail


def test_file_io_is_unsupported() -> None:
    source = "\n".join(
        [
            "       IDENTIFICATION DIVISION.",
            "       PROGRAM-ID. T.",
            "       ENVIRONMENT DIVISION.",
            "       INPUT-OUTPUT SECTION.",
            "       FILE-CONTROL.",
            "           SELECT IN-FILE ASSIGN TO 'in.dat'.",
        ]
    )
    with pytest.raises(UnsupportedConstructError, match=r"file I/O \(SELECT\)"):
        read_program(source)


def test_reserved_words_inside_literals_are_ignored() -> None:
    items = read_program(program("       01  A PIC X(7) VALUE 'GO COPY'."))
    assert items[0].value == "'GO COPY'"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ("       01  A PIC X(3)", "does not end with '.'"),
        ("       01  A PIC X.\n           05  B PIC X.", "cannot contain B"),
        ("       05  A PIC X.", "outside a record"),
        ("       01  A PIC X MYSTERY.", "unexpected word 'MYSTERY'"),
        ("       77  A.", "needs a PICTURE"),
        ("       01  A PIC 9S9.", "S must appear once"),
    ],
)
def test_invalid_data_descriptions(data: str, message: str) -> None:
    source = "\n".join(["       DATA DIVISION.", "       WORKING-STORAGE SECTION.", data])
    with pytest.raises(PictureError, match=message):
        read_program(source)


# --- REDEFINES -------------------------------------------------------------------

LEDGER = """\
       01  TRAN-REC.
           05  TRAN-TYPE           PIC X.
           05  TRAN-BODY           PIC X(13).
           05  SALE-BODY REDEFINES TRAN-BODY.
               10  SALE-QTY        PIC 9(3).
               10  SALE-PRICE      PIC 9(5)V99.
               10  FILLER          PIC X(3).
           05  DATE-BODY REDEFINES TRAN-BODY.
               10  TRAN-DATE       PIC 9(8).
       01  WS-DATE                 PIC 9(8)    VALUE ZERO.
       01  WS-PARTS REDEFINES WS-DATE.
           05  WS-YYYY             PIC 9(4).
           05  WS-MMDD             PIC 9(4)."""


def test_redefines_shares_the_characters_of_the_item_before_it() -> None:
    items = read_program(program(LEDGER))
    record = items[0]
    assert record.size == 14, "a REDEFINES adds no characters"
    assert [c.redefines for c in record.children] == [None, None, "TRAN-BODY", "TRAN-BODY"]
    assert items[2].redefines == "WS-DATE" and items[2].size == 8
    table = render_type_table(items)
    assert "05 SALE-BODY [chars 2-14]" in table and "10 SALE-PRICE [chars 5-11]" in table
    assert "05 DATE-BODY [chars 2-9]" in table, "a smaller REDEFINES is allowed"
    assert "01 WS-PARTS [chars 1-8]" in table
    assert "REDEFINES WS-DATE: the same characters as WS-DATE" in table


@pytest.mark.parametrize(
    ("data", "construct"),
    [
        (
            "       01  A.\n           05  A1 PIC X(4).\n"
            "           05  A2 REDEFINES A1 PIC X(4) VALUE 'X'.",
            "VALUE in a REDEFINES item",
        ),
        (
            "       01  A PIC X(4).\n       01  B REDEFINES A.\n"
            "           05  B1 PIC X(2) VALUE 'X'.\n           05  B2 PIC X(2).",
            "VALUE in a REDEFINES item",
        ),
        (
            "       01  A.\n           05  A1 PIC X(4).\n"
            "           05  A2 REDEFINES A1.\n               10  R PIC X OCCURS 4.",
            "REDEFINES with OCCURS",
        ),
    ],
)
def test_redefines_the_rules_cannot_handle(data: str, construct: str) -> None:
    with pytest.raises(UnsupportedConstructError) as info:
        read_program(program(data))
    assert info.value.construct == construct


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (
            "       01  A PIC X(4).\n       01  C PIC X(4).\n       01  B REDEFINES A PIC X(4).",
            "B REDEFINES A, which is not the item right before it",
        ),
        ("       01  B REDEFINES A PIC X(4).", "not the item right before it"),
        ("       01  A PIC X(4).\n       01  B PIC X(4) REDEFINES A.", "right after the data name"),
        ("       01  A PIC X(4).\n       01  B REDEFINES PIC X(4).", "REDEFINES needs a data name"),
        (
            "       01  A PIC X.\n           88  B REDEFINES A VALUE 'Y'.",
            "a level-88 item cannot REDEFINE",
        ),
    ],
)
def test_invalid_redefines(data: str, message: str) -> None:
    with pytest.raises(PictureError, match=message):
        read_program(program(data))


def test_several_redefines_of_one_item_and_level_88_inside() -> None:
    data = (
        "       01  A PIC X(4).\n       01  B REDEFINES A PIC 9(4).\n"
        "       01  C REDEFINES A.\n           05  C1 PIC X.\n               88  C-YES VALUE 'Y'.\n"
        "           05  FILLER PIC X(3)."
    )
    items = read_program(program(data))
    assert [i.redefines for i in items] == [None, "A", "A"]


PACKED = (
    "       01  A.\n           05  A-NUM PIC S9(5)V99 COMP-3 VALUE ZERO.\n"
    "           05  A-TEXT.\n               10  A-NAME PIC X(4).\n"
    "       01  B PIC 9(3) COMP-3."
)


def test_packed_fields_take_their_packed_size_in_the_record() -> None:
    a, b = read_program(program(PACKED, "           ADD 1 TO A-NUM B\n           DISPLAY A-TEXT."))
    num, text = a.children
    assert text.pic is None, "a subgroup without COMP-3 is a plain group"
    assert num.pic is not None and num.pic.packed and num.pic.size == 4
    assert a.size == 8, "4 bytes packed + 4 characters"
    assert b.pic is not None and b.pic.size == 2
    table = render_type_table(read_program(program(PACKED)))
    assert "stored packed (COMP-3, 4 bytes)" in table


@pytest.mark.parametrize(
    "statement",
    ["DISPLAY A", "MOVE SPACES TO A", "ACCEPT A", "MOVE A TO A-TEXT"],
)
def test_a_group_that_holds_comp3_cannot_be_used_as_a_whole(statement: str) -> None:
    with pytest.raises(UnsupportedConstructError) as info:
        read_program(program(PACKED, f"           {statement}."))
    assert info.value.construct == "a group that holds COMP-3 used as a whole"


def test_redefines_over_comp3_is_unsupported() -> None:
    data = "       01  A PIC 9(4) COMP-3.\n       01  B REDEFINES A PIC X(3)."
    with pytest.raises(UnsupportedConstructError) as info:
        read_program(program(data))
    assert info.value.construct == "REDEFINES over a COMP-3 item"


@pytest.mark.parametrize(
    "usage", ["COMP-3", "COMPUTATIONAL-3", "PACKED-DECIMAL", "USAGE IS COMP-3"]
)
def test_packed_decimal_spellings(usage: str) -> None:
    (item,) = read_program(program(f"       01  N PIC S9(3)V99 {usage}."))
    assert item.pic is not None and item.pic.packed and item.pic.size == 3
