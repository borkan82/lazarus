from __future__ import annotations

from collections.abc import Callable

import pytest

from engine.llm.ollama_client import Generation
from engine.translate.python_target import extract_python_code, repair_prompt, translation_prompt
from engine.translate.repair_loop import (
    MAX_FAILURE_LINES,
    STOP_IDENTICAL,
    STOP_MAX_ATTEMPTS,
    STOP_PASSED,
    STOP_SAME_PROMPT,
    TRUNCATED_REPLY_LINES,
    Attempt,
    Case,
    LoopResult,
    Proposal,
    RepeatedPromptError,
    clean_stderr,
    error_summary,
    run_until_equivalent,
    translate_until_equivalent,
)
from engine.verify.sandbox import RunResult

TASK_TEXT = "TRANSLATE THIS COBOL"
BASIC = Case("01-basic", b"A\nEND\n", b"TOTAL  5\n")
EMPTY = Case("02-empty", b"END\n", b"TOTAL  0\n")


def reply(code: str) -> Generation:
    return Generation(f"Here:\n```python\n{code}\n```", "m", 10, 20, 1.5)


class FakeModel:
    def __init__(self, *replies: Generation) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> Generation:
        self.prompts.append(prompt)
        return self.replies.pop(0)


class FakeSandbox:
    """Maps (code, stdin) to the result of running it; stdin None means any input."""

    def __init__(self, results: dict[tuple[str, bytes | None], RunResult]) -> None:
        self.results = results
        self.runs: list[tuple[str, bytes]] = []

    def __call__(self, code: str, stdin: bytes) -> RunResult:
        self.runs.append((code, stdin))
        key = code.strip()
        return self.results.get((key, stdin)) or self.results[(key, None)]


def ok(output: bytes) -> RunResult:
    return RunResult(output, b"", 0)


CRASH = RunResult(
    b"",
    b" Container lazarus-python-run-1  Creating\n"
    b"Traceback (most recent call last):\n"
    b'  File "/work/x/translated.py", line 3\n'
    b"ValueError: store() needs a numeric PIC, got 'ZZZ9'\n",
    1,
)
WRONG = ok(b"TOTAL 5\n")


def good_for_all() -> dict[tuple[str, bytes | None], RunResult]:
    return {("good", BASIC.stdin): ok(BASIC.reference), ("good", EMPTY.stdin): ok(EMPTY.reference)}


def run_loop(
    model: FakeModel,
    sandbox: FakeSandbox,
    max_attempts: int = 3,
    cases: tuple[Case, ...] = (BASIC,),
) -> LoopResult:
    seen: list[Attempt] = []
    result = translate_until_equivalent(
        task_prompt=translation_prompt(),
        task_text=TASK_TEXT,
        repair_prompt=repair_prompt(),
        cases=list(cases),
        generate=model,
        extract=extract_python_code,
        run=sandbox,
        max_attempts=max_attempts,
        on_attempt=seen.append,
    )
    assert seen == result.attempts
    return result


def test_passes_first_time_without_repair() -> None:
    model = FakeModel(reply("good"))
    result = run_loop(model, FakeSandbox(good_for_all()))
    assert result.passed
    assert result.stop_reason == STOP_PASSED
    assert len(result.attempts) == 1
    assert model.prompts == [TASK_TEXT]
    assert result.final.prompt_label == translation_prompt().label


def test_every_case_is_run_with_its_own_input() -> None:
    sandbox = FakeSandbox(good_for_all())
    result = run_loop(FakeModel(reply("good")), sandbox, cases=(BASIC, EMPTY))
    assert result.passed
    assert [stdin for _, stdin in sandbox.runs] == [BASIC.stdin, EMPTY.stdin]
    assert [run.case.name for run in result.final.runs] == ["01-basic", "02-empty"]


def test_one_failing_case_fails_the_attempt() -> None:
    results = good_for_all()
    results[("good", EMPTY.stdin)] = ok(b"")  # prints nothing for empty input
    result = run_loop(
        FakeModel(reply("good")), FakeSandbox(results), max_attempts=1, cases=(BASIC, EMPTY)
    )
    assert not result.passed
    assert [run.passed for run in result.final.runs] == [True, False]
    failure = result.final.failure()
    assert "failed 1 of 2 test case(s): 02-empty" in failure
    assert "```\nEND\n```" in failure  # the failing case's input is shown
    assert "-TOTAL··0" in failure


