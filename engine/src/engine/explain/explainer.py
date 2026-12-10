"""Explain step: prompt, response schema, rule checks and the readable report.

The model writes the text. Everything that can be checked by rules is checked
here: the reply must be JSON in the expected shape, every paragraph found by
:mod:`engine.cobol.procedure` must be explained exactly once, no summary may be
empty, and every COBOL-style name the text uses (WS-TOTAL, READ-LINE) must
exist in the program. Passing these checks says the explanation is complete
and names nothing that does not exist; it does not say the content is right.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from engine.cobol.data_division import normalise_source, tokenize
from engine.cobol.procedure import Paragraph
from engine.llm.prompts import Prompt, load_prompt

PROMPT_NAME = "explain"
MIN_PROGRAM_WORDS = 10
MIN_PARAGRAPH_WORDS = 3

STATUS_PASSED = "passed_checks"
STATUS_FAILED = "failed_checks"

# Upper-case words joined by hyphens, the way COBOL names are written.
_COBOL_NAME = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b")
_FENCE = re.compile(r"\A```[A-Za-z]*\s*\n(?P<body>.*?)\n?```\s*\Z", re.DOTALL)


@dataclass
class Explanation:
    program: str = ""
    paragraphs: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        return STATUS_PASSED if not self.problems else STATUS_FAILED


def explanation_prompt() -> Prompt:
    return load_prompt(PROMPT_NAME)


def render_paragraph_list(paragraphs: list[Paragraph]) -> str:
    if not paragraphs:
        return "(none: the program has no named paragraphs)"
    lines = []
    for paragraph in paragraphs:
        calls = ", ".join(paragraph.performs) if paragraph.performs else "nothing"
        lines.append(
            f"- {paragraph.name} (lines {paragraph.line}-{paragraph.end_line}), PERFORMs {calls}"
        )
    return "\n".join(lines)


def build_explain_prompt(
    prompt: Prompt, *, cobol_source: str, type_table: str, paragraphs: list[Paragraph]
) -> str:
    return prompt.render(
        COBOL_SOURCE=cobol_source.rstrip("\n"),
        TYPE_TABLE=type_table,
        PARAGRAPHS=render_paragraph_list(paragraphs),
    )


def response_schema(paragraphs: list[Paragraph]) -> dict[str, Any]:
    """JSON schema for Ollama's ``format``: one string per paragraph, by name.

    With it the model cannot leave a paragraph out or invent one, as long as
    the server enforces the schema. :func:`check_explanation` checks again.
    """
    names = [paragraph.name for paragraph in paragraphs]
    return {
        "type": "object",
        "properties": {
            "program": {"type": "string"},
            "paragraphs": {
                "type": "object",
                "properties": {name: {"type": "string"} for name in names},
                "required": names,
                "additionalProperties": False,
            },
        },
        "required": ["program", "paragraphs"],
        "additionalProperties": False,
    }


def program_words(source: str) -> frozenset[str]:
    """Every word of the program outside literals: data, paragraph and reserved names."""
    return frozenset(t.text for t in tokenize(normalise_source(source)) if not t.literal)


def check_explanation(
    reply: str, paragraphs: list[Paragraph], known_words: frozenset[str]
) -> Explanation:
    result = Explanation()
    data = _parse_json(reply, result)
    if data is None:
        return result

    program = data.get("program")
    if not isinstance(program, str):
        result.problems.append('"program" is missing or not a string')
    else:
        result.program = _one_line(program)
        if len(result.program.split()) < MIN_PROGRAM_WORDS:
            result.problems.append(
                f'"program" has fewer than {MIN_PROGRAM_WORDS} words: {result.program!r}'
            )

    given = data.get("paragraphs")
    if not isinstance(given, dict):
        result.problems.append('"paragraphs" is missing or not an object')
        given = {}
    expected = [paragraph.name for paragraph in paragraphs]
    for name in expected:
        value = given.get(name)
        if not isinstance(value, str):
            result.problems.append(f"paragraph {name} is not explained")
            continue
        summary = _one_line(value)
        result.paragraphs[name] = summary
        if len(summary.split()) < MIN_PARAGRAPH_WORDS:
            result.problems.append(
                f"paragraph {name}: fewer than {MIN_PARAGRAPH_WORDS} words: {summary!r}"
            )
    for name in given:
        if name not in expected:
            result.problems.append(f"explains a paragraph that does not exist: {name}")

    texts = [result.program, *result.paragraphs.values()]
    unknown = sorted({w for text in texts for w in _COBOL_NAME.findall(text)} - known_words)
    if unknown:
        result.problems.append(f"names that are not in the program: {', '.join(unknown)}")
    return result


def _parse_json(reply: str, result: Explanation) -> dict[str, Any] | None:
    text = reply.strip()
    fenced = _FENCE.match(text)
    if fenced is not None:
        text = fenced.group("body")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        result.problems.append(f"the reply is not valid JSON: {exc}")
        return None
    if not isinstance(data, dict):
        result.problems.append("the reply is not a JSON object")
        return None
    return data


def _one_line(text: str) -> str:
    return " ".join(text.split())


def render_markdown(
    *,
    sample: str,
    explanation: Explanation,
    paragraphs: list[Paragraph],
    generated_by: str,
) -> str:
    """A readable report. It says plainly that only the rule checks were done."""
    if explanation.status == STATUS_PASSED:
        verdict = "passed the rule checks (complete, names exist)"
    else:
        verdict = "FAILED the rule checks"
    lines = [
        f"# {sample}: explanation",
        "",
        f"> Generated by {generated_by}. It {verdict}. The content itself is not verified:",
        "> read it as a draft and check it against the code.",
        "",
    ]
    if explanation.problems:
        lines += ["## Problems found", ""]
        lines += [f"- {problem}" for problem in explanation.problems]
        lines.append("")
    lines += ["## Program", "", explanation.program or "(missing)", "", "## Paragraphs", ""]
    for paragraph in paragraphs:
        calls = ", ".join(paragraph.performs) if paragraph.performs else "none"
        lines += [
            f"### {paragraph.name}",
            "",
            f"Lines {paragraph.line}-{paragraph.end_line}. PERFORMs: {calls}.",
            "",
            explanation.paragraphs.get(paragraph.name, "(missing)"),
            "",
        ]
    return "\n".join(lines).rstrip("\n") + "\n"
