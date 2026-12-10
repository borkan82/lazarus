"""Shared pieces of the translation targets."""

from __future__ import annotations

import re

_FENCE = re.compile(r"```[ \t]*(?P<lang>[A-Za-z0-9_+-]*)[ \t]*\n(?P<code>.*?)```", re.DOTALL)


class TranslationError(ValueError):
    """The model's reply does not contain usable code."""


def extract_code(reply: str, languages: tuple[str, ...]) -> str:
    """Return the first fenced block labelled with one of ``languages``,
    or the only unlabelled block."""
    blocks = [(m.group("lang").lower(), m.group("code")) for m in _FENCE.finditer(reply)]
    for lang, code in blocks:
        if lang in languages:
            return code.rstrip() + "\n"
    unlabelled = [code for lang, code in blocks if not lang]
    if len(unlabelled) == 1:
        return unlabelled[0].rstrip() + "\n"
    raise TranslationError(
        f"no {languages[0]} code block in the reply ({len(blocks)} block(s) found)"
    )
