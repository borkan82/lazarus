from __future__ import annotations

import textwrap
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from engine.cobol.data_division import read_program
from engine.cobol.procedure import read_paragraphs
from engine.llm.ollama_client import Generation
from engine.llm.prompts import load_prompt
from engine.translate import skeleton_python
from engine.translate.paragraph_mode import ExpressionPrompts, cobol_left_in, paragraph_proposer
from engine.translate.repair_loop import (
    STOP_IDENTICAL,
    STOP_PASSED,
    STOP_SAME_PROMPT,
    Case,
    LoopResult,
    run_until_equivalent,
)
from engine.translate.skeleton import build_layout
from engine.verify.sandbox import RunResult

SOURCE = (
    Path(__file__).resolve().parents[2] / "samples" / "01-payroll" / "program.cbl"
).read_text()
LAYOUT = build_layout(SOURCE, read_program(SOURCE), read_paragraphs(SOURCE))
NAMES = [p.name for p in LAYOUT.paragraphs]  # MAIN-PARA, READ-EMPLOYEE, CALC-PAY, PRINT-LINE
CASE = Case("01-basic", b"IN\n", b"OUT\n")


def reply(body: str) -> Generation:
    return Generation(f"```python\n{body}\n```", "m", 100, 10, 0.5)


class Model:
    """Answers each prompt with the next reply for the paragraph it names.

    READ-EMPLOYEE starts with ACCEPT WS-IN-REC, which rules translate, then an IF:
    unless ``keep_rule_lines`` is False, its replies keep the rule line and the IF
    around the given body, as the rule-line check wants.
    """

    def __init__(
        self, replies: dict[str, list[Generation]], *, keep_rule_lines: bool = True
    ) -> None:
        self.replies = replies
        self.keep_rule_lines = keep_rule_lines
        self.asked: list[str] = []

    def __call__(self, prompt: str) -> Generation:
        for name in NAMES:
            function = name.lower().replace("-", "_")
            if f"body of `def {function}():`" in prompt.split("## Your paragraph")[-1]:
                self.asked.append(name)
                self.last_prompt = prompt
                queue = self.replies[name]
                answer = queue.pop(0) if len(queue) > 1 else queue[0]
                if name == "READ-EMPLOYEE" and self.keep_rule_lines:
                    return _with_accept(answer)
                return answer
        raise AssertionError("prompt names no paragraph")


def _with_accept(answer: Generation) -> Generation:
    fence = "```python\n"
    text = answer.text
    fenced = text.startswith(fence)
    code = text[len(fence) :].split("```")[0] if fenced else text
    code = READ_PREFIX + textwrap.indent(code.strip("\n"), "    ") + "\n"
    return replace(answer, text=f"{fence}{code}```" if fenced else code)


READ_PREFIX = 'accept_ws_in_rec()\nif same(in_name, "END"):\n'


def run_loop(
    model: Model, runner: Callable[[str, bytes], RunResult], max_attempts: int = 3
) -> LoopResult:
    propose = paragraph_proposer(
        layout=LAYOUT,
        source=SOURCE,
        renderer=skeleton_python,
        languages=("python",),
        task_prompt=load_prompt("translate_paragraph_python"),
        repair_prompt=load_prompt("repair_paragraph_python"),
        rule_lines_prompt=load_prompt("paragraph_rule_lines_python"),
        generate=model,
    )
    return run_until_equivalent(
        propose=propose,
        cases=[CASE],
        run=runner,
        max_attempts=max_attempts,
    )


def good_model() -> Model:
    return Model({name: [reply(f"step_{i}()")] for i, name in enumerate(NAMES)})


def test_first_attempt_translates_every_paragraph_into_the_skeleton() -> None:
    model = good_model()
    result = run_loop(model, lambda code, stdin: RunResult(b"OUT\n", b"", 0))
    assert result.stop_reason == STOP_PASSED
    assert model.asked == NAMES
    attempt = result.final
    assert [part.paragraph for part in attempt.parts] == NAMES
    assert attempt.generation.output_tokens == 40
    assert attempt.code is not None
    assert "def calc_pay():" in attempt.code and "    step_2()" in attempt.code
    assert "## CALC-PAY" in attempt.generation.text


