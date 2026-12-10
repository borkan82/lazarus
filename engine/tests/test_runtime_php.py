"""Runs the PHP runtime checks (tests/php/run_vectors.php) in the php sandbox image.

There is no PHP on the host, so the checks run in the same image that runs
translated PHP: no network, read-only. The image must exist (`make build`).
The test is skipped only when Docker itself is not installed.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from engine.runtime import cobol_runtime
from engine.translate import php_target
from engine.translate.common import TranslationError

IMAGE = "cobol-modernizer/php"
TESTS_DIR = Path(__file__).parent
RUNTIME_DIR = Path(cobol_runtime.__file__).parent


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker is not installed")
def test_php_runtime_matches_the_shared_vectors() -> None:
    image = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, check=False)
    assert image.returncode == 0, f"image {IMAGE} is missing: run `make build`"

    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network",
            "none",
            "--read-only",
            "-v",
            f"{RUNTIME_DIR}:/r:ro",
            "-v",
            f"{TESTS_DIR}:/t:ro",
            IMAGE,
            "php",
            "/t/php/run_vectors.php",
            "/r/cobol_runtime.php",
            "/t/runtime_vectors.json",
        ],
        input=b"AB\r\n",
        capture_output=True,
        timeout=120,
        check=False,
    )
    output = result.stdout.decode() + result.stderr.decode()
    assert result.returncode == 0, output
    assert ", 0 failed" in output


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker is not installed")
def test_php_prompt_example_matches_gnucobol(tmp_path: Path) -> None:
    """The worked example in translate_php.md must be a correct translation.

    Same COBOL example and input as the Python prompt; the expected output was
    measured with GnuCOBOL. This runs our own example code (not model output).
    """
    template = php_target.translation_prompt().template
    example = template.split("```php\n", 1)[1].split("```", 1)[0]
    (tmp_path / "translated.php").write_text(example)
    shutil.copyfile(RUNTIME_DIR / "cobol_runtime.php", tmp_path / "cobol_runtime.php")
    tmp_path.chmod(0o755)

    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network",
            "none",
            "--read-only",
            "-v",
            f"{tmp_path}:/p:ro",
            IMAGE,
            "php",
            "/p/translated.php",
        ],
        input=b"WIDGET  00201250\nGADGET  00100999\nEND\n",
        capture_output=True,
        timeout=120,
        check=False,
    )
    assert result.stderr == b""
    assert result.stdout == b"WIDGET    01     26.88\nGADGET    02     37.62\nLINES 02\n"


def test_extract_php_code() -> None:
    reply = "```php\n<?php\necho 1;\n```"
    assert php_target.extract_php_code(reply) == "<?php\necho 1;\n"


@pytest.mark.parametrize("reply", ["```php\necho 1;\n```", "no code at all"])
def test_extract_php_code_rejects_unusable_replies(reply: str) -> None:
    with pytest.raises(TranslationError):
        php_target.extract_php_code(reply)


def test_php_prompts_are_versioned() -> None:
    task, repair = php_target.translation_prompt(), php_target.repair_prompt()
    assert task.version >= 1
    assert repair.version >= 1
    assert task.placeholders == {"COBOL_SOURCE", "TYPE_TABLE"}
    assert repair.placeholders == {"TASK", "PREVIOUS_CODE", "FAILURE"}
