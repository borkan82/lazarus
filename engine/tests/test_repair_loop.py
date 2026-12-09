from __future__ import annotations

import pytest

from engine.llm.ollama_client import Generation
from engine.translate.python_target import repair_prompt, translation_prompt
from engine.translate.repair_loop import (
    MAX_FAILURE_LINES,
    Attempt,
    LoopResult,
    clean_stderr,
    translate_until_equivalent,
)
from engine.verify.sandbox import RunResult

REFERENCE = b"TOTAL  5\n"
TASK_TEXT = "TRANSLATE THIS COBOL"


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
    """Maps code to the result of running it."""

    def __init__(self, results: dict[str, RunResult]) -> None:
        self.results = results
        self.runs: list[str] = []

    def __call__(self, code: str) -> RunResult:
        self.runs.append(code)
        return self.results[code.strip()]


GOOD = RunResult(REFERENCE, b"", 0)
CRASH = RunResult(
    b"",
    b" Container lazarus-python-run-1  Creating\n"
    b"Traceback (most recent call last):\n"
    b'  File "/work/x/translated.py", line 3\n'
    b"ValueError: store() needs a numeric PIC, got 'ZZZ9'\n",
    1,
)
WRONG = RunResult(b"TOTAL 5\n", b"", 0)


def run_loop(model: FakeModel, sandbox: FakeSandbox, max_attempts: int = 3) -> LoopResult:
    seen: list[Attempt] = []
    result = translate_until_equivalent(
        task_prompt=translation_prompt(),
        task_text=TASK_TEXT,
        repair_prompt=repair_prompt(),
        reference_output=REFERENCE,
        generate=model,
        run=sandbox,
        max_attempts=max_attempts,
        on_attempt=seen.append,
    )
    assert seen == result.attempts
    return result


def test_passes_first_time_without_repair() -> None:
    model = FakeModel(reply("good"))
    result = run_loop(model, FakeSandbox({"good": GOOD}))
    assert result.passed
    assert len(result.attempts) == 1
    assert model.prompts == [TASK_TEXT]
    assert result.final.prompt_label == translation_prompt().label


def test_crash_is_repaired_with_the_traceback() -> None:
    model = FakeModel(reply("crash"), reply("good"))
    result = run_loop(model, FakeSandbox({"crash": CRASH, "good": GOOD}))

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
    result = run_loop(model, FakeSandbox({"wrong": WRONG, "good": GOOD}))
    assert result.passed
    repair_text = model.prompts[1]
    assert "-TOTAL··5" in repair_text
    assert "+TOTAL·5" in repair_text


def test_gives_up_after_max_attempts() -> None:
    model = FakeModel(reply("wrong"), reply("wrong"), reply("wrong"))
    sandbox = FakeSandbox({"wrong": WRONG})
    result = run_loop(model, sandbox, max_attempts=3)
    assert not result.passed
    assert len(result.attempts) == 3
    assert len(model.prompts) == 3
    assert len(sandbox.runs) == 3


def test_a_reply_without_code_is_not_run_and_is_fed_back() -> None:
    model = FakeModel(Generation("Sorry, I cannot.", "m", 1, 1, 0.1), reply("good"))
    sandbox = FakeSandbox({"good": GOOD})
    result = run_loop(model, sandbox)
    first = result.attempts[0]
    assert first.code is None
    assert first.result is None
    assert sandbox.runs == ["good\n"]
    assert "could not be used" in model.prompts[1]
    assert "Sorry, I cannot." in model.prompts[1]


def test_clean_exit_with_wrong_output_does_not_pass() -> None:
    """The model's code ran without error, but output decides, not exit status."""
    result = run_loop(FakeModel(reply("wrong")), FakeSandbox({"wrong": WRONG}), max_attempts=1)
    assert not result.passed


def test_right_output_with_a_crash_does_not_pass() -> None:
    late_crash = RunResult(REFERENCE, b"Traceback ...\nSystemExit: 3\n", 3)
    result = run_loop(FakeModel(reply("late")), FakeSandbox({"late": late_crash}), max_attempts=1)
    assert not result.passed
    assert "exit code 3" in result.final.failure()


def test_timeout_is_explained() -> None:
    hang = RunResult(b"", b"", 124, timed_out=True)
    result = run_loop(FakeModel(reply("hang")), FakeSandbox({"hang": hang}), max_attempts=1)
    assert "stopped after" in result.final.failure()


def test_max_attempts_must_be_positive() -> None:
    with pytest.raises(ValueError):
        run_loop(FakeModel(), FakeSandbox({}), max_attempts=0)


def test_long_failures_are_cut() -> None:
    many = "\n".join(f"line {i}" for i in range(200)).encode()
    crash = RunResult(b"", many, 1)
    result = run_loop(FakeModel(reply("x")), FakeSandbox({"x": crash}), max_attempts=1)
    failure = result.final.failure()
    assert "line 199" in failure
    assert "line 0\n" not in failure
    assert failure.count("\nline ") <= MAX_FAILURE_LINES


def test_clean_stderr_drops_compose_lines_only() -> None:
    raw = b" Container x  Creating\n Network y  Created\nTraceback\n  Container = 1\n"
    assert clean_stderr(raw) == "Traceback\n  Container = 1"


def test_repair_prompt_is_versioned_with_placeholders() -> None:
    prompt = repair_prompt()
    assert prompt.version >= 1
    assert prompt.placeholders == {"TASK", "PREVIOUS_CODE", "FAILURE"}
