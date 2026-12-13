from __future__ import annotations

from pathlib import Path

import pytest

from engine.cobol.copybooks import (
    MAX_DEPTH,
    CopybookError,
    expand,
    load_library,
    work_files,
)
from engine.cobol.datatypes import PictureError, UnsupportedConstructError
from engine.pipeline import SAMPLES_DIR, Workspace, analyse, sample_copybooks

ORDERS = SAMPLES_DIR / "06-orders"
REC = "       01  REC.\n           05  REC-A PIC X(3).\n"


def program(data: str, procedure: str = "           STOP RUN.") -> str:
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
            "",
        ]
    )


def test_a_program_without_copy_stays_byte_identical() -> None:
    source = program("       01  A PIC X.").replace("\n", "\r\n")
    expanded = expand(source, {"UNUSED": REC})
    assert expanded.text == source
    assert expanded.copybooks == {} and work_files(expanded) == {}


def test_copy_is_replaced_by_the_copybook() -> None:
    expanded = expand(program("           COPY REC."), {"REC": REC})
    assert REC in expanded.text and "COPY" not in expanded.text
    assert expanded.copybooks == {"REC": REC}
    assert expanded.where(5) == "line 1 of copybook REC"
    assert expanded.where(7) == "line 6"  # PROCEDURE DIVISION, after the two copybook lines


def test_names_match_without_case_and_gnucobol_gets_each_spelling() -> None:
    source = program("           COPY rec.\n           COPY Other.")
    expanded = expand(source, {"REC": REC, "OTHER": "       01  B PIC X.\n"})
    assert list(expanded.copybooks) == ["rec", "Other"]
    assert set(work_files(expanded)) == {"rec.cpy", "Other.cpy"}


def test_nested_copybooks_and_their_line_numbers() -> None:
    library = {"OUTER": "      * outer\n           COPY INNER.\n", "INNER": REC}
    expanded = expand(program("           COPY OUTER."), library)
    assert list(expanded.copybooks) == ["OUTER", "INNER"]
    assert expanded.where(5) == "line 1 of copybook OUTER"
    assert expanded.where(6) == "line 1 of copybook INNER"


def test_a_loop_of_copybooks_is_refused() -> None:
    library = {"A": "           COPY B.\n", "B": "           COPY A.\n"}
    with pytest.raises(CopybookError, match="loop: A -> B -> A"):
        expand(program("           COPY A."), library)


def test_nesting_too_deep_is_refused() -> None:
    library = {f"C{i}": f"           COPY C{i + 1}.\n" for i in range(MAX_DEPTH + 1)}
    library[f"C{MAX_DEPTH + 1}"] = REC
    with pytest.raises(CopybookError, match="nested more than"):
        expand(program("           COPY C0."), library)


def test_a_missing_copybook_names_itself_and_where_it_was_copied() -> None:
    with pytest.raises(CopybookError, match=r"copybook CUSTREC not found \(COPY at line 5\)"):
        expand(program("           COPY CUSTREC."), {})
    assert issubclass(CopybookError, PictureError)  # callers report it like a source error


@pytest.mark.parametrize(
    ("line", "construct"),
    [
        ("           COPY REC REPLACING ==A== BY ==B==.", "COPY ... REPLACING"),
        ("           COPY REC OF MYLIB.", "COPY ... OF"),
        ("           COPY REC IN MYLIB.", "COPY ... IN"),
        ("           COPY 'rec.cpy'.", "COPY with a literal name"),
        ("       01  A PIC X. COPY REC.", "COPY in this form"),
        ("           COPY REC", "COPY in this form"),  # the period is on the next line
    ],
)
def test_other_forms_of_copy_are_unsupported(line: str, construct: str) -> None:
    with pytest.raises(UnsupportedConstructError) as caught:
        expand(program(line), {"REC": REC})
    assert caught.value.construct == construct
    assert "line 5" in caught.value.detail


def test_copy_in_comments_and_literals_is_left_alone() -> None:
    source = program(
        "      * COPY REC.\n       01  A PIC X(8) VALUE 'COPY REC'.",
        "           DISPLAY 'COPY REC.'\n           STOP RUN. *> COPY REC.",
    )
    assert expand(source, {}).text == source


