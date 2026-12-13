from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.cobol.data_division import Token, read_program
from engine.cobol.procedure import read_paragraphs
from engine.pipeline import sample_text
from engine.translate import skeleton_php, skeleton_python
from engine.translate.rule_lines import PHP, PYTHON, Outline, Syntax, condition, outline
from engine.translate.skeleton import Layout, build_layout

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
BODIES = json.loads((Path(__file__).parent / "skeleton_bodies.json").read_text())
RENDERERS = {"python": skeleton_python, "php": skeleton_php}

PROGRAM = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. T.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-IN-REC.
          05 IN-CODE   PIC X(3).
          05 IN-COUNT  PIC 9(3).
       01 WS-I         PIC 9(3) VALUE ZERO.
       01 WS-STEP      PIC 9V9 VALUE 0.5.
       01 WS-TOTAL     PIC S9(5)V99 VALUE ZERO.
       01 WS-NAME      PIC X(5) VALUE SPACES.
       01 WS-FLAG      PIC X VALUE 'N'.
          88 DONE      VALUE 'Y'.
          88 FRESH     VALUE 'N'.
       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM READ-IN
           PERFORM SHOW-I VARYING WS-I FROM 1 BY WS-STEP
                   UNTIL WS-I >= IN-COUNT
           PERFORM VARYING WS-I FROM 10 BY -1 UNTIL DONE
               PERFORM VARYING WS-TOTAL FROM 0 BY 0.25
                       UNTIL WS-TOTAL > 1
                   DISPLAY WS-TOTAL
               END-PERFORM
               SET DONE FRESH TO TRUE
           END-PERFORM
           PERFORM VARYING WS-I FROM 1 BY 1
                   UNTIL WS-I > 3 OR DONE
               DISPLAY WS-I
           END-PERFORM
           STOP RUN.
       READ-IN.
           ACCEPT WS-IN-REC.
       SHOW-I.
           DISPLAY WS-I.