def test_a_crash_repairs_only_the_paragraph_it_points_to() -> None:
    model = Model(
        {
            **{name: [reply("ok()")] for name in NAMES},
            "CALC-PAY": [reply("broken()"), reply("fixed()")],
        }
    )

    def runner(code: str, stdin: bytes) -> RunResult:
        if "broken()" not in code:
            return RunResult(b"OUT\n", b"", 0)
        line = next(i for i, text in enumerate(code.splitlines(), 1) if "broken()" in text)
        stderr = f'  File "/w/translated.py", line {line}, in calc_pay\nNameError: broken\n'
        return RunResult(b"", stderr.encode(), 1)

    result = run_loop(model, runner)
    assert result.passed
    assert model.asked == [*NAMES, "CALC-PAY"]
    repair = result.final
    assert [part.paragraph for part in repair.parts] == ["CALC-PAY"]
    assert repair.prompt_label == "repair_paragraph_python@v2"
    assert "broken()" in model.last_prompt  # the previous body is shown
    assert "NameError: broken" in model.last_prompt  # and the error


def test_wrong_output_repairs_every_paragraph_and_stops_when_nothing_changes() -> None:
    model = good_model()
    result = run_loop(model, lambda code, stdin: RunResult(b"WRONG\n", b"", 0))
    assert result.stop_reason == STOP_IDENTICAL
    assert model.asked == NAMES + NAMES
    assert "+WRONG" in model.last_prompt


def test_an_unusable_reply_is_not_run_and_only_that_paragraph_is_asked_again() -> None:
    model = Model(
        {
            **{name: [reply("ok()")] for name in NAMES},
            "PRINT-LINE": [
                Generation("x " * 50, "m", 1, 2048, 9.0, truncated=True),
                reply("fixed()"),
            ],
        }
    )
    runs: list[str] = []

    def runner(code: str, stdin: bytes) -> RunResult:
        runs.append(code)
        return RunResult(b"OUT\n", b"", 0)

    result = run_loop(model, runner)
    first = result.attempts[0]
    assert first.code is None and first.runs == []
    assert "paragraph PRINT-LINE: the reply was cut off" in (first.extract_error or "")
    assert model.asked == [*NAMES, "PRINT-LINE"]
    assert result.passed and len(runs) == 1
    assert "fixed()" in runs[0] and "ok()" in runs[0]


def test_bare_code_without_a_fence_is_accepted() -> None:
    model = Model({name: [Generation("done()", "m", 1, 1, 0.1)] for name in NAMES})
    result = run_loop(model, lambda code, stdin: RunResult(b"OUT\n", b"", 0))
    assert result.passed
    assert "    done()" in (result.final.code or "")


def test_cobol_words_left_in_a_body_are_reported_precisely() -> None:
    assert cobol_left_in("read_line()\nwhile not end_of_input():\n    price_line()") is None
    assert cobol_left_in("compute_total()\nmoved = 1") is None
    message = cobol_left_in("x()\n    perform read_line()") or ""
    assert message.startswith("line 2 of the body still has the COBOL word PERFORM")
    assert "PERFORM P is just the call p()" in message
    assert "EVALUATE" in (cobol_left_in("evaluate True\n  when x") or "")
    assert "move function" in (cobol_left_in("move($a, $b);") or "")
    assert "STOP RUN" in (cobol_left_in("STOP  RUN") or "")


def test_a_body_with_cobol_left_is_not_run_and_is_shown_back() -> None:
    model = Model(
        {
            **{name: [reply("ok()")] for name in NAMES},
            "MAIN-PARA": [reply("perform read_employee()"), reply("read_employee()")],
        }
    )
    runs: list[str] = []

    def runner(code: str, stdin: bytes) -> RunResult:
        runs.append(code)
        return RunResult(b"OUT\n", b"", 0)

    result = run_loop(model, runner)
    assert result.attempts[0].runs == []
    assert model.asked == [*NAMES, "MAIN-PARA"]
    assert "perform read_employee()" in model.last_prompt  # the rejected body is shown
    assert "still has the COBOL word PERFORM" in model.last_prompt
    assert result.passed and len(runs) == 1


