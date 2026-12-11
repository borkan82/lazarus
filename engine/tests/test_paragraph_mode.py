from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from engine.cobol.data_division import read_program
from engine.cobol.procedure import read_paragraphs
from engine.llm.ollama_client import Generation
from engine.llm.prompts import load_prompt
from engine.translate import skeleton_python
from engine.translate.paragraph_mode import cobol_left_in, paragraph_proposer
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
    """Answers each prompt with the next reply for the paragraph it names."""

    def __init__(self, replies: dict[str, list[Generation]]) -> None:
        self.replies = replies
        self.asked: list[str] = []

    def __call__(self, prompt: str) -> Generation:
        for name in NAMES:
            function = name.lower().replace("-", "_")
            if f"body of `def {function}():`" in prompt.split("## Your paragraph")[-1]:
                self.asked.append(name)
                self.last_prompt = prompt
                queue = self.replies[name]
                return queue.pop(0) if len(queue) > 1 else queue[0]
        raise AssertionError("prompt names no paragraph")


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
    assert repair.prompt_label == "repair_paragraph_python@v1"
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
