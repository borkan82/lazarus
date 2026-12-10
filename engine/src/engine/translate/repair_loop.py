"""Translate, check, and repair until the translation is equivalent or attempts run out.

The loop only decides "passed" from the equivalence check: for every test case
the program must run cleanly and its output must be identical to the COBOL
output for that case. The model's own reply is never taken as evidence.

The model call, code extraction and the sandbox run are passed in as functions,
so the loop works for any target language and can be tested without Ollama or
Docker.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from engine.llm.ollama_client import Generation
from engine.llm.prompts import Prompt
from engine.translate.common import TranslationError
from engine.verify.diff import diff_outputs
from engine.verify.sandbox import RUN_TIMEOUT_S, RunResult

MAX_FAILURE_LINES = 40
MAX_INPUT_LINES = 15
TRUNCATED_REPLY_LINES = 60
# The line that names the error: PHP prints "Fatal error: ..." first and the
# stack trace after it, so the last line ("  thrown in ... on line N") says little.
_PHP_FATAL = re.compile(r"^(PHP )?Fatal error:\s+")
# Docker Compose progress lines, e.g. ' Container lazarus-python-run-1  Creating'.
_COMPOSE_NOISE = re.compile(
    r"^ (Container|Network|Volume) \S+\s+"
    r"(Creating|Created|Starting|Started|Stopping|Stopped|Removing|Removed|"
    r"Recreate|Recreated|Running|Waiting|Healthy)\s*$"
)

STOP_PASSED = "passed"
STOP_MAX_ATTEMPTS = "max attempts reached"
STOP_IDENTICAL = "repair returned identical code"


@dataclass(frozen=True)
class Case:
    """One test case: the input and what the original COBOL printed for it."""

    name: str
    stdin: bytes
    reference: bytes


@dataclass(frozen=True)
class CaseRun:
    case: Case
    result: RunResult
    diff: str | None

    @property
    def passed(self) -> bool:
        return self.result.ok and self.diff is None


@dataclass
class Attempt:
    number: int
    prompt_label: str
    generation: Generation
    target: str = "Python"
    code: str | None = None
    extract_error: str | None = None
    runs: list[CaseRun] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.code is not None and bool(self.runs) and all(r.passed for r in self.runs)

    @property
    def failed_runs(self) -> list[CaseRun]:
        return [run for run in self.runs if not run.passed]

    def failure(self) -> str:
        """What went wrong, written for the model (and the person reading the log)."""
        if self.extract_error is not None:
            return f"Your reply could not be used: {self.extract_error}."
        if not self.runs:
            return "The program was not run."
        failed = self.failed_runs
        if not failed:
            return "It is not equivalent."
        first = failed[0]
        stdin = _head(first.case.stdin.decode("utf-8", errors="replace"), MAX_INPUT_LINES)
        header = (
            f"It failed {len(failed)} of {len(self.runs)} test case(s): "
            f"{', '.join(run.case.name for run in failed)}. "
            f"The first failure, test case {first.case.name}, had this standard input:\n\n"
            f"```\n{stdin}\n```"
        )
        return "\n\n".join([header, *self._describe(first)])

    def _describe(self, run: CaseRun) -> list[str]:
        parts: list[str] = []
        if run.result.timed_out:
            parts.append(f"It was stopped after {RUN_TIMEOUT_S} seconds (an endless loop?).")
        elif run.result.returncode != 0:
            stderr = clean_stderr(run.result.stderr)
            parts.append(
                f"It crashed with exit code {run.result.returncode}. Error output:\n\n"
                f"```\n{_tail(stderr)}\n```"
            )
        if run.diff is not None:
            parts.append(
                "Its output differs from the COBOL output. Lines starting with - are "
                f"what COBOL printed, lines starting with + are what your {self.target} "
                "program printed, and every space is shown as ·:\n\n"
                f"```diff\n{_head(run.diff, MAX_FAILURE_LINES)}\n```"
            )
        return parts


@dataclass
class LoopResult:
    attempts: list[Attempt]
    stop_reason: str = STOP_MAX_ATTEMPTS

    @property
    def passed(self) -> bool:
        return bool(self.attempts) and self.attempts[-1].passed

    @property
    def final(self) -> Attempt:
        return self.attempts[-1]


Generate = Callable[[str], Generation]
Extract = Callable[[str], str]
Run = Callable[[str, bytes], RunResult]
OnAttempt = Callable[[Attempt], None]


def translate_until_equivalent(
    *,
    task_prompt: Prompt,
    task_text: str,
    repair_prompt: Prompt,
    cases: list[Case],
    generate: Generate,
    extract: Extract,
    run: Run,
    max_attempts: int,
    target: str = "Python",
    on_attempt: OnAttempt | None = None,
) -> LoopResult:
    """Ask for a translation, then repair it at most ``max_attempts - 1`` times.

    ``run(code, stdin)`` runs the code in a sandbox. Every case is run for
    every attempt. Stops early when a repair returns the same code as the
    attempt before it: with deterministic settings the next repair prompt would
    be identical too, so further attempts cannot change anything.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    if not cases:
        raise ValueError("at least one test case is needed")

    attempts: list[Attempt] = []
    prompt_text, prompt_label = task_text, task_prompt.label
    for number in range(1, max_attempts + 1):
        attempt = Attempt(number, prompt_label, generate(prompt_text), target)
        if attempt.generation.truncated:
            # An unfinished reply is never run, even if it holds a complete-looking block.
            attempt.extract_error = (
                f"it was cut off at the output limit of {attempt.generation.output_tokens} "
                "tokens before it ended. A complete program for this task is much shorter: "
                "write each paragraph once and do not repeat lines"
            )
        else:
            try:
                attempt.code = extract(attempt.generation.text)
            except TranslationError as exc:
                attempt.extract_error = str(exc)
        if attempt.code is not None:
            for case in cases:
                result = run(attempt.code, case.stdin)
                diff = diff_outputs(
                    case.reference, result.stdout, expected_label="COBOL", actual_label=target
                )
                attempt.runs.append(CaseRun(case, result, diff))
        attempts.append(attempt)
        if on_attempt is not None:
            on_attempt(attempt)
        if attempt.passed:
            return LoopResult(attempts, STOP_PASSED)
        if len(attempts) > 1 and _same_answer(attempts[-2], attempt):
            return LoopResult(attempts, STOP_IDENTICAL)

        if attempt.code is not None:
            previous_code = attempt.code
        elif attempt.generation.truncated:
            # Only the start: the runaway rest would crowd the context window.
            previous_code = _head(attempt.generation.text, TRUNCATED_REPLY_LINES)
        else:
            previous_code = attempt.generation.text
        prompt_text = repair_prompt.render(
            TASK=task_text.rstrip("\n"),
            PREVIOUS_CODE=previous_code.rstrip("\n"),
            FAILURE=attempt.failure(),
        )
        prompt_label = repair_prompt.label
    return LoopResult(attempts, STOP_MAX_ATTEMPTS)


