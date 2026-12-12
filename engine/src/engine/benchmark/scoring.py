"""Benchmark scores: one cell is one translation (model, mode, sample, target, run).

The weights are those of docs/architecture.md §8 and docs/benchmark-method.md:

====================  ======  ================================================
part                  weight  measured as
====================  ======  ================================================
runs                  20 %    share of the cases where the final code ran
                              without a crash or a timeout (0 without code)
tests                 50 %    share of the cases whose output equals COBOL's
repairs               15 %    1 on the first attempt, falling linearly to 0 at
                              the last allowed attempt; 0 when it never passed
explanation           15 %    1 when the model's explanation of the sample
                              passed the rule checks (complete, no invented
                              names), else 0
====================  ======  ================================================

Tokens, model time and wall time are logged but not scored. Passing the
equivalence tests is the only thing that makes a translation correct; the score
ranks models, it never marks a failed translation as partly correct.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import mean

WEIGHTS = {"runs": 0.20, "tests": 0.50, "repairs": 0.15, "explanation": 0.15}


@dataclass(frozen=True)
class CellResult:
    """What one translation produced, as far as scoring needs it."""

    model: str
    mode: str
    sample: str
    target: str
    run: int
    passed: bool
    cases_total: int
    cases_ran: int  # final attempt: exit code 0, no timeout
    cases_passed: int  # final attempt: output equal to COBOL's
    attempts_used: int
    max_attempts: int
    explanation_ok: bool
    output_tokens: int = 0
    prompt_tokens: int = 0
    llm_seconds: float = 0.0
    wall_seconds: float = 0.0
    error: str | None = None  # the translation could not be run at all


@dataclass(frozen=True)
class Score:
    runs: float
    tests: float
    repairs: float
    explanation: float

    @property
    def total(self) -> float:
        """0 to 100."""
        return 100 * (
            WEIGHTS["runs"] * self.runs
            + WEIGHTS["tests"] * self.tests
            + WEIGHTS["repairs"] * self.repairs
            + WEIGHTS["explanation"] * self.explanation
        )


def repair_score(*, passed: bool, attempts_used: int, max_attempts: int) -> float:
    """1.0 when the first attempt passed, 0.0 when only the last one did or none did."""
    if not passed:
        return 0.0
    if max_attempts < 1 or not 1 <= attempts_used <= max_attempts:
        raise ValueError("attempts_used must be between 1 and max_attempts")
    if max_attempts == 1:
        return 1.0
    return 1.0 - (attempts_used - 1) / (max_attempts - 1)


def score(cell: CellResult) -> Score:
    total = cell.cases_total
    return Score(
        runs=cell.cases_ran / total if total else 0.0,
        tests=cell.cases_passed / total if total else 0.0,
        repairs=repair_score(
            passed=cell.passed, attempts_used=cell.attempts_used, max_attempts=cell.max_attempts
        ),
        explanation=1.0 if cell.explanation_ok else 0.0,
    )


@dataclass(frozen=True)
class GroupSummary:
    """One model in one mode, over every sample, target and run."""

    model: str
    mode: str
    cells: int
    mean_score: float
    passed: int
    passes_per_run: tuple[int, ...]  # passed cells in run 1, 2, ...
    done_per_run: tuple[int, ...]  # cells finished in run 1, 2, ... (less when stopped)
    pairs_per_run: int  # sample/target pairs in one run
    explanation_rate: float
    mean_output_tokens: float
    mean_wall_seconds: float

    @property
    def pass_rate(self) -> float:
        return self.passed / self.cells if self.cells else 0.0

    @property
    def stable(self) -> bool:
        """True when every complete run passed the same number of pairs."""
        complete = [
            passed
            for passed, done in zip(self.passes_per_run, self.done_per_run, strict=True)
            if done == self.pairs_per_run
        ]
        return len(set(complete)) <= 1


def summarise(cells: Iterable[CellResult]) -> list[GroupSummary]:
    """One summary per (model, mode), in the order the groups first appear."""
    groups: dict[tuple[str, str], list[CellResult]] = {}
    for cell in cells:
        groups.setdefault((cell.model, cell.mode), []).append(cell)
    summaries = []
    for (model, mode), members in groups.items():
        runs = sorted({cell.run for cell in members})
        pairs = {(cell.sample, cell.target) for cell in members}
        summaries.append(
            GroupSummary(
                model=model,
                mode=mode,
                cells=len(members),
                mean_score=mean(score(cell).total for cell in members),
                passed=sum(cell.passed for cell in members),
                passes_per_run=tuple(
                    sum(cell.passed for cell in members if cell.run == run) for run in runs
                ),
                done_per_run=tuple(sum(cell.run == run for cell in members) for run in runs),
                pairs_per_run=len(pairs),
                explanation_rate=mean(1.0 if c.explanation_ok else 0.0 for c in members),
                mean_output_tokens=mean(cell.output_tokens for cell in members),
                mean_wall_seconds=mean(cell.wall_seconds for cell in members),
            )
        )
    return summaries


def pair_passes(cells: Sequence[CellResult]) -> dict[tuple[str, str, str, str], tuple[int, int]]:
    """(model, mode, sample, target) -> (runs passed, runs done)."""
    counts: dict[tuple[str, str, str, str], tuple[int, int]] = {}
    for cell in cells:
        key = (cell.model, cell.mode, cell.sample, cell.target)
        passed, done = counts.get(key, (0, 0))
        counts[key] = (passed + cell.passed, done + 1)
    return counts


def render_markdown(cells: Sequence[CellResult], *, title: str, notes: Sequence[str] = ()) -> str:
    """The summary table, then the pass count of every sample/target pair."""
    lines = [f"# {title}", ""]
    lines += [f"- {note}" for note in notes]
    if notes:
        lines.append("")
    lines += [
        "## Scores per model and mode",
        "",
        "Score: 0 to 100, the mean over every sample, target and run "
        "(runs 20 %, tests 50 %, repairs 15 %, explanation 15 %). "
        "Passed: translations whose every case equals the COBOL output.",
        "",
        "| model | mode | score | passed | per run | stable | explanation ok "
        "| output tokens | seconds |",
        "|---|---|---:|---:|---|---|---:|---:|---:|",
    ]
    for group in summarise(cells):
        per_run = " / ".join(
            f"{passed}/{done}" if done == group.pairs_per_run else f"{passed}/{done} (unfinished)"
            for passed, done in zip(group.passes_per_run, group.done_per_run, strict=True)
        )
        lines.append(
            f"| {group.model} | {group.mode} | {group.mean_score:.1f} "
            f"| {group.passed}/{group.cells} | {per_run} | {'yes' if group.stable else 'no'} "
            f"| {100 * group.explanation_rate:.0f} % | {group.mean_output_tokens:.0f} "
            f"| {group.mean_wall_seconds:.0f} |"
        )
    lines += [
        "",
        "## Runs passed per sample and target",
        "",
        "| model | mode | sample | target | passed |",
        "|---|---|---|---|---:|",
    ]
    for (model, mode, sample, target), (passed, done) in pair_passes(cells).items():
        lines.append(f"| {model} | {mode} | {sample} | {target} | {passed}/{done} |")
    errors = [cell for cell in cells if cell.error is not None]
    if errors:
        lines += ["", "## Translations that could not run", ""]
        lines += [
            f"- {c.model} {c.mode} {c.sample} {c.target} run {c.run}: {c.error}" for c in errors
        ]
    return "\n".join(lines) + "\n"