def test_a_body_that_fails_a_rule_check_is_not_run_and_is_shown_back() -> None:
    model = Model(
        {
            **{name: [reply("ok()")] for name in NAMES},
            "READ-EMPLOYEE": [reply("set_ws_eof()"), reply('set_ws_eof("Y")')],
        }
    )
    runs: list[str] = []

    def runner(code: str, stdin: bytes) -> RunResult:
        runs.append(code)
        return RunResult(b"OUT\n", b"", 0)

    result = run_loop(model, runner)
    assert result.attempts[0].runs == []
    assert model.asked == [*NAMES, "READ-EMPLOYEE"]
    assert "set_ws_eof() needs the value to store" in model.last_prompt
    assert result.passed and len(runs) == 1


def test_a_rejected_body_returned_unchanged_stops_the_loop_early() -> None:
    model = Model(
        {
            **{name: [reply("ok()")] for name in NAMES},
            "READ-EMPLOYEE": [reply("set_ws_eof()")],
        }
    )

    def runner(code: str, stdin: bytes) -> RunResult:
        raise AssertionError("a rejected body is never run")

    result = run_loop(model, runner, max_attempts=5)
    assert result.stop_reason == STOP_IDENTICAL
    assert len(result.attempts) == 2  # attempt 1 had every paragraph, attempt 2 only one
    assert model.asked == [*NAMES, "READ-EMPLOYEE"]


def test_a_repair_that_changes_a_paragraph_keeps_going() -> None:
    model = Model(
        {
            **{name: [reply("ok()")] for name in NAMES},
            "READ-EMPLOYEE": [reply("set_ws_eof()"), reply("set_ws_eof( )"), reply("x()")],
        }
    )
    runs: list[str] = []

    def runner(code: str, stdin: bytes) -> RunResult:
        runs.append(code)
        return RunResult(b"OUT\n", b"", 0)

    result = run_loop(model, runner, max_attempts=5)
    assert result.passed and len(result.attempts) == 3 and len(runs) == 1


def test_an_unusable_paragraph_that_would_get_the_same_prompt_stops_before_asking() -> None:
    # Job 7 (02-savings, PHP): one rejected paragraph changed a line that was not the
    # problem, the other came back unchanged. Its next prompt would be identical, so its
    # reply would be too, and no third attempt can pass: nothing more is asked.
    model = Model(
        {
            **{name: [reply("ok()")] for name in NAMES},
            "READ-EMPLOYEE": [
                reply("# a\nset_ws_eof()"),
                reply("# b\nset_ws_eof()"),
                reply("# c\nset_ws_eof()"),
            ],
            "CALC-PAY": [reply("set_ws_eof()")],
        }
    )

    def runner(code: str, stdin: bytes) -> RunResult:
        raise AssertionError("a rejected body is never run")

    result = run_loop(model, runner, max_attempts=5)
    assert result.stop_reason == STOP_SAME_PROMPT
    assert len(result.attempts) == 2
    assert model.asked == [*NAMES, "READ-EMPLOYEE", "CALC-PAY"]
    assert result.stop_detail is not None
    assert "paragraph CALC-PAY would get the same prompt" in result.stop_detail
    assert "READ-EMPLOYEE" not in result.stop_detail


def test_a_repair_whose_prompts_would_all_repeat_stops_before_asking() -> None:
    # The same body, once fenced and once bare: the replies differ, the next prompt does not.
    model = Model(
        {
            **{name: [reply("ok()")] for name in NAMES},
            "CALC-PAY": [reply("broken()"), Generation("broken()", "m", 100, 10, 0.5)],
        }
    )

    def runner(code: str, stdin: bytes) -> RunResult:
        line = next(i for i, text in enumerate(code.splitlines(), 1) if "broken()" in text)
        stderr = f'  File "/w/translated.py", line {line}, in calc_pay\nNameError: broken\n'
        return RunResult(b"", stderr.encode(), 1)

    result = run_loop(model, runner, max_attempts=5)
    assert result.stop_reason == STOP_SAME_PROMPT
    assert len(result.attempts) == 2
    assert model.asked == [*NAMES, "CALC-PAY"]
    assert "every paragraph asked for again (CALC-PAY)" in (result.stop_detail or "")