def _same_answer(previous: Attempt, current: Attempt) -> bool:
    """Same code (ignoring surrounding whitespace), or the same unusable reply."""
    if previous.code is not None and current.code is not None:
        return previous.code.strip() == current.code.strip()
    if previous.code is None and current.code is None:
        return previous.generation.text.strip() == current.generation.text.strip()
    return False


def clean_stderr(stderr: bytes) -> str:
    """Decode stderr and drop Docker Compose progress lines."""
    text = stderr.decode("utf-8", errors="replace")
    return "\n".join(line for line in text.splitlines() if not _COMPOSE_NOISE.match(line))


def error_summary(stderr: bytes, limit: int = 100) -> str:
    """One line that says what crashed, for logs.

    PHP: the ``Fatal error:`` line, without that prefix. Python and anything
    else: the last line, which for a traceback is ``SomeError: message``.
    """
    lines = [line.strip() for line in clean_stderr(stderr).splitlines() if line.strip()]
    if not lines:
        return "no error output"
    for line in lines:
        if _PHP_FATAL.match(line):
            return _PHP_FATAL.sub("", line)[:limit]
    return lines[-1][:limit]


def _tail(text: str) -> str:
    lines = text.strip().splitlines()
    if len(lines) <= MAX_FAILURE_LINES:
        return "\n".join(lines)
    return "\n".join(["...", *lines[-MAX_FAILURE_LINES:]])


def _head(text: str, limit: int) -> str:
    lines = text.rstrip("\n").splitlines()
    if len(lines) <= limit:
        return "\n".join(lines)
    return "\n".join([*lines[:limit], "..."])
