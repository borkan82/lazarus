"""PHP target: prompts and code extraction."""

from __future__ import annotations

from engine.llm.prompts import Prompt, load_prompt
from engine.translate.common import TranslationError, extract_code

PROMPT_NAME = "translate_php"
REPAIR_PROMPT_NAME = "repair_php"


def translation_prompt() -> Prompt:
    return load_prompt(PROMPT_NAME)


def repair_prompt() -> Prompt:
    return load_prompt(REPAIR_PROMPT_NAME)


def build_translation_prompt(prompt: Prompt, *, cobol_source: str, type_table: str) -> str:
    return prompt.render(COBOL_SOURCE=cobol_source.rstrip("\n"), TYPE_TABLE=type_table)


def extract_php_code(reply: str) -> str:
    """Return the first ```php block, or the only unlabelled block.

    The code must be a complete PHP file: it has to start with ``<?php``.
    """
    code = extract_code(reply, ("php",))
    if not code.lstrip().startswith("<?php"):
        raise TranslationError("the PHP code block does not start with <?php")
    return code
