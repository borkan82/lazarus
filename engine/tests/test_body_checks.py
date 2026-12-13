from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.cobol.data_division import read_program
from engine.cobol.procedure import read_paragraphs
from engine.llm.prompts import load_prompt
from engine.pipeline import sample_text
from engine.translate import skeleton_php, skeleton_python
from engine.translate.body_checks import blank_literals, php_problems, python_problems
from engine.translate.skeleton import Layout, build_layout

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
ALL_SAMPLES = sorted(p.name for p in SAMPLES.iterdir() if (p / "program.cbl").is_file())
BODIES = json.loads((Path(__file__).parent / "skeleton_bodies.json").read_text())


def sample(name: str) -> Layout:
    source = sample_text(SAMPLES / name)
    return build_layout(source, read_program(source), read_paragraphs(source))


PAYROLL, SAVINGS, INVOICE = sample("01-payroll"), sample("02-savings"), sample("03-invoice")


@pytest.mark.parametrize("name", ALL_SAMPLES)
def test_the_hand_written_bodies_pass_every_check(name: str) -> None:
    layout = sample(name)
    for paragraph, body in BODIES[name]["python"].items():
        assert skeleton_python.check_body(body, layout) is None, paragraph
    for paragraph, body in BODIES[name]["php"].items():
        assert skeleton_php.check_body(body, layout) is None, paragraph


# The four mistakes qwen2.5-coder:3b made in the first paragraph-mode run.


def test_an_argument_to_a_set_condition_helper() -> None:
    body = 'accept_ws_in_rec()\nif same(in_code, "END"):\n    set_end_of_input("Y")'
    message = python_problems(body, INVOICE) or ""
    assert message.startswith(
        'line 3 of the body (`set_end_of_input("Y")`): set_end_of_input() takes no argument'
    )
    assert "SET END-OF-INPUT TO TRUE is set_end_of_input()" in message
    assert "takes no argument" in (php_problems("set_end_of_input('Y');", INVOICE) or "")


def test_php_arithmetic_operators_on_numbers() -> None:
    body = (
        "set_ws_gross(mul($ws_reg_hours, $in_rate) + mul($ws_ot_hours, $in_rate, '1.5'),"
        " rounded: true);"
    )
    message = php_problems(body, PAYROLL) or ""
    assert message.startswith(
        "line 1 of the body (`set_ws_gross(mul($ws_reg_hours, $in_rate) + mul("
    )
    assert "…`): + on numbers" in message  # a long line is cut
    assert "add(mul($a, $b), mul($c, $d))" in message
    for bad in ("set_ws_count($ws_count + 1);", "set_x('1.5' * $a);", "$a = $b / 100;"):
        assert "on numbers" in (php_problems(bad, PAYROLL) or ""), bad


def test_php_group_read_as_a_variable() -> None:
    body = "accept_ws_in_rec();\nif (same($ws_in_rec, 'END')) {\n    set_ws_eof('Y');\n}"
    message = php_problems(body, SAVINGS) or ""
    assert message == (
        "line 2 of the body (`if (same($ws_in_rec, 'END')) {`):"
        " $ws_in_rec is not a variable: call the group, ws_in_rec()"
    )
    assert "call the group, ws_in_rec()" in (php_problems("display($_ws_in_rec);", SAVINGS) or "")


def test_python_function_used_without_calling_it() -> None:
    message = python_problems("while not end_of_input:\n    read_line()", INVOICE) or ""
    assert message == (
        "line 1 of the body (`while not end_of_input:`):"
        " end_of_input is a function, not a variable: call it, end_of_input()"
    )
    group = python_problems('if same(ws_in_rec, "END"):\n    set_ws_eof("Y")', SAVINGS) or ""
    assert "ws_in_rec is a group, not a variable: call it, ws_in_rec()" in group
    assert python_problems("read_line", INVOICE)  # a paragraph named but not called


# Other checks.


def test_set_function_without_a_value() -> None:
    assert "set_ws_eof() needs the value" in (python_problems("set_ws_eof()", PAYROLL) or "")
    assert "set_ws_eof() needs the value" in (php_problems("set_ws_eof();", PAYROLL) or "")


def test_assigning_to_a_data_item() -> None:
    message = python_problems("ws_count += 1", PAYROLL) or ""
    assert "never assign to ws_count with +=; change it only with set_ws_count(...)" in message
    assert "never assign to $ws_eof with =" in (php_problems("$ws_eof = 'Y';", PAYROLL) or "")
    assert python_problems("if ws_count == 1:\n    stop_run()", PAYROLL) is None
    assert php_problems("if (cmp($ws_count, 1) === 0) {\n    stop_run();\n}", PAYROLL) is None


