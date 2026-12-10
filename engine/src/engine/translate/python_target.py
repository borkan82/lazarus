"""Python target: prompts and code extraction."""

from __future__ import annotations

from engine.llm.prompts import Prompt, load_prompt
from engine.translate.common import TranslationError, extract_code

__all__ = [
    "PROMPT_NAME",
    "REPAIR_PROMPT_NAME",
    "TranslationError",
    "build_translation_prompt",
    "extract_python_code",
    "repair_prompt",
    "translation_prompt",
]

PROMPT_NAME = "translate_python"
REPAIR_PROMPT_NAME = "repair_python"


def translation_prompt() -> Prompt:
    return load_prompt(PROMPT_NAME)


def repair_prompt() -> Prompt:
    return load_prompt(REPAIR_PROMPT_NAME)


def build_translation_prompt(prompt: Prompt, *, cobol_source: str, type_table: str) -> str:
    return prompt.render(COBOL_SOURCE=cobol_source.rstrip("\n"), TYPE_TABLE=type_table)


def extract_python_code(reply: str) -> str:
    """Return the first ```python block, or the only unlabelled block."""
    return extract_code(reply, ("python", "py", "python3"))
