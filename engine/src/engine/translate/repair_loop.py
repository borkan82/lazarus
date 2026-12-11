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
STOP_SAME_PROMPT = "repair prompt would repeat"


class RepeatedPromptError(Exception):
    """Raised by a proposer, before it calls the model, when the next attempt is
    certain to fail the same way: with deterministic settings an identical
    prompt gets an identical reply. The message says why, for the record."""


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


@dataclass(frozen=True)
class Part:
    """One model call inside an attempt, in paragraph mode: one paragraph body."""

    paragraph: str
    prompt_label: str
    generation: Generation
    error: str | None = None


@dataclass(frozen=True)
class Proposal:
    """What a proposer hands the loop: the code to check, or why there is none."""

    prompt_label: str
    generation: Generation  # in paragraph mode: the parts added up
    code: str | None = None
    extract_error: str | None = None
    parts: tuple[Part, ...] = ()


@dataclass
class Attempt:
    number: int
    prompt_label: str
    generation: Generation
    target: str = "Python"
    code: str | None = None
    extract_error: str | None = None
    runs: list[CaseRun] = field(default_factory=list)
    parts: tuple[Part, ...] = ()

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
    stop_detail: str | None = None  # why, for STOP_SAME_PROMPT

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
Propose = Callable[[Attempt | None], Proposal]


def run_until_equivalent(
    *,
    propose: Propose,
    cases: list[Case],
    run: Run,
    max_attempts: int,
    target: str = "Python",
    on_attempt: OnAttempt | None = None,
) -> LoopResult:
    """Check proposals until one is equivalent, attempts run out, or nothing changes.

    ``propose(previous)`` makes the next translation: the first one when
    ``previous`` is None, else a repair of ``previous``. ``run(code, stdin)``
    runs the code in a sandbox; every case is run for every attempt. Stops early
    when the model answers the same as before (see :func:`_same_answer`): with
    deterministic settings the next repair prompt would be identical too. Also
    stops, without another model call, when the proposer raises
    :class:`RepeatedPromptError` because the next attempt cannot turn out differently.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    if not cases:
        raise ValueError("at least one test case is needed")

    attempts: list[Attempt] = []
    for number in range(1, max_attempts + 1):
        try:
            proposal = propose(attempts[-1] if attempts else None)
        except RepeatedPromptError as repeated:
            if not attempts:
                raise ValueError("the first proposal cannot repeat a prompt") from repeated
            return LoopResult(attempts, STOP_SAME_PROMPT, str(repeated))
        attempt = Attempt(
            number,
            proposal.prompt_label,
            proposal.generation,
            target,
            proposal.code,
            proposal.extract_error,
            parts=proposal.parts,
        )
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
        if len(attempts) > 1 and _same_answer(attempts[:-1], attempt):
            return LoopResult(attempts, STOP_IDENTICAL)
    return LoopResult(attempts, STOP_MAX_ATTEMPTS)


def whole_program_proposer(
    *,
    task_prompt: Prompt,
    task_text: str,
    repair_prompt: Prompt,
    generate: Generate,
    extract: Extract,
) -> Propose:
    """One model call per attempt that writes the whole program."""

    def propose(previous: Attempt | None) -> Proposal:
        if previous is None:
            prompt_text, label = task_text, task_prompt.label
        else:
            if previous.code is not None:
                previous_code = previous.code
            elif previous.generation.truncated:
                # Only the start: the runaway rest would crowd the context window.
                previous_code = _head(previous.generation.text, TRUNCATED_REPLY_LINES)
            else:
                previous_code = previous.generation.text
            prompt_text = repair_prompt.render(
                TASK=task_text.rstrip("\n"),
                PREVIOUS_CODE=previous_code.rstrip("\n"),
                FAILURE=previous.failure(),
            )
            label = repair_prompt.label
        generation = generate(prompt_text)
        if generation.truncated:
            # An unfinished reply is never run, even if it holds a complete-looking block.
            error = (
                f"it was cut off at the output limit of {generation.output_tokens} "
                "tokens before it ended. A complete program for this task is much shorter: "
                "write each paragraph once and do not repeat lines"
            )
            return Proposal(label, generation, extract_error=error)
        try:
            return Proposal(label, generation, code=extract(generation.text))
        except TranslationError as exc:
            return Proposal(label, generation, extract_error=str(exc))

    return propose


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
    """Whole-program mode: ask for a translation, then repair it at most
    ``max_attempts - 1`` times (see :func:`run_until_equivalent`)."""
    return run_until_equivalent(
        propose=whole_program_proposer(
            task_prompt=task_prompt,
            task_text=task_text,
            repair_prompt=repair_prompt,
            generate=generate,
            extract=extract,
        ),
        cases=cases,
        run=run,
        max_attempts=max_attempts,
        target=target,
        on_attempt=on_attempt,
    )


def _same_answer(earlier: list[Attempt], current: Attempt) -> bool:
    """Whether the model answered the same as before, so the next prompt would be too.

    Whole-program mode: the same code (ignoring surrounding whitespace), or the
    same unusable reply. Paragraph mode, where a repair asks only for some
    paragraphs: every paragraph asked for again got the same reply as the last
    time it was asked for, whether that reply was usable or not.
    """
    if current.parts:
        last: dict[str, str] = {}
        for attempt in earlier:
            for part in attempt.parts:
                last[part.paragraph] = part.generation.text.strip()
        return all(last.get(p.paragraph) == p.generation.text.strip() for p in current.parts)
    previous = earlier[-1]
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