def test_php_unknown_variables_and_locals() -> None:
    message = php_problems("display($total);", PAYROLL) or ""
    assert "$total is not defined" in message
    local = "$label = 'TOTAL';\nset_out_name($label);\nforeach ([1, 2] as $n) {\n    stop_run();\n}"
    assert php_problems(local, PAYROLL) is None


def test_text_and_comments_never_trigger_a_check() -> None:
    python = 'display("ws_count = 1 + end_of_input")  # set_ws_eof() + $x'
    assert python_problems(python, INVOICE) is None
    php = "display('A + B', \"$x - 1\"); // $ws_count + 1\n/* set_ws_eof()\n */ stop_run();"
    assert php_problems(php, INVOICE) is None


def test_php_operators_that_are_not_arithmetic() -> None:
    ok = (
        "if (cmp($ws_count, -1) > 0 && !same($ws_eof, 'Y')) {\n"
        "    display('A' . 'B', show_ws_count());\n"
        "}\n"
        "set_ws_count(sub($ws_count, '-2.5'));"
    )
    assert php_problems(ok, PAYROLL) is None


def test_several_problems_are_reported_once_each_in_line_order() -> None:
    body = "set_ws_eof();\nset_ws_count($ws_count + 1);\nset_ws_eof();"
    message = php_problems(body, PAYROLL) or ""
    assert message.index("line 1") < message.index("line 2") < message.index("line 3")
    assert message.count("; line") == 2


def test_blank_literals_keeps_lines_and_shapes() -> None:
    code = "a('x\\'y', \"z\")  # c\n/* one\ntwo */ b()"
    assert blank_literals(code, hash_comments=True, slash_comments=True) == (
        "a('', \"\")  \n\n b()"
    )


FXCONV = sample("05-fxconv")


def test_php_float_literals() -> None:
    message = php_problems("if (same($in_ccy, 'EUR')) {\n    set_ws_rate(1.0850);\n}", FXCONV)
    assert message == (
        "line 2 of the body (`set_ws_rate(1.0850);`):"
        " 1.0850 is a float. Write a decimal constant as a string,"
        " '1.0850'; floats are never used for numbers"
    )
    assert "0.015 is a float" in (php_problems("set_ws_fee(mul($ws_usd, 0.015));", FXCONV) or "")
    ok = "set_ws_rate('1.0850');\nset_ws_count(add($ws_count, 1));\ndisplay('RATE 1.5');"
    assert php_problems(ok, FXCONV) is None


def test_same_used_on_a_number() -> None:
    body = 'if same(ws_rate, Decimal("0")):\n    set_ws_rejected(ws_rejected + 1)'
    message = python_problems(body, FXCONV) or ""
    assert message == (
        'line 1 of the body (`if same(ws_rate, Decimal("0")):`):'
        " same() compares text, but ws_rate is a number:"
        " compare numbers with == < > <= >=, e.g. if ws_rate == 0:"
    )
    assert "but 0 is a number" in (python_problems("if same(in_ccy, 0):\n    x()", FXCONV) or "")
    php = php_problems("if (same($ws_rate, '0')) {\n    stop_run();\n}", FXCONV) or ""
    assert "but $ws_rate is a number: compare numbers with cmp()" in php
    # Text items, groups and edited items are text: same() is right for them.
    assert (
        python_problems('if same(in_ccy, "END") or same(ws_in_rec(), "X"):\n    x()', FXCONV)
        is None
    )
    assert php_problems("if (same($out_usd, '')) {\n    stop_run();\n}", FXCONV) is None


def test_an_error_quotes_the_line_as_written_once_per_line() -> None:
    # Job 7 (02-savings, PHP): told only "call the group, ws_in_rec()", the model
    # changed line 1; the quoted line shows which one is meant.
    body = (
        "set_ws_in_rec(ws_in_rec());\n"
        "if (same($ws_in_rec, 'END') || same($ws_in_rec, 'STOP')) {\n"
        "    set_ws_eof('Y');\n"
        "}"
    )
    message = php_problems(body, SAVINGS) or ""
    assert message == (
        "line 2 of the body (`if (same($ws_in_rec, 'END') || same($ws_in_rec, 'STOP')) {`):"
        " $ws_in_rec is not a variable: call the group, ws_in_rec()"
    ), "string literals are quoted as written, and the line only once"


def test_two_problems_on_one_line_share_one_quote() -> None:
    message = php_problems("set_ws_year($ws_in_rec + 1);", SAVINGS) or ""
    assert message.startswith("line 1 of the body (`set_ws_year($ws_in_rec + 1);`): ")
    assert message.count("line 1 of the body") == 1
    assert "+ on numbers" in message and "call the group, ws_in_rec()" in message