def test_a_floating_comment_after_copy_is_allowed() -> None:
    expanded = expand(program("           COPY REC.  *> the record"), {"REC": REC})
    assert expanded.copybooks == {"REC": REC}


def test_free_format_copy() -> None:
    source = ">>SOURCE FORMAT FREE\nDATA DIVISION.\nWORKING-STORAGE SECTION.\nCOPY REC.\n"
    expanded = expand(source, {"REC": "01 REC PIC X.\n"})
    assert "01 REC PIC X." in expanded.text


def test_relocate_rewrites_line_numbers_of_copied_lines() -> None:
    expanded = expand(program("           COPY REC."), {"REC": REC})
    assert expanded.relocate("bad thing; line 6") == "bad thing; line 2 of copybook REC"
    assert expanded.relocate("line 8: oops") == "line 7: oops"


def test_load_library(tmp_path: Path) -> None:
    (tmp_path / "REC.cpy").write_text(REC)
    (tmp_path / "PLAIN").write_text("x")
    (tmp_path / "notes.txt").write_text("not a copybook")
    assert load_library(tmp_path) == {"REC": REC, "PLAIN": "x"}
    assert load_library(tmp_path / "missing") == {}
    (tmp_path / "rec.cob").write_text(REC)
    with pytest.raises(CopybookError, match="more than once"):
        load_library(tmp_path)


def test_invalid_copybook_names_are_refused() -> None:
    for name in ("-REC", "REC-", "A B", "X" * 32, "../etc"):
        with pytest.raises(CopybookError, match="not a valid copybook name"):
            expand(program("       01  A PIC X."), {name: REC})
    with pytest.raises(CopybookError, match="more than once"):
        expand(program("       01  A PIC X."), {"REC": REC, "rec": REC})


# --- through the pipeline ---------------------------------------------------------


def test_the_orders_sample_reads_its_copybooks() -> None:
    source = (ORDERS / "program.cbl").read_text()
    analysis = analyse(source, copybooks=sample_copybooks(ORDERS), with_layout=True)
    assert "ORD-PRICE" in analysis.type_table and "RPT-AMOUNT" in analysis.type_table
    assert analysis.original == source and "COPY" not in analysis.source.replace("COPYed", "")
    assert list(analysis.copybooks_sha256) == ["ORDER-REC", "rpt-line"]
    assert set(analysis.copybook_files) == {"ORDER-REC.cpy", "rpt-line.cpy"}


def test_analysis_of_a_program_without_copybooks_is_unchanged() -> None:
    source = (SAMPLES_DIR / "01-payroll" / "program.cbl").read_text()
    analysis = analyse(source)
    assert analysis.source == analysis.original == source
    assert analysis.copybook_files == {} and analysis.copybooks_sha256 == {}


def test_errors_inside_a_copybook_name_the_copybook() -> None:
    bad = "       01  REC.\n           05  REC-A PIC X(3) COMP-3.\n"
    with pytest.raises(UnsupportedConstructError, match="line 2 of copybook REC"):
        analyse(program("           COPY REC."), copybooks={"REC": bad})
    with pytest.raises(PictureError, match="line 1 of copybook REC"):
        analyse(program("           COPY REC."), copybooks={"REC": "       01  REC PIC 9V9V9.\n"})


def test_errors_in_the_program_keep_its_own_line_numbers() -> None:
    source = program("           COPY REC.\n       01  B PIC X(3) JUSTIFIED.")
    with pytest.raises(UnsupportedConstructError, match="line 6"):
        analyse(source, copybooks={"REC": REC})


def test_the_workspace_gets_the_original_and_its_copybooks(tmp_path: Path) -> None:
    source = (ORDERS / "program.cbl").read_text()
    analysis = analyse(source, copybooks=sample_copybooks(ORDERS))
    workspace = Workspace("orders", tmp_path)
    workspace.write_program(analysis)
    assert (workspace.dir / "program.cbl").read_text() == source
    books = workspace.dir / "copybooks"
    assert sorted(p.name for p in books.iterdir()) == ["ORDER-REC.cpy", "rpt-line.cpy"]
    workspace.write_program(analyse((SAMPLES_DIR / "01-payroll" / "program.cbl").read_text()))
    assert not books.exists()  # a program without copybooks gets no stale ones