def test_crash_is_repaired_with_the_traceback() -> None:
    model = FakeModel(reply("crash"), reply("good"))
    results = good_for_all()
    results[("crash", None)] = CRASH
    result = run_loop(model, FakeSandbox(results))

    assert result.passed
    assert [a.passed for a in result.attempts] == [False, True]
    assert result.final.prompt_label == repair_prompt().label

    repair_text = model.prompts[1]
    assert repair_text.startswith(TASK_TEXT)
    assert "```python\ncrash\n```" in repair_text
    assert "exit code 1" in repair_text
    assert "ValueError: store() needs a numeric PIC, got 'ZZZ9'" in repair_text
    assert "Container" not in repair_text  # Docker Compose noise is removed


def test_wrong_output_is_repaired_with_a_visible_diff() -> None:
    model = FakeModel(reply("wrong"), reply("good"))
    results = good_for_all()
    results[("wrong", None)] = WRONG
    result = run_loop(model, FakeSandbox(results))
    assert result.passed
    repair_text = model.prompts[1]
    assert "-TOTAL··5" in repair_text
    assert "+TOTAL·5" in repair_text


def test_gives_up_after_max_attempts() -> None:
    model = FakeModel(reply("wrong_a"), reply("wrong_b"), reply("wrong_c"))
    sandbox = FakeSandbox({(c, None): WRONG for c in ("wrong_a", "wrong_b", "wrong_c")})
    result = run_loop(model, sandbox, max_attempts=3)
    assert not result.passed
    assert result.stop_reason == STOP_MAX_ATTEMPTS
    assert len(result.attempts) == 3
    assert len(model.prompts) == 3
    assert len(sandbox.runs) == 3


def test_stops_when_a_repair_returns_identical_code() -> None:
    """Seen with qwen2.5-coder:3b: at temperature 0 the repair repeated the code."""
    model = FakeModel(reply("wrong"), reply("  wrong  "), reply("never asked"))
    result = run_loop(model, FakeSandbox({("wrong", None): WRONG}), max_attempts=3)
    assert not result.passed
    assert result.stop_reason == STOP_IDENTICAL
    assert len(result.attempts) == 2
    assert len(model.prompts) == 2  # the third, identical prompt is never sent


def test_stops_when_a_repair_repeats_the_same_unusable_reply() -> None:
    no_code = Generation("Sorry, I cannot.", "m", 1, 1, 0.1)
    model = FakeModel(no_code, no_code, reply("never asked"))
    result = run_loop(model, FakeSandbox({}), max_attempts=3)
    assert result.stop_reason == STOP_IDENTICAL
    assert len(result.attempts) == 2


def test_a_changed_repair_keeps_going() -> None:
    model = FakeModel(reply("wrong"), reply("crash"), reply("good"))
    results = good_for_all()
    results[("wrong", None)] = WRONG
    results[("crash", None)] = CRASH
    result = run_loop(model, FakeSandbox(results))
    assert result.passed
    assert result.stop_reason == STOP_PASSED
    assert len(result.attempts) == 3


def test_a_reply_without_code_is_not_run_and_is_fed_back() -> None:
    model = FakeModel(Generation("Sorry, I cannot.", "m", 1, 1, 0.1), reply("good"))
    sandbox = FakeSandbox(good_for_all())
    result = run_loop(model, sandbox)
    first = result.attempts[0]
    assert first.code is None
    assert first.runs == []
    assert [code for code, _ in sandbox.runs] == ["good\n"]
    assert "could not be used" in model.prompts[1]
    assert "Sorry, I cannot." in model.prompts[1]


def test_clean_exit_with_wrong_output_does_not_pass() -> None:
    """The code ran without error, but the output decides, not the exit status."""
    result = run_loop(FakeModel(reply("wrong")), FakeSandbox({("wrong", None): WRONG}), 1)
    assert not result.passed


def test_right_output_with_a_crash_does_not_pass() -> None:
    late_crash = RunResult(BASIC.reference, b"Traceback ...\nSystemExit: 3\n", 3)
    result = run_loop(FakeModel(reply("late")), FakeSandbox({("late", None): late_crash}), 1)
    assert not result.passed
    assert "exit code 3" in result.final.failure()


def test_timeout_is_explained() -> None:
    hang = RunResult(b"", b"", 124, timed_out=True)
    result = run_loop(FakeModel(reply("hang")), FakeSandbox({("hang", None): hang}), 1)
    assert "stopped after" in result.final.failure()


def test_max_attempts_must_be_positive() -> None:
    with pytest.raises(ValueError, match="max_attempts"):
        run_loop(FakeModel(), FakeSandbox({}), max_attempts=0)


def test_cases_are_required() -> None:
    with pytest.raises(ValueError, match="test case"):
        run_loop(FakeModel(), FakeSandbox({}), cases=())