def test_python_for_loop_over_a_data_item() -> None:
    # Job 6 (02-savings, Python) passed with this loop: it sets ws_year without
    # set_ws_year(), so the value does not wrap at PIC 99 as COBOL's does.
    body = "for ws_year in range(1, in_years + 1):\n    set_out_year(ws_year)"
    message = python_problems(body, SAVINGS) or ""
    assert message.startswith(
        "line 1 of the body (`for ws_year in range(1, in_years + 1):`):"
        " never use ws_year as a for loop variable"
    )
    assert "set_ws_year(start), then a while loop" in message
    comprehension = "display(*[ws_year for ws_year in range(3)])"
    assert "never use ws_year as a for loop" in (python_problems(comprehension, SAVINGS) or "")
    pair = "for (i, ws_year) in enumerate(x):\n    pass"
    assert "never use ws_year as a for loop" in (python_problems(pair, SAVINGS) or "")
    assert "never assign to ws_year with :=" in (
        python_problems("if (ws_year := 1):\n    pass", SAVINGS) or ""
    )


def test_python_for_loop_over_a_local_name_is_allowed() -> None:
    assert python_problems("for i in range(3):\n    set_ws_year(ws_year + 1)", SAVINGS) is None
    assert python_problems('display("for ws_year in x")', SAVINGS) is None  # in a string


VARYING_EXAMPLE = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. SQUARES.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  IN-COUNT           PIC 99.
       01  WS-I               PIC 99.
       01  WS-SQUARE          PIC 9(4).
       01  WS-ROW.
           05  OUT-I          PIC Z9.
           05  OUT-SQUARE     PIC ZZZ9.
       PROCEDURE DIVISION.
       PRINT-TABLE.
           PERFORM VARYING WS-I FROM 1 BY 1
                   UNTIL WS-I > IN-COUNT
               COMPUTE WS-SQUARE = WS-I * WS-I
               MOVE WS-I TO OUT-I
               MOVE WS-SQUARE TO OUT-SQUARE
               DISPLAY WS-ROW
           END-PERFORM.
"""


@pytest.mark.parametrize("language", ["python", "php"])
def test_the_perform_varying_example_in_the_prompt_passes_the_checks(language: str) -> None:
    template = load_prompt(f"translate_paragraph_{language}").template
    assert "PERFORM VARYING WS-I FROM 1 BY 1" in template
    example = template.split(f"```{language}\n")[-1].split("```", 1)[0]
    assert example.startswith("set_ws_i(1)")
    layout = build_layout(
        VARYING_EXAMPLE, read_program(VARYING_EXAMPLE), read_paragraphs(VARYING_EXAMPLE)
    )
    check = skeleton_python.check_body if language == "python" else skeleton_php.check_body
    assert check(example.rstrip("\n"), layout) is None


SET_TO_TRUE_EXAMPLE = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. ORDERS.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-ORDER-REC.
           05  ORD-CODE       PIC X(3).
           05  ORD-QTY        PIC 9(3).
       01  WS-FLAG            PIC X VALUE 'N'.
           88  NO-MORE-ORDERS VALUE 'Y'.
       PROCEDURE DIVISION.
       READ-ORDER.
           ACCEPT WS-ORDER-REC
           IF ORD-CODE = 'END'
               SET NO-MORE-ORDERS TO TRUE
           END-IF.
"""


@pytest.mark.parametrize("language", ["python", "php"])
def test_the_set_to_true_example_in_the_prompt_passes_the_checks(language: str) -> None:
    template = load_prompt(f"translate_paragraph_{language}").template
    heading = "`def read_order():`" if language == "python" else "`function read_order(): void`"
    after = template.split(f"Body of {heading}", 1)[1]
    example = after.split(f"```{language}\n", 1)[1].split("```", 1)[0]
    assert example.startswith("accept_ws_order_rec()") and "set_no_more_orders()" in example
    layout = build_layout(
        SET_TO_TRUE_EXAMPLE,
        read_program(SET_TO_TRUE_EXAMPLE),
        read_paragraphs(SET_TO_TRUE_EXAMPLE),
    )
    check = skeleton_python.check_body if language == "python" else skeleton_php.check_body
    assert check(example.rstrip("\n"), layout) is None
    # The mistakes it is there for are refused.
    wrong = "set_no_more_orders(True)" if language == "python" else "set_no_more_orders(true);"
    assert "takes no argument" in (check(wrong, layout) or "")
