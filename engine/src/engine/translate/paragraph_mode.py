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
from dataclasses import dataclass, field
from typing import Protocol

from engine.cobol.procedure import Paragraph
from engine.llm.ollama_client import Generation
from engine.llm.prompts import Prompt
from engine.translate.common import TranslationError, extract_code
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


@dataclass
class _State:
    bodies: dict[str, str] = field(default_factory=dict)
    shown: dict[str, str] = field(default_factory=dict)  # the model's last body, even if unusable
    unusable: set[str] = field(default_factory=set)
    assembled: Assembled | None = None
    prompts: dict[str, str] = field(default_factory=dict)  # the last prompt sent per paragraph


def _check_not_repeated(prompts: list[tuple[Paragraph, str]], state: _State) -> None:
    """Raise RepeatedPromptError when the attempt is certain to fail as the last one did.

    With deterministic settings a paragraph that gets the same prompt as last
    time gets the same reply. So the attempt cannot pass when a paragraph whose
    reply could not be used would get its last prompt again, and it cannot
    change at all when every paragraph asked for would.
    """
    repeated = [p.name for p, text in prompts if state.prompts.get(p.name) == text]
    stuck = [name for name in repeated if name in state.unusable]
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
) -> Propose:
    """Build the proposer the shared loop calls once per attempt.

    ``rule_lines_prompt`` adds the starting body to the task of a paragraph that
    has statements rules translate; other paragraphs get the task prompt alone.
    """
    lines = source.splitlines()
    api = renderer.api_listing(layout)
    outlines = {p.name: renderer.outline(source, p, layout) for p in layout.paragraphs}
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

    def prompt_for(paragraph: Paragraph, previous: Attempt | None) -> str:
        if previous is None:
            return task_text(paragraph)
        return repair_prompt.render(
            TASK=task_text(paragraph).rstrip("\n"),
            FUNCTION=ident(paragraph.name),
            PREVIOUS_BODY=state.shown.get(paragraph.name, "(no usable body)"),
            FAILURE=previous.failure(),
        )

    def propose(previous: Attempt | None) -> Proposal:
        targets = list(layout.paragraphs) if previous is None else _targets(previous)
        label = task_prompt.label if previous is None else repair_prompt.label
        # Every prompt first: if the attempt cannot turn out differently, ask nothing.
        prompts = [(paragraph, prompt_for(paragraph, previous)) for paragraph in targets]
        _check_not_repeated(prompts, state)
        parts: list[Part] = []
        for paragraph, prompt_text in prompts:
            function = ident(paragraph.name)
            state.prompts[paragraph.name] = prompt_text
            generation = generate(prompt_text)
            error = _body_error(generation)
            if error is None:
                try:
                    body = renderer.normalise_body(_extract(generation.text, languages), function)
                except TranslationError as exc:
                    error = str(exc)
                else:
                    state.shown[paragraph.name] = body
                    outline = outlines[paragraph.name]
                    error = (
                        (outline.problems(body) if outline is not None else None)
                        or cobol_left_in(body)
                        or renderer.check_body(body, layout)
                    )
                    if error is None:
                        state.bodies[paragraph.name] = body
                        state.unusable.discard(paragraph.name)
            if error is not None:
                state.unusable.add(paragraph.name)
            parts.append(Part(paragraph.name, label, generation, error))

        total = _add_up(parts)
        if state.unusable:
            problems = [f"paragraph {p.paragraph}: {p.error}" for p in parts if p.error]
            return Proposal(label, total, extract_error="; ".join(problems), parts=tuple(parts))
        state.assembled = renderer.render(layout, state.bodies)
        return Proposal(label, total, code=state.assembled.code, parts=tuple(parts))

    def _targets(previous: Attempt) -> list[Paragraph]:
        if state.unusable:
            return [p for p in layout.paragraphs if p.name in state.unusable]
        failed = previous.failed_runs
        if failed and state.assembled is not None:
            first = failed[0].result
            if first.returncode != 0 and not first.timed_out:
                stderr = first.stderr.decode("utf-8", errors="replace")
                name = renderer.error_paragraph(stderr, state.assembled)
                if name is not None:
                    return [p for p in layout.paragraphs if p.name == name]
        return list(layout.paragraphs)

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