"""


def layout_of(source: str) -> Layout:
    return build_layout(source, read_program(source), read_paragraphs(source))


LAYOUT = layout_of(PROGRAM)


def outline_of(name: str, syntax: Syntax, source: str = PROGRAM) -> Outline | None:
    layout = layout_of(source)
    paragraph = next(p for p in layout.paragraphs if p.name == name)
    return outline(source, paragraph, layout, syntax)


def test_python_outline_translates_accept_set_and_varying() -> None:
    main = outline_of("MAIN-PARA", PYTHON)
    assert main is not None
    assert main.lines == (
        "# PERFORM READ-IN",
        "set_ws_i(1)",
        "while not (ws_i >= in_count):",
        "    show_i()",
        "    set_ws_i(ws_i + ws_step)",
        "set_ws_i(10)",
        "while not done():",
        "    set_ws_total(0)",
        "    while not (ws_total > 1):",
        "        # DISPLAY WS-TOTAL",
        '        set_ws_total(ws_total + Decimal("0.25"))',
        "    set_done()",
        "    set_fresh()",
        "    set_ws_i(ws_i + -1)",
        # OR in the UNTIL: not a simple condition, so the loop stays a comment
        "# PERFORM VARYING WS-I FROM 1 BY 1 UNTIL WS-I > 3 OR DONE",
        "    # DISPLAY WS-I",
        "# END-PERFORM",
        "# STOP RUN",
    )
    read = outline_of("READ-IN", PYTHON)
    assert read is not None and read.lines == ("accept_ws_in_rec()",)


def test_php_outline_uses_bcmath_helpers_and_braces() -> None:
    main = outline_of("MAIN-PARA", PHP)
    assert main is not None
    assert main.lines[1:5] == (
        "set_ws_i(1);",
        "while (!(cmp($ws_i, $in_count) >= 0)) {",
        "    show_i();",
        "    set_ws_i(add($ws_i, $ws_step));",
    )
    assert "    while (!(cmp($ws_total, 1) > 0)) {" in main.lines
    assert "        set_ws_total(add($ws_total, '0.25'));" in main.lines
    assert "while (!done()) {" in main.lines
    assert main.lines.count("}") == 2  # the two outer loops; the inner one is indented


def test_a_paragraph_without_rule_statements_has_no_outline() -> None:
    assert outline_of("SHOW-I", PYTHON) is None


def test_with_test_after_and_after_clauses_stay_comments() -> None:
    source = PROGRAM.replace(
        "PERFORM VARYING WS-I FROM 1 BY 1\n                   UNTIL WS-I > 3 OR DONE",
        "PERFORM WITH TEST AFTER VARYING WS-I\n                   FROM 1 BY 1 UNTIL WS-I > 3",
    )
    main = outline_of("MAIN-PARA", PYTHON, source)
    assert main is not None
    assert "# PERFORM WITH TEST AFTER VARYING WS-I FROM 1 BY 1 UNTIL WS-I > 3" in main.lines


def tokens(text: str) -> tuple[Token, ...]:
    out: list[Token] = []
    for word in text.split(" "):
        out.append(Token(word, 1, literal=word[0] in "'\""))
    return tuple(out)


@pytest.mark.parametrize(
    ("cobol", "python", "php"),
    [
        ("DONE", "done()", "done()"),
        ("NOT DONE", "not done()", "!done()"),
        ("WS-I > IN-COUNT", "ws_i > in_count", "cmp($ws_i, $in_count) > 0"),
        ("WS-I IS NOT GREATER THAN 5", "ws_i <= 5", "cmp($ws_i, 5) <= 0"),
        ("WS-I = ZERO", "ws_i == 0", "cmp($ws_i, 0) === 0"),
        ("WS-I NOT = 1.5", 'ws_i != Decimal("1.5")', "cmp($ws_i, '1.5') !== 0"),
        ("WS-I LESS THAN OR EQUAL TO WS-STEP", "ws_i <= ws_step", "cmp($ws_i, $ws_step) <= 0"),
        ("IN-CODE = 'END'", 'same(in_code, "END")', "same($in_code, 'END')"),
        ("WS-NAME NOT = SPACES", 'not same(ws_name, "")', "!same($ws_name, '')"),
        ("WS-IN-REC = 'END'", 'same(ws_in_rec(), "END")', "same(ws_in_rec(), 'END')"),
        # not simple: rules leave these to the model
        ("WS-NAME > 'A'", None, None),
        ("IN-CODE = 5", None, None),
        ("WS-I > 3 OR DONE", None, None),
        ("UNKNOWN = 1", None, None),
    ],
)
def test_simple_conditions(cobol: str, python: str | None, php: str | None) -> None:
    assert condition(tokens(cobol), LAYOUT, PYTHON) == python
    assert condition(tokens(cobol), LAYOUT, PHP) == php


def test_problems_reports_a_missing_or_reordered_rule_line() -> None:
    main = outline_of("MAIN-PARA", PYTHON)
    assert main is not None
    good = "\n".join(line.replace("# ", "x()  # ") for line in main.lines)
    assert main.problems(good) is None
    missing = good.replace("    set_fresh()\n", "")
    assert "the line `set_fresh()` (rules translated SET DONE FRESH TO TRUE so) is missing" in (
        main.problems(missing) or ""
    )
    swapped = good.replace("    set_done()\n    set_fresh()", "    set_fresh()\n    set_done()")
    assert "`set_fresh()`" in (main.problems(swapped) or "")
    assert "out of order" in (main.problems(swapped) or "")


def test_python_problems_reports_an_increment_moved_out_of_its_loop() -> None:
    main = outline_of("MAIN-PARA", PYTHON)
    assert main is not None
    body = main.text.replace("    set_ws_i(ws_i + ws_step)", "set_ws_i(ws_i + ws_step)")
    message = main.problems(body) or ""
    assert "`set_ws_i(ws_i + ws_step)` must stay inside the loop" in message
    assert "`while not (ws_i >= in_count):`" in message


def test_php_does_not_check_indentation() -> None:
    main = outline_of("MAIN-PARA", PHP)
    assert main is not None
    flat = "\n".join(line.strip().replace("// ", "x(); // ") for line in main.lines)
    assert main.problems(flat) is None


def sample_cases() -> list[tuple[str, str]]:
    return [(s, t) for s in sorted(BODIES) if not s.startswith("_") for t in RENDERERS]


@pytest.mark.parametrize(("sample", "target"), sample_cases())
def test_hand_written_bodies_keep_every_rule_line(sample: str, target: str) -> None:
    """The bodies that pass every case in the sandbox (test_skeleton_sandbox.py) must
    pass the rule-line check too: the rule lines are the right translation."""
    source = sample_text(SAMPLES / sample)
    layout = layout_of(source)
    checked = 0
    for paragraph in layout.paragraphs:
        found = RENDERERS[target].outline(source, paragraph, layout)
        if found is None:
            continue
        body = BODIES[sample][target][paragraph.name]
        assert found.problems(body) is None, paragraph.name
        checked += 1
    assert checked >= 1  # every sample reads its input with ACCEPT


def savings_outline(syntax: Syntax) -> Outline:
    source = (SAMPLES / "02-savings" / "program.cbl").read_text()
    found = outline_of("PROJECT-ACCOUNT", syntax, source)
    assert found is not None
    return found


def test_statements_deleted_instead_of_translated_are_reported() -> None:
    # The reply qwen2.5-coder:3b gave on 2026-12-12: the loop is right, but the six
    # statements before it were deleted with their comments.
    body = "\n".join(
        [
            "set_ws_year(1)",
            "while not (ws_year > in_years):",
            '    set_ws_interest(ws_balance * in_rate / Decimal("100"), rounded=True)',
            '    set_ws_fee(ws_balance * Decimal("0.0015"))',
            "    set_ws_balance(ws_balance + ws_interest - ws_fee)",
            "    set_out_year(ws_year)",
            "    set_out_interest(ws_interest)",
            "    set_out_fee(ws_fee)",
            "    set_out_balance(ws_balance)",
            "    display(ws_year_line())",
            "    set_ws_year(ws_year + 1)",
        ]
    )
    message = savings_outline(PYTHON).problems(body) or ""
    assert message.startswith(
        "the starting body has 6 COBOL statement(s) before `set_ws_year(1)`"
        " (`# ADD 1 TO WS-ACCOUNT`, `# MOVE IN-BALANCE TO WS-BALANCE`,"
    )
    assert "but your body has only 0 line(s) of code there" in message


def test_comments_kept_but_not_translated_count_as_deleted() -> None:
    outline = savings_outline(PHP)
    message = outline.problems(outline.text) or ""
    assert "before `set_ws_year(1);`" in message
    loop_only = outline.text.replace("// ADD", "x(); // ADD").replace("// MOVE", "x(); // MOVE")
    loop_only = loop_only.replace("// DISPLAY WS-HEADER", "x();")
    message = outline.problems(loop_only) or ""
    assert "between `while (!(cmp($ws_year, $in_years) > 0)) {` and" in message


def test_end_lines_and_evaluate_need_no_code() -> None:
    source = (SAMPLES / "01-payroll" / "program.cbl").read_text()
    read = outline_of("READ-EMPLOYEE", PYTHON, source)
    assert read is not None
    # IF and MOVE need a line each; END-IF needs none.
    assert (
        read.problems('accept_ws_in_rec()\nif same(in_name, "END"):\n    set_ws_eof("Y")') is None
    )
    message = read.problems('accept_ws_in_rec()\nset_ws_eof("Y")') or ""
    assert "has 2 COBOL statement(s) after `accept_ws_in_rec()`" in message
