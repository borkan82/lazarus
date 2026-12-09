"""Translate, check, and repair until the translation is equivalent or attempts run out.

The loop only decides "passed" from the equivalence check: the program must
run cleanly and its output must be identical to the COBOL output. The model's
own reply is never taken as evidence.

The model call and the sandbox run are passed in as functions, so the loop can
be tested without Ollama or Docker.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from engine.llm.ollama_client import Generation
from engine.llm.prompts import Prompt
from engine.translate.python_target import TranslationError, extract_python_code
from engine.verify.diff import diff_outputs
from engine.verify.sandbox import RUN_TIMEOUT_S, RunResult

MAX_FAILURE_LINES = 40
# Docker Compose progress lines, e.g. ' Container lazarus-python-run-1  Creating'.
_COMPOSE_NOISE = re.compile(
    r"^ (Container|Network|Volume) \S+\s+"
    r"(Creating|Created|Starting|Started|Stopping|Stopped|Removing|Removed|"
    r"Recreate|Recreated|Running|Waiting|Healthy)\s*$"
)


@dataclass
class Attempt:
    number: int
    prompt_label: str
    generation: Generation
    code: str | None = None
    extract_error: str | None = None
    result: RunResult | None = None
    diff: str | None = None

    @property
    def passed(self) -> bool:
        return (
            self.code is not None
            and self.result is not None
            and self.result.ok
            and self.diff is None
        )

    def failure(self) -> str:
        """What went wrong, written for the model (and the person reading the log)."""
        if self.extract_error is not None:
            return f"Your reply could not be used: {self.extract_error}."
        if self.result is None:
            return "The program was not run."
        parts: list[str] = []
        if self.result.timed_out:
            parts.append(f"It was stopped after {RUN_TIMEOUT_S} seconds (an endless loop?).")
        elif self.result.returncode != 0:
            stderr = clean_stderr(self.result.stderr)
            parts.append(
                f"It crashed with exit code {self.result.returncode}. Error output:\n\n"
                f"```\n{_tail(stderr)}\n```"
            )
        if self.diff is not None:
            parts.append(
                "Its output differs from the COBOL output. Lines starting with - are "
                "what COBOL printed, lines starting with + are what your program "
                "printed, and every space is shown as ·:\n\n"
                f"```diff\n{_head(self.diff)}\n```"
            )
        return "\n\n".join(parts) if parts else "It is not equivalent."


@dataclass
class LoopResult:
    attempts: list[Attempt]

    @property
    def passed(self) -> bool:
        return bool(self.attempts) and self.attempts[-1].passed

    @property
    def final(self) -> Attempt:
        return self.attempts[-1]


Generate = Callable[[str], Generation]
Run = Callable[[str], RunResult]
OnAttempt = Callable[[Attempt], None]


def translate_until_equivalent(
    *,
    task_prompt: Prompt,
    task_text: str,
    repair_prompt: Prompt,
    reference_output: bytes,
    generate: Generate,
    run: Run,
    max_attempts: int,
    on_attempt: OnAttempt | None = None,
) -> LoopResult:
    """Ask for a translation, then repair it at most ``max_attempts - 1`` times."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")

    attempts: list[Attempt] = []
    prompt_text, prompt_label = task_text, task_prompt.label
    for number in range(1, max_attempts + 1):
        attempt = Attempt(number, prompt_label, generate(prompt_text))
        try:
            attempt.code = extract_python_code(attempt.generation.text)
        except TranslationError as exc:
            attempt.extract_error = str(exc)
        else:
            attempt.result = run(attempt.code)
            attempt.diff = diff_outputs(
                reference_output,
                attempt.result.stdout,
                expected_label="COBOL",
                actual_label="Python",
            )
        attempts.append(attempt)
        if on_attempt is not None:
            on_attempt(attempt)
        if attempt.passed:
            break

        previous_code = attempt.code if attempt.code is not None else attempt.generation.text
        prompt_text = repair_prompt.render(
            TASK=task_text.rstrip("\n"),
            PREVIOUS_CODE=previous_code.rstrip("\n"),
            FAILURE=attempt.failure(),
        )
        prompt_label = repair_prompt.label
    return LoopResult(attempts)


def clean_stderr(stderr: bytes) -> str:
    """Decode stderr and drop Docker Compose progress lines."""
    text = stderr.decode("utf-8", errors="replace")
    return "\n".join(line for line in text.splitlines() if not _COMPOSE_NOISE.match(line))


def _tail(text: str) -> str:
    lines = text.strip().splitlines()
    if len(lines) <= MAX_FAILURE_LINES:
        return "\n".join(lines)
    return "\n".join(["...", *lines[-MAX_FAILURE_LINES:]])


def _head(text: str) -> str:
    lines = text.splitlines()
    if len(lines) <= MAX_FAILURE_LINES:
        return text
    return "\n".join([*lines[:MAX_FAILURE_LINES], "..."])
