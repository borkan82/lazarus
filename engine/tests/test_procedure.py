from __future__ import annotations

from pathlib import Path

import pytest

from engine.cobol.datatypes import PictureError, UnsupportedConstructError
from engine.cobol.procedure import Paragraph, read_paragraphs
from engine.pipeline import sample_text

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


def program(procedure: str) -> str:
    """A free-format program with the given PROCEDURE DIVISION body."""
    return (
        ">>SOURCE FORMAT FREE\n"
        "IDENTIFICATION DIVISION.\nPROGRAM-ID. T.\n"
        "DATA DIVISION.\nWORKING-STORAGE SECTION.\n01 WS-N PIC 9 VALUE 0.\n"
        "PROCEDURE DIVISION.\n" + procedure
    )


def names(source: str) -> list[str]:
    return [p.name for p in read_paragraphs(source)]


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        (
            "01-payroll",
            [
                ("MAIN-PARA", ("READ-EMPLOYEE", "CALC-PAY", "PRINT-LINE")),
                ("READ-EMPLOYEE", ()),
                ("CALC-PAY", ()),
                ("PRINT-LINE", ()),
            ],
        ),
        (
            "02-savings",
            [
                ("MAIN-PARA", ("READ-ACCOUNT", "PROJECT-ACCOUNT")),
                ("READ-ACCOUNT", ()),
                ("PROJECT-ACCOUNT", ()),
            ],
        ),
        (
            "03-invoice",
            [
                ("MAIN-PARA", ("READ-LINE", "PRICE-LINE", "PRINT-TOTALS")),
                ("READ-LINE", ()),
                ("PRICE-LINE", ()),
                ("PRINT-TOTALS", ()),
            ],
        ),
        (
            "04-stock",
            [
                ("MAIN-PARA", ("READ-MOVE", "PRINT-ITEM", "START-ITEM", "APPLY-MOVE")),
                ("READ-MOVE", ()),
                ("START-ITEM", ()),
                ("APPLY-MOVE", ()),
                ("PRINT-ITEM", ()),
            ],
        ),
        (
            "05-fxconv",
            [
                ("MAIN-PARA", ("READ-PAYMENT", "CONVERT-PAYMENT", "PRINT-SUMMARY")),
                ("READ-PAYMENT", ()),
                ("CONVERT-PAYMENT", ()),
                ("PRINT-SUMMARY", ()),
            ],
        ),
    ],
)
def test_samples(sample: str, expected: list[tuple[str, tuple[str, ...]]]) -> None:
    paragraphs = read_paragraphs(sample_text(SAMPLES / sample))
    assert [(p.name, p.performs) for p in paragraphs] == expected


def test_line_ranges_in_fixed_format() -> None:
    source = (SAMPLES / "03-invoice" / "program.cbl").read_text()
    lines = source.splitlines()
    for paragraph in read_paragraphs(source):
        assert lines[paragraph.line - 1].strip() == f"{paragraph.name}."
        assert lines[paragraph.end_line - 1].rstrip().endswith(".")
        assert paragraph.end_line > paragraph.line
    last = read_paragraphs(source)[-1]
    assert lines[last.end_line - 1].strip() == "DISPLAY WS-SUM-LINE."


def test_inline_perform_and_repeated_calls() -> None:
    source = program(
        "MAIN-PARA.\n"
        "    PERFORM WORK-PARA 3 TIMES\n"
        "    PERFORM VARYING WS-N FROM 1 BY 1 UNTIL WS-N > 3\n"
        "        PERFORM WORK-PARA\n"
        "    END-PERFORM\n"
        "    PERFORM WS-N TIMES DISPLAY 'X' END-PERFORM\n"
        "    PERFORM DONE-PARA\n"
        "    STOP RUN.\n"
        "WORK-PARA.\n    DISPLAY 'W'.\n"
        "DONE-PARA.\n    EXIT.\n"
    )
    paragraphs = read_paragraphs(source)
    assert paragraphs[0].performs == ("WORK-PARA", "DONE-PARA")
    # EXIT alone is a statement, not a paragraph header.
    assert [p.name for p in paragraphs] == ["MAIN-PARA", "WORK-PARA", "DONE-PARA"]


def test_a_literal_on_its_own_is_not_a_header() -> None:
    source = program("MAIN-PARA.\n    DISPLAY\n 'A'.\n    STOP RUN.\n")
    assert names(source) == ["MAIN-PARA"]


def test_empty_paragraph() -> None:
    paragraphs = read_paragraphs(program("FIRST-PARA.\nSECOND-PARA.\n    STOP RUN.\n"))
    assert paragraphs[0] == Paragraph("FIRST-PARA", 8, 8, ())


def test_no_procedure_division() -> None:
    assert read_paragraphs(">>SOURCE FORMAT FREE\nIDENTIFICATION DIVISION.\nPROGRAM-ID. T.\n") == []


@pytest.mark.parametrize(
    ("procedure", "construct"),
    [
        ("MAIN SECTION.\nMAIN-PARA.\n    STOP RUN.\n", "sections in the PROCEDURE DIVISION"),
        ("DECLARATIVES.\nEND DECLARATIVES.\nMAIN-PARA.\n    STOP RUN.\n", "DECLARATIVES"),
        ("    DISPLAY 'X'.\nMAIN-PARA.\n    STOP RUN.\n", "statements before the first"),
        (
            "MAIN-PARA.\n    PERFORM A-PARA THRU B-PARA\n    STOP RUN.\n"
            "A-PARA.\n    DISPLAY 'A'.\nB-PARA.\n    DISPLAY 'B'.\n",
            "PERFORM ... THRU",
        ),
        ("MAIN-PARA.\n    GO TO MAIN-PARA.\n", "GO TO"),
    ],
)
def test_unsupported_structure(procedure: str, construct: str) -> None:
    with pytest.raises(UnsupportedConstructError, match="unsupported construct") as info:
        read_paragraphs(program(procedure))
    assert construct in str(info.value)


def test_duplicate_paragraph_name() -> None:
    source = program("A-PARA.\n    DISPLAY 'X'.\nA-PARA.\n    STOP RUN.\n")
    with pytest.raises(PictureError, match="used twice: A-PARA"):
        read_paragraphs(source)


def test_missing_final_period() -> None:
    with pytest.raises(PictureError, match="does not end with"):
        read_paragraphs(program("MAIN-PARA.\n    STOP RUN\n"))