def test_a_usable_paragraph_with_a_repeated_prompt_does_not_stop_the_others() -> None:
    model = Model(
        {
            **{name: [reply("ok()")] for name in NAMES},
            "MAIN-PARA": [reply("a()"), reply("b()"), reply("fixed()")],
        }
    )

    def runner(code: str, stdin: bytes) -> RunResult:
        return RunResult(b"OUT\n" if "fixed()" in code else b"WRONG\n", b"", 0)

    result = run_loop(model, runner, max_attempts=5)
    assert result.passed and len(result.attempts) == 3
    assert result.stop_detail is None


def test_only_a_paragraph_with_rule_lines_gets_a_starting_body() -> None:
    model = good_model()
    prompts: dict[str, str] = {}

    def generate(prompt: str) -> Generation:
        answer = model(prompt)
        prompts[model.asked[-1]] = prompt
        return answer

    propose = paragraph_proposer(
        layout=LAYOUT,
        source=SOURCE,
        renderer=skeleton_python,
        languages=("python",),
        task_prompt=load_prompt("translate_paragraph_python"),
        repair_prompt=load_prompt("repair_paragraph_python"),
        rule_lines_prompt=load_prompt("paragraph_rule_lines_python"),
        generate=generate,
    )
    propose(None)
    read = prompts["READ-EMPLOYEE"]
    assert "## Start from this body" in read
    assert "```python\naccept_ws_in_rec()\n# IF IN-NAME = 'END'\n    # MOVE 'Y' TO WS-EOF\n" in read
    # Without rule lines the prompt is the task alone, ending with the paragraph.
    assert "## Start from this body" not in prompts["CALC-PAY"]
    assert prompts["CALC-PAY"].endswith("ADD 1 TO WS-COUNT.\n```\n")


def test_a_body_that_drops_a_rule_line_is_not_run_and_is_told_so() -> None:
    model = Model(
        {
            **{name: [reply("ok()")] for name in NAMES},
            "READ-EMPLOYEE": [
                reply('if same(in_name, "END"):\n    set_ws_eof("Y")'),
                reply('accept_ws_in_rec()\nif same(in_name, "END"):\n    set_ws_eof("Y")'),
            ],
        },
        keep_rule_lines=False,
    )
    runs: list[str] = []

    def runner(code: str, stdin: bytes) -> RunResult:
        runs.append(code)
        return RunResult(b"OUT\n", b"", 0)

    result = run_loop(model, runner)
    assert result.attempts[0].runs == []
    assert "the line `accept_ws_in_rec()` (rules translated ACCEPT WS-IN-REC so) is missing" in (
        result.attempts[0].extract_error or ""
    )
    assert model.asked[-1] == "READ-EMPLOYEE"
    assert result.passed and len(runs) == 1


# --- expression mode ------------------------------------------------------------

EXPRESSIONS = ExpressionPrompts(
    load_prompt("translate_expression_python"), load_prompt("repair_expression_python")
)
GROSS = 'ws_reg_hours * in_rate + ws_ot_hours * in_rate * Decimal("1.5")'


class HoleModel:
    """Answers expression prompts from a queue; paragraph prompts from ``bodies``."""

    def __init__(self, answers: list[str], bodies: dict[str, str] | None = None) -> None:
        self.answers = answers
        self.bodies = bodies or {}
        self.asked: list[str] = []
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> Generation:
        self.prompts.append(prompt)
        if prompt.startswith("Translate one COBOL arithmetic expression"):
            self.asked.append("hole")
            answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            return reply(answer)
        for name, body in self.bodies.items():
            if f"body of `def {name.lower().replace('-', '_')}():`" in prompt:
                self.asked.append(name)
                return reply(body)
        raise AssertionError("unexpected prompt")


