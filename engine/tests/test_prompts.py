from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from engine.llm.prompts import PromptError, load_prompt
from engine.runtime import cobol_runtime
from engine.translate.python_target import (
    PROMPT_NAME,
    TranslationError,
    build_translation_prompt,
    extract_python_code,
    translation_prompt,
)


def test_translate_prompt_is_versioned_and_has_placeholders() -> None:
    prompt = translation_prompt()
    assert prompt.name == PROMPT_NAME
    assert prompt.version >= 1
    assert prompt.placeholders == {"COBOL_SOURCE", "TYPE_TABLE"}
    assert prompt.label == f"{PROMPT_NAME}@v{prompt.version}"


def test_prompt_example_matches_gnucobol(tmp_path: Path) -> None:
    """The worked example in the prompt must be a correct translation.

    The expected output was measured by running the example's COBOL in the
    gnucobol sandbox with this input. This runs our own example code (not
    model output) with the runtime, in a subprocess.
    """
    template = translation_prompt().template
    example = template.split("```python\n", 1)[1].split("```", 1)[0]
    (tmp_path / "example.py").write_text(example)
    shutil.copyfile(cobol_runtime.__file__, tmp_path / "cobol_runtime.py")

    result = subprocess.run(
        [sys.executable, "-E", "-s", str(tmp_path / "example.py")],
        input=b"WIDGET  00201250\nGADGET  00100999\nEND\n",
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.stderr == b""
    assert result.stdout == b"WIDGET    01     26.88\nGADGET    02     37.62\nLINES 02\n"


def test_render_fills_all_placeholders() -> None:
    text = build_translation_prompt(
        translation_prompt(), cobol_source="       STOP RUN.\n", type_table="01 A"
    )
    assert "{{" not in text
    assert "       STOP RUN." in text
    assert "01 A" in text


def test_render_rejects_missing_or_extra_values() -> None:
    prompt = translation_prompt()
    with pytest.raises(PromptError, match="missing"):
        prompt.render(COBOL_SOURCE="x")
    with pytest.raises(PromptError, match="unexpected"):
        prompt.render(COBOL_SOURCE="x", TYPE_TABLE="y", OTHER="z")


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("no front matter", "front matter"),
        ("---\nname: other\nversion: 1\n---\nbody", "name"),
        ("---\nname: p\nversion: x\n---\nbody", "version"),
        ("---\nname: p\nversion: 0\n---\nbody", "version"),
    ],
)
def test_load_prompt_validates_front_matter(tmp_path: Path, content: str, message: str) -> None:
    (tmp_path / "p.md").write_text(content)
    with pytest.raises(PromptError, match=message):
        load_prompt("p", tmp_path)


def test_load_prompt_missing_file(tmp_path: Path) -> None:
    with pytest.raises(PromptError, match="no prompt file"):
        load_prompt("nope", tmp_path)


def test_extract_python_block() -> None:
    reply = "Here you go:\n```python\nprint('hi')\n```\nDone."
    assert extract_python_code(reply) == "print('hi')\n"


def test_extract_prefers_python_over_other_blocks() -> None:
    reply = "```cobol\nDISPLAY 'X'.\n```\n```py\nx = 1\n```"
    assert extract_python_code(reply) == "x = 1\n"


def test_extract_single_unlabelled_block() -> None:
    assert extract_python_code("```\nx = 1\n```") == "x = 1\n"


@pytest.mark.parametrize("reply", ["print('no fence')", "```\na\n```\n```\nb\n```"])
def test_extract_fails_without_a_clear_block(reply: str) -> None:
    with pytest.raises(TranslationError):
        extract_python_code(reply)
