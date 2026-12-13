from __future__ import annotations

from pathlib import Path

import pytest

from engine.cobol.data_division import read_program
from engine.cobol.procedure import read_paragraphs
from engine.pipeline import sample_text
from engine.translate.expression_checks import (
    answer_from,
    php_answer_problems,
    python_answer_problems,
)
from engine.translate.planner import PHP, PYTHON, Hole, Plan, PlanSyntax, plan
from engine.translate.skeleton import Layout, build_layout

SAMPLES = Path(__file__).resolve().parents[2] / "samples"

PROGRAM = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. T.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-REC.
          05 IN-CODE   PIC X(3).
          05 IN-QTY    PIC 9(3).
       01 WS-A         PIC S9(3)V99 VALUE ZERO.
       01 WS-B         PIC 9(3) VALUE ZERO.
       01 WS-N         PIC 9(3) VALUE ZERO.
       01 OUT-AMT      PIC ZZ9.99.
       01 WS-TXT       PIC X(8) VALUE SPACES.
       01 WS-FLAG      PIC X VALUE 'N'.
          88 DONE      VALUE 'Y'.
       PROCEDURE DIVISION.
       MAIN-PARA.
           STOP RUN.
       OTHER-PARA.
           CONTINUE.
"""


def layout_of(source: str) -> Layout:
    return build_layout(source, read_program(source), read_paragraphs(source))


def plan_of(body: str, syntax: PlanSyntax = PYTHON) -> Plan | None:
    source = PROGRAM.replace("           STOP RUN.\n", body)
    layout = layout_of(source)
    return plan(source, layout.paragraphs[0], layout, syntax)


def test_compute_becomes_a_hole_with_its_names_and_numbers() -> None:
    found = plan_of("           COMPUTE WS-A ROUNDED = (WS-B + IN-QTY) * 1.5.\n")
    assert found is not None
    assert found.shown == "set_ws_a(<EXPRESSION>, rounded=True)"
    (hole,) = found.holes
    assert hole.kind == "expression"
    assert hole.cobol == "(WS-B + IN-QTY) * 1.5"
    assert hole.names == ("ws_b", "in_qty")
    assert hole.literals == ("1.5",)
    assert hole.line == "set_ws_a(<EXPRESSION>, rounded=True)"
    assert found.render(["x"]) == "set_ws_a(x, rounded=True)"


def test_a_condition_that_is_not_simple_is_a_hole_shown_in_its_line() -> None:
    body = (
        "           IF WS-B > 1 AND DONE\n"
        "               DISPLAY 'X' WS-B\n"
        "           ELSE\n"
        "               CONTINUE\n"
        "           END-IF.\n"
    )
    found = plan_of(body)
    assert found is not None
    assert found.shown.splitlines() == [
        "if <CONDITION>:",
        '    display("X", show_ws_b())',
        "else:",
        "    pass",
    ]
    (hole,) = found.holes
    assert (hole.kind, hole.line, hole.names, hole.calls) == (
        "condition",
        "if <CONDITION>:",
        ("ws_b",),
        ("done",),
    )
    php = plan_of(body, PHP)
    assert php is not None
    assert php.shown.splitlines() == [
        "if (<CONDITION>) {",
        "    display('X', show_ws_b());",
        "} else {",
        "}",
    ]


def test_loops_and_evaluate() -> None:
    body = (
        "           PERFORM OTHER-PARA UNTIL DONE\n"
        "           PERFORM UNTIL WS-B > 3\n"
        "               EVALUATE IN-CODE\n"
        "                   WHEN 'A'\n"
        "                   WHEN 'B'\n"
        "                       ADD 1 TO WS-B\n"
        "                   WHEN OTHER\n"
        "                       MULTIPLY 2 BY WS-B\n"
        "               END-EVALUATE\n"
        "           END-PERFORM\n"
        "           DIVIDE WS-A BY WS-N GIVING WS-B ROUNDED.\n"
    )
    found = plan_of(body)
    assert found is not None
    assert found.shown.splitlines() == [
        "while not done():",
        "    other_para()",
        "while not (ws_b > 3):",
        '    if (same(in_code, "A")) or (same(in_code, "B")):',
        "        set_ws_b(ws_b + 1)",
        "    else:",
        "        set_ws_b(ws_b * 2)",
        "set_ws_b(ws_a / ws_n, rounded=True)",
    ]
    php = plan_of(body, PHP)
    assert php is not None
    assert php.shown.splitlines()[-1] == "set_ws_b(div($ws_a, $ws_n), rounded: true);"
    assert "        set_ws_b(mul($ws_b, 2));" in php.shown.splitlines()


@pytest.mark.parametrize(
    "body",
    [
        "           PERFORM OTHER-PARA 3 TIMES.\n",
        "           MOVE WS-A TO WS-TXT.\n",
        "           COMPUTE WS-A WS-B = 1.\n",
        "           COMPUTE OUT-AMT ROUNDED = WS-A / 3.\n",
        "           DIVIDE WS-A BY WS-N GIVING WS-B REMAINDER WS-N.\n",
        "           DIVIDE 7 BY 2 GIVING WS-B.\n",
        "           DISPLAY WS-TXT UPON CONSOLE.\n",
        "           EVALUATE WS-B WHEN 1 THRU 3 CONTINUE END-EVALUATE.\n",
        "           PERFORM WITH TEST AFTER UNTIL DONE CONTINUE END-PERFORM.\n",
        "           COMPUTE WS-A = WS-TXT + 1.\n",
    ],
)
def test_what_the_planner_does_not_know_falls_back(body: str) -> None:
    assert plan_of(body) is None


@pytest.mark.parametrize("sample", sorted(p.name for p in SAMPLES.iterdir() if p.is_dir()))
def test_every_sample_paragraph_has_a_plan(sample: str) -> None:
    source = sample_text(SAMPLES / sample)
    layout = layout_of(source)
    for paragraph in layout.paragraphs:
        for syntax in (PYTHON, PHP):
            assert plan(source, paragraph, layout, syntax) is not None, paragraph.name


HOLE = Hole(
    "expression",
    "WS-REG-HOURS * IN-RATE + WS-OT-HOURS * IN-RATE * 1.5",
    "COMPUTE WS-GROSS ROUNDED = ...",
    "set_ws_gross(<EXPRESSION>, rounded=True)",
    ("ws_reg_hours", "in_rate", "ws_ot_hours"),
    (),
    ("1.5",),
)


def test_a_reply_that_repeats_the_line_is_cut_back() -> None:
    expression = 'ws_reg_hours * in_rate + ws_ot_hours * in_rate * Decimal("1.5")'
    reply = f"set_ws_gross({expression}, rounded=True)"
    assert (
        answer_from(reply, HOLE)
        == 'ws_reg_hours * in_rate + ws_ot_hours * in_rate * Decimal("1.5")'
    )
    assert answer_from("  a + b ;\n", HOLE) == "a + b"


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ('ws_reg_hours * in_rate + ws_ot_hours * in_rate * Decimal("1.5")', None),
        ('ws_reg_hours * in_rate + ws_ot_hours * in_rate * Decimal("1.50")', None),
        ("ws_reg_hours * in_rate + ws_ot_hours * in_rate * 1.5", "1.5 is a float"),
        ('ws_reg_hours * in_rate + in_rate * Decimal("1.5")', "ws_ot_hours (WS-OT-HOURS)"),
        ("ws_reg_hours * in_rate + ws_ot_hours * in_rate", "the number 1.5"),
        ('ws_gross + ws_reg_hours * in_rate * ws_ot_hours * Decimal("1.5")', "ws_gross is not"),
        ("set_ws_gross(1)", "set_ws_gross() cannot be called"),
        ("ws_reg_hours *", "is not one Python expression"),
        ('ws_reg_hours > in_rate * ws_ot_hours * Decimal("1.5")', "not a comparison"),
    ],
)
def test_python_answers(answer: str, problem: str | None) -> None:
    found = python_answer_problems(answer, HOLE)
    if problem is None:
        assert found is None
    else:
        assert found is not None and problem in found, found


PHP_HOLE = Hole(
    "expression",
    "WS-BALANCE * IN-RATE / 100",
    "COMPUTE WS-INTEREST ROUNDED = ...",
    "set_ws_interest(<EXPRESSION>, rounded: true);",
    ("ws_balance", "in_rate"),
    (),
    ("100",),
)


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ("div(mul($ws_balance, $in_rate), 100)", None),
        ("div(mul($ws_balance, $in_rate), '100')", None),
        ("mul($ws_balance, $in_rate, '100')", None),  # wrong, but only a run can tell
        ("$ws_balance * $in_rate / 100", "* on numbers"),
        ("div(mul($ws_balance, $in_rate), 100.0)", "100.0 is a float"),
        ("div($ws_balance, $in_rate, 100)", "div() takes exactly two arguments"),
        ("div(mul($ws_balance, $in_rate), 100", "parentheses"),
        ("div(mul($ws_balance, $ws_rate), 100)", "$ws_rate is not"),
        ("round(mul($ws_balance, $in_rate), 100)", "round() cannot be called"),
    ],
)
def test_php_answers(answer: str, problem: str | None) -> None:
    found = php_answer_problems(answer, PHP_HOLE)
    if problem is None:
        assert found is None
    else:
        assert found is not None and problem in found, found