def run_expressions(
    model: HoleModel,
    runner: Callable[[str, bytes], RunResult],
    source: str = SOURCE,
    max_attempts: int = 3,
) -> LoopResult:
    layout = build_layout(source, read_program(source), read_paragraphs(source))
    propose = paragraph_proposer(
        layout=layout,
        source=source,
        renderer=skeleton_python,
        languages=("python",),
        task_prompt=load_prompt("translate_paragraph_python"),
        repair_prompt=load_prompt("repair_paragraph_python"),
        rule_lines_prompt=load_prompt("paragraph_rule_lines_python"),
        generate=model,
        expressions=EXPRESSIONS,
    )
    return run_until_equivalent(
        propose=propose, cases=[CASE], run=runner, max_attempts=max_attempts
    )


def test_expression_mode_asks_only_for_the_holes() -> None:
    model = HoleModel([GROSS])
    runs: list[str] = []

    def runner(code: str, stdin: bytes) -> RunResult:
        runs.append(code)
        return RunResult(b"OUT\n", b"", 0)

    result = run_expressions(model, runner)
    assert result.passed
    assert model.asked == ["hole"]  # 01-payroll has one COMPUTE; the rest is rules
    prompt = model.prompts[0]
    assert "set_ws_gross(<EXPRESSION>, rounded=True)" in prompt
    assert "`WS-REG-HOURS * IN-RATE + WS-OT-HOURS * IN-RATE * 1.5`" in prompt
    assert "- in_rate: IN-RATE, Decimal" in prompt
    assert f"    set_ws_gross({GROSS}, rounded=True)" in runs[0]
    assert "    accept_ws_in_rec()" in runs[0]  # READ-EMPLOYEE, written by rules
    part = result.final.parts[0]
    assert (part.paragraph, part.prompt_label) == ("CALC-PAY#1", "translate_expression_python@v1")
    assert result.final.prompt_label == "translate_expression_python@v1"


def test_a_refused_answer_is_asked_again_with_the_reason() -> None:
    model = HoleModel([GROSS.replace('Decimal("1.5")', "1.5"), GROSS])
    runs: list[str] = []

    def runner(code: str, stdin: bytes) -> RunResult:
        runs.append(code)
        return RunResult(b"OUT\n", b"", 0)

    result = run_expressions(model, runner)
    assert result.attempts[0].runs == []
    assert "paragraph CALC-PAY#1: 1.5 is a float" in (result.attempts[0].extract_error or "")
    assert "## Your previous answer" in model.prompts[1]
    assert result.passed and len(runs) == 1


def test_wrong_output_asks_the_holes_again_with_the_diff() -> None:
    model = HoleModel([GROSS, GROSS.replace("ws_ot_hours * in_rate", "in_rate * ws_ot_hours")])

    def runner(code: str, stdin: bytes) -> RunResult:
        return RunResult(b"OUT\n" if "in_rate * ws_ot_hours" in code else b"WRONG\n", b"", 0)

    result = run_expressions(model, runner)
    assert result.passed and len(result.attempts) == 2
    assert "+WRONG" in model.prompts[1]
    assert result.attempts[1].prompt_label == "repair_expression_python@v1"


def test_a_paragraph_without_a_plan_is_asked_for_as_a_whole() -> None:
    source = SOURCE.replace("DISPLAY WS-OUT-LINE.", "DISPLAY WS-OUT-LINE UPON CONSOLE.")
    body = "set_out_name(in_name)\nset_out_hours(in_hours)\nset_out_gross(ws_gross)\nprint_it()"
    model = HoleModel([GROSS], {"PRINT-LINE": body})
    result = run_expressions(model, lambda code, stdin: RunResult(b"OUT\n", b"", 0), source)
    assert result.passed
    assert model.asked == ["hole", "PRINT-LINE"]
    labels = result.final.prompt_label
    assert labels == "translate_expression_python@v1+translate_paragraph_python@v5"
