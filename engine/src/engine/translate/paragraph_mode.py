"""Paragraph mode: rules write the skeleton, the model writes one body per call.

The first attempt translates every paragraph. A repair asks again only for the
paragraphs that need it: the ones whose reply could not be used, else the one
the crash points to, else (wrong output, timeout) all of them. Bodies that were
not asked for again are kept. The loop in :mod:`repair_loop` then runs and
judges the assembled program exactly as in whole-program mode.

A paragraph with statements that rules translate (ACCEPT, SET ... TO TRUE,
PERFORM VARYING; see :mod:`rule_lines`) also gets a starting body with those
lines written, and a body that loses one of them, or deletes a statement instead
of translating it, is refused before anything runs.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Protocol

from engine.cobol.procedure import Paragraph
from engine.llm.ollama_client import Generation
from engine.llm.prompts import Prompt
from engine.translate.common import TranslationError, extract_code
from engine.translate.expression_checks import answer_from
from engine.translate.planner import Hole, Plan
from engine.translate.repair_loop import (
    Attempt,
    Generate,
    Part,
    Proposal,
    Propose,
    RepeatedPromptError,
)
from engine.translate.rule_lines import Outline
from engine.translate.skeleton import Assembled, Layout, ident


class Renderer(Protocol):
    """What a target language provides; skeleton_python and skeleton_php are modules
    that match it."""

    def render(self, layout: Layout, bodies: Mapping[str, str] | None = ...) -> Assembled: ...

    def api_listing(self, layout: Layout) -> str: ...

    def normalise_body(self, code: str, function: str) -> str: ...

    def check_body(self, body: str, layout: Layout) -> str | None: ...

    def outline(self, source: str, paragraph: Paragraph, layout: Layout) -> Outline | None: ...

    def plan(self, source: str, paragraph: Paragraph, layout: Layout) -> Plan | None: ...

    def answer_problems(self, answer: str, hole: Hole) -> str | None: ...

    def hole_listing(self, hole: Hole, layout: Layout) -> str: ...

    def error_paragraph(self, stderr: str, assembled: Assembled) -> str | None: ...


# A body line that still starts with a COBOL statement word was not translated.
_COBOL_LINE = re.compile(
    r"^\s*(?P<word>perform|evaluate|when|otherwise|end-if|end-perform|end-evaluate|move"
    r"|compute|stop\s+run)\b",
    re.IGNORECASE,
)
_HINTS = {
    "perform": "PERFORM P is just the call p(); there is no perform function",
    "evaluate": "EVALUATE / WHEN / WHEN OTHER becomes if / elif / else",
    "when": "EVALUATE / WHEN / WHEN OTHER becomes if / elif / else",
    "otherwise": "EVALUATE / WHEN / WHEN OTHER becomes if / elif / else",
    "end-if": "END-IF, END-PERFORM and END-EVALUATE are not written at all",
    "end-perform": "END-IF, END-PERFORM and END-EVALUATE are not written at all",
    "end-evaluate": "END-IF, END-PERFORM and END-EVALUATE are not written at all",
    "move": "MOVE A TO B is set_b(a); there is no move function",
    "compute": "COMPUTE X = ... is set_x(...)",
    "stop run": "STOP RUN is stop_run()",
}


def cobol_left_in(body: str) -> str | None:
    """Why ``body`` is not translated yet, or None. Checked by rules before any run."""
    for number, line in enumerate(body.splitlines(), start=1):
        match = _COBOL_LINE.match(line)
        if match:
            word = " ".join(match.group("word").lower().split())
            return (
                f"line {number} of the body still has the COBOL word {word.upper()}: "
                f"{line.strip()!r}. {_HINTS[word]}"
            )
    return None


@dataclass(frozen=True)
class ExpressionPrompts:
    """Expression mode: the prompts for one hole of a planned paragraph."""

    task: Prompt
    repair: Prompt


@dataclass(frozen=True)
class _Unit:
    """What one model call is for: a whole paragraph body, or one hole of a plan."""

    key: str  # the paragraph name, or "NAME#n" for its n-th hole
    paragraph: Paragraph
    hole: int | None = None


@dataclass
class _State:
    answers: dict[str, str] = field(default_factory=dict)  # unit key -> usable reply
    shown: dict[str, str] = field(default_factory=dict)  # the model's last reply, even if unusable
    unusable: set[str] = field(default_factory=set)
    assembled: Assembled | None = None
    prompts: dict[str, str] = field(default_factory=dict)  # the last prompt sent per unit


def _check_not_repeated(prompts: list[tuple[_Unit, str]], state: _State) -> None:
    """Raise RepeatedPromptError when the attempt is certain to fail as the last one did.

    With deterministic settings a unit that gets the same prompt as last time
    gets the same reply. So the attempt cannot pass when a unit whose reply
    could not be used would get its last prompt again, and it cannot change at
    all when every unit asked for would.
    """
    repeated = [u.key for u, text in prompts if state.prompts.get(u.key) == text]
    stuck = [key for key in repeated if key in state.unusable]
    if stuck:
        raise RepeatedPromptError(
            f"paragraph {', '.join(stuck)} would get the same prompt as last time,"
            " and its reply then could not be used"
        )
    if prompts and len(repeated) == len(prompts):
        raise RepeatedPromptError(
            f"every paragraph asked for again ({', '.join(repeated)}) would get the same"
            " prompt as last time"
        )


def paragraph_proposer(
    *,
    layout: Layout,
    source: str,
    renderer: Renderer,
    languages: tuple[str, ...],
    task_prompt: Prompt,
    repair_prompt: Prompt,
    rule_lines_prompt: Prompt,
    generate: Generate,
    expressions: ExpressionPrompts | None = None,
) -> Propose:
    """Build the proposer the shared loop calls once per attempt.

    ``rule_lines_prompt`` adds the starting body to the task of a paragraph that
    has statements rules translate; other paragraphs get the task prompt alone.
    With ``expressions`` (expression mode), a paragraph the planner can write is
    written by rules, and the model is asked only for its holes.
    """
    lines = source.splitlines()
    api = renderer.api_listing(layout)
    outlines = {p.name: renderer.outline(source, p, layout) for p in layout.paragraphs}
    plans: dict[str, Plan] = {}
    if expressions is not None:
        for p in layout.paragraphs:
            found = renderer.plan(source, p, layout)
            if found is not None:
                plans[p.name] = found
    units: list[_Unit] = []
    for p in layout.paragraphs:
        if p.name not in plans:
            units.append(_Unit(p.name, p))
        else:
            units += [_Unit(f"{p.name}#{n + 1}", p, n) for n in range(len(plans[p.name].holes))]
    state = _State()

    def cobol_of(paragraph: Paragraph) -> str:
        return "\n".join(lines[paragraph.line - 1 : paragraph.end_line]).rstrip()

    def task_text(paragraph: Paragraph) -> str:
        outline = outlines[paragraph.name]
        function = ident(paragraph.name)
        rules = (
            rule_lines_prompt.render(FUNCTION=function, OUTLINE=outline.text)
            if outline is not None
            else ""
        )
        return task_prompt.render(
            API=api, FUNCTION=function, PARAGRAPH=cobol_of(paragraph), RULE_LINES=rules
        )

    def hole_of(unit: _Unit) -> Hole:
        assert unit.hole is not None
        return plans[unit.paragraph.name].holes[unit.hole]

    def hole_text(unit: _Unit) -> str:
        assert expressions is not None
        hole = hole_of(unit)
        return expressions.task.render(
            KIND="arithmetic expression" if hole.kind == "expression" else "condition",
            STATEMENT=hole.statement,
            LINE=hole.line,
            PLACEHOLDER=hole.placeholder,
            COBOL=hole.cobol,
            NAMES=renderer.hole_listing(hole, layout),
        )

    def prompt_for(unit: _Unit, previous: Attempt | None) -> tuple[str, str]:
        """The prompt and its label."""
        if unit.hole is not None:
            assert expressions is not None
            if previous is None:
                return hole_text(unit), expressions.task.label
            text = expressions.repair.render(
                TASK=hole_text(unit).rstrip("\n"),
                PREVIOUS=state.shown.get(unit.key, "(no usable answer)"),
                FAILURE=previous.failure(),
            )
            return text, expressions.repair.label
        if previous is None:
            return task_text(unit.paragraph), task_prompt.label
        text = repair_prompt.render(
            TASK=task_text(unit.paragraph).rstrip("\n"),
            FUNCTION=ident(unit.paragraph.name),
            PREVIOUS_BODY=state.shown.get(unit.key, "(no usable body)"),
            FAILURE=previous.failure(),
        )
        return text, repair_prompt.label

    def accept(unit: _Unit, generation: Generation) -> str | None:
        """Store a usable reply; return why it is not usable, or None."""
        error = _body_error(generation)
        if error is not None:
            return error
        try:
            code = _extract(generation.text, languages)
        except TranslationError as exc:
            return str(exc)
        if unit.hole is not None:
            hole = hole_of(unit)
            answer = answer_from(code, hole)
            state.shown[unit.key] = answer
            error = renderer.answer_problems(answer, hole)
            if error is None:
                state.answers[unit.key] = answer
            return error
        function = ident(unit.paragraph.name)
        try:
            body = renderer.normalise_body(code, function)
        except TranslationError as exc:
            return str(exc)
        state.shown[unit.key] = body
        outline = outlines[unit.paragraph.name]
        error = (
            (outline.problems(body) if outline is not None else None)
            or cobol_left_in(body)
            or renderer.check_body(body, layout)
        )
        if error is None:
            state.answers[unit.key] = body
        return error

    def bodies() -> tuple[dict[str, str], list[tuple[str, str]]]:
        """Every paragraph body, and (unit key, problem) for planned bodies that fail
        the body checks once their holes are filled."""
        found: dict[str, str] = {}
        problems: list[tuple[str, str]] = []
        for p in layout.paragraphs:
            plan = plans.get(p.name)
            if plan is None:
                if p.name in state.answers:
                    found[p.name] = state.answers[p.name]
                continue
            keys = [u.key for u in units if u.paragraph.name == p.name]
            body = plan.render([state.answers[key] for key in keys])
            error = renderer.check_body(body, layout)
            if error is not None:
                problems += [(key, error) for key in keys]
            found[p.name] = body
        return found, problems

    def propose(previous: Attempt | None) -> Proposal:
        targets = list(units) if previous is None else _targets(previous)
        # Every prompt first: if the attempt cannot turn out differently, ask nothing.
        prompts = [(unit, *prompt_for(unit, previous)) for unit in targets]
        _check_not_repeated([(u, text) for u, text, _ in prompts], state)
        parts: list[Part] = []
        for unit, prompt_text, label in prompts:
            state.prompts[unit.key] = prompt_text
            generation = generate(prompt_text)
            error = accept(unit, generation)
            if error is None:
                state.unusable.discard(unit.key)
            else:
                state.unusable.add(unit.key)
            parts.append(Part(unit.key, label, generation, error))

        total = _add_up(parts)
        labels = list(dict.fromkeys(part.prompt_label for part in parts))
        if not labels:
            labels = [task_prompt.label if previous is None else repair_prompt.label]
        label = "+".join(labels)
        if not state.unusable:
            found, problems = bodies()
            if problems:
                state.unusable.update(key for key, _ in problems)
                parts = [
                    replace(p, error=next((e for k, e in problems if k == p.paragraph), p.error))
                    for p in parts
                ]
        if state.unusable:
            problems_text = [f"paragraph {p.paragraph}: {p.error}" for p in parts if p.error]
            return Proposal(
                label, total, extract_error="; ".join(problems_text), parts=tuple(parts)
            )
        state.assembled = renderer.render(layout, found)
        return Proposal(label, total, code=state.assembled.code, parts=tuple(parts))

    def _targets(previous: Attempt) -> list[_Unit]:
        if state.unusable:
            return [u for u in units if u.key in state.unusable]
        failed = previous.failed_runs
        if failed and state.assembled is not None:
            first = failed[0].result
            if first.returncode != 0 and not first.timed_out:
                stderr = first.stderr.decode("utf-8", errors="replace")
                name = renderer.error_paragraph(stderr, state.assembled)
                chosen = [u for u in units if u.paragraph.name == name]
                if chosen:
                    return chosen
        return list(units)

    return propose


def _body_error(generation: Generation) -> str | None:
    if generation.truncated:
        return (
            f"the reply was cut off at the output limit of {generation.output_tokens} tokens;"
            " a paragraph body is only a few lines, do not repeat lines"
        )
    return None


def _extract(reply: str, languages: tuple[str, ...]) -> str:
    """The code block, or the whole reply when the model wrote bare code."""
    try:
        return extract_code(reply, languages)
    except TranslationError:
        if "```" in reply or not reply.strip():
            raise
        return reply


def _add_up(parts: list[Part]) -> Generation:
    """One Generation for the attempt: the replies with their paragraph names, summed."""
    generations = [part.generation for part in parts]
    return Generation(
        text="\n\n".join(f"## {part.paragraph}\n\n{part.generation.text}" for part in parts),
        model=generations[0].model if generations else "",
        prompt_tokens=sum(g.prompt_tokens for g in generations),
        output_tokens=sum(g.output_tokens for g in generations),
        duration_s=sum(g.duration_s for g in generations),
        truncated=any(g.truncated for g in generations),
    )
