"""Build the Python translation prompt and pull the code out of the model's reply."""

from __future__ import annotations

import re

from engine.llm.prompts import Prompt, load_prompt

PROMPT_NAME = "translate_python"
REPAIR_PROMPT_NAME = "repair_python"

_FENCE = re.compile(r"```[ \t]*(?P<lang>[A-Za-z0-9_+-]*)[ \t]*\n(?P<code>.*?)```", re.DOTALL)


class TranslationError(ValueError):
    """The model's reply does not contain usable code."""


def translation_prompt() -> Prompt:
    return load_prompt(PROMPT_NAME)


def repair_prompt() -> Prompt:
    return load_prompt(REPAIR_PROMPT_NAME)


def build_translation_prompt(prompt: Prompt, *, cobol_source: str, type_table: str) -> str:
    return prompt.render(COBOL_SOURCE=cobol_source.rstrip("\n"), TYPE_TABLE=type_table)


def extract_python_code(reply: str) -> str:
    """Return the first ```python block, or the only unlabelled block."""
    blocks = [(m.group("lang").lower(), m.group("code")) for m in _FENCE.finditer(reply)]
    for lang, code in blocks:
        if lang in ("python", "py", "python3"):
            return code.rstrip() + "\n"
    unlabelled = [code for lang, code in blocks if not lang]
    if len(unlabelled) == 1:
        return unlabelled[0].rstrip() + "\n"
    raise TranslationError(f"no python code block in the reply ({len(blocks)} block(s) found)")