def test_long_failures_are_cut() -> None:
    many = "\n".join(f"line {i}" for i in range(200)).encode()
    crash = RunResult(b"", many, 1)
    result = run_loop(FakeModel(reply("x")), FakeSandbox({("x", None): crash}), 1)
    failure = result.final.failure()
    assert "line 199" in failure
    assert "line 0\n" not in failure
    assert failure.count("\nline ") <= MAX_FAILURE_LINES


def test_target_name_appears_in_the_diff_explanation() -> None:
    result = translate_until_equivalent(
        task_prompt=translation_prompt(),
        task_text=TASK_TEXT,
        repair_prompt=repair_prompt(),
        cases=[BASIC],
        generate=FakeModel(reply("wrong")),
        extract=extract_python_code,
        run=FakeSandbox({("wrong", None): WRONG}),
        max_attempts=1,
        target="PHP",
    )
    assert "what your PHP program printed" in result.final.failure()
    assert "+++ PHP" in result.final.failure()


def test_a_cut_off_reply_is_not_run_even_with_a_complete_code_block() -> None:
    runaway = "\n".join(f"line {n}" for n in range(200))
    cut = Generation(f"```python\ngood\n```\n{runaway}", "m", 10, 2048, 600.0, truncated=True)
    model = FakeModel(cut, reply("good"))
    sandbox = FakeSandbox(good_for_all())
    result = run_loop(model, sandbox)
    first = result.attempts[0]
    assert (first.code, first.runs) == (None, [])
    assert "output limit of 2048 tokens" in first.failure()
    assert [code for code, _ in sandbox.runs] == ["good\n"]
    assert result.passed
    # Only the start of the runaway reply goes back to the model.
    assert f"line {TRUNCATED_REPLY_LINES - 10}" in model.prompts[1]
    assert "line 199" not in model.prompts[1]


def test_repeated_cut_off_replies_stop_early() -> None:
    cut = Generation("again " * 50, "m", 10, 2048, 600.0, truncated=True)
    result = run_loop(FakeModel(cut, cut, cut), FakeSandbox({}))
    assert result.stop_reason == STOP_IDENTICAL
    assert len(result.attempts) == 2


def test_error_summary_picks_the_php_fatal_error_line() -> None:
    stderr = (
        b" Container lazarus-php-run-1  Creating\n"
        b"PHP Fatal error:  Uncaught Error: Call to undefined function move() in /w/t.php:57\n"
        b"Stack trace:\n#0 /w/t.php(30): calc_pay()\n#1 {main}\n"
        b"  thrown in /w/t.php on line 57\n"
    )
    assert error_summary(stderr) == (
        "Uncaught Error: Call to undefined function move() in /w/t.php:57"
    )
    assert error_summary(b"Fatal error: Uncaught ErrorException: Undefined variable $x\n") == (
        "Uncaught ErrorException: Undefined variable $x"
    )


def test_error_summary_takes_the_last_line_otherwise() -> None:
    assert error_summary(CRASH.stderr) == "ValueError: store() needs a numeric PIC, got 'ZZZ9'"
    assert error_summary(b"x" * 300, limit=10) == "x" * 10
    assert error_summary(b" Container x  Creating\n\n") == "no error output"


def test_clean_stderr_drops_compose_lines_only() -> None:
    raw = b" Container x  Creating\n Network y  Created\nTraceback\n  Container = 1\n"
    assert clean_stderr(raw) == "Traceback\n  Container = 1"


def test_repair_prompt_is_versioned_with_placeholders() -> None:
    prompt = repair_prompt()
    assert prompt.version >= 1
    assert prompt.placeholders == {"TASK", "PREVIOUS_CODE", "FAILURE"}


def _proposer(raise_on: int) -> Callable[[Attempt | None], Proposal]:
    calls: list[Attempt | None] = []

    def propose(previous: Attempt | None) -> Proposal:
        calls.append(previous)
        if len(calls) == raise_on:
            raise RepeatedPromptError("paragraph X would get the same prompt")
        return Proposal("p@v1", reply("bad"), code="bad")

    return propose


def test_a_repeated_prompt_stops_the_loop_without_another_attempt() -> None:
    sandbox = FakeSandbox({("bad", None): WRONG})
    result = run_until_equivalent(
        propose=_proposer(raise_on=2), cases=[BASIC], run=sandbox, max_attempts=5
    )
    assert result.stop_reason == STOP_SAME_PROMPT
    assert result.stop_detail == "paragraph X would get the same prompt"
    assert len(result.attempts) == 1 and len(sandbox.runs) == 1


def test_the_first_proposal_cannot_repeat_a_prompt() -> None:
    with pytest.raises(ValueError, match="first proposal"):
        run_until_equivalent(
            propose=_proposer(raise_on=1), cases=[BASIC], run=FakeSandbox({}), max_attempts=3
        )
