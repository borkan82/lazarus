"""Phase 1 proof of concept: translate one COBOL sample to Python and prove it.

    python engine/poc.py samples/01-payroll

Steps:
  1. read the COBOL, reject unsupported constructs, map PIC types by rules
  2. run the original COBOL in the gnucobol sandbox; it must match expected_output.txt
  3. ask Ollama for a Python translation (temperature 0, fixed seed)
  4. run the translation in the python sandbox on the same input and compare

The translation and a JSON record (model, prompt version, seed, result) are
written to .work/<sample>/. A translation counts as passed only when step 4
gives identical output.

Exit codes: 0 = equivalent, 1 = not equivalent, 2 = could not run the check.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from engine.cobol.data_division import read_program, render_type_table
from engine.cobol.datatypes import PictureError, UnsupportedConstructError
from engine.llm.ollama_client import DEFAULT_URL, OllamaClient, OllamaError
from engine.runtime import cobol_runtime
from engine.translate.python_target import (
    TranslationError,
    build_translation_prompt,
    extract_python_code,
    translation_prompt,
)
from engine.verify.diff import diff_outputs
from engine.verify.sandbox import RunResult, Sandbox, SandboxError

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = REPO_ROOT / "samples"
WORK_DIR = REPO_ROOT / ".work"
RUNTIME_FILE = Path(cobol_runtime.__file__)  # copied next to every translation

DEFAULT_MODEL = "qwen2.5-coder:3b"
DEFAULT_SEED = 42

EXIT_PASS, EXIT_FAIL, EXIT_ERROR = 0, 1, 2


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        return run(args)
    except (UnsupportedConstructError, PictureError) as exc:
        print(f"✗ {exc}")
    except (OllamaError, TranslationError, SandboxError) as exc:
        print(f"✗ {exc}")
    return EXIT_ERROR


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Translate one COBOL sample to Python and check equivalence."
    )
    parser.add_argument("sample", help="sample directory, e.g. samples/01-payroll")
    parser.add_argument("--model", default=os.environ.get("OLLAMA_MODEL", DEFAULT_MODEL))
    parser.add_argument(
        "--seed", type=int, default=int(os.environ.get("OLLAMA_SEED", DEFAULT_SEED))
    )
    parser.add_argument("--ollama-url", default=os.environ.get("OLLAMA_URL", DEFAULT_URL))
    parser.add_argument(
        "--translation",
        type=Path,
        help="check this Python file instead of asking the model (for testing the harness)",
    )
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> int:
    sample_dir = Path(args.sample).resolve()
    if sample_dir.parent != SAMPLES_DIR:
        raise SandboxError(f"{args.sample} is not a directory directly under {SAMPLES_DIR}")
    name = sample_dir.name
    source = _read(sample_dir / "program.cbl").decode("utf-8")
    stdin = _read(sample_dir / "input.txt")
    expected = _read(sample_dir / "expected_output.txt")

    _step(1, "Reading the COBOL and mapping PIC types")
    type_table = render_type_table(read_program(source))
    print(_indent(type_table))

    sandbox = Sandbox(REPO_ROOT)
    _step(2, "Running the original COBOL in the gnucobol sandbox")
    cobol = sandbox.run_cobol(name, stdin)
    if not cobol.ok:
        _show_failure("COBOL", cobol)
        return EXIT_ERROR
    reference_diff = diff_outputs(
        expected, cobol.stdout, expected_label="expected_output.txt", actual_label="COBOL"
    )
    if reference_diff is not None:
        print("✗ The COBOL output does not match expected_output.txt.")
        print("  Check the sample by hand; expected_output.txt is not changed by this tool.")
        print(_indent(reference_diff))
        return EXIT_ERROR
    print("  ✓ COBOL output matches expected_output.txt")

    work_dir = WORK_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {
        "sample": name,
        "cobol_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "target": "python",
        "runtime_sha256": hashlib.sha256(RUNTIME_FILE.read_bytes()).hexdigest(),
    }

    _step(3, "Translating to Python")
    if args.translation is not None:
        code = _read(args.translation).decode("utf-8")
        record.update(model="manual", source_file=str(args.translation))
        print(f"  using {args.translation} (no model call)")
    else:
        prompt = translation_prompt()
        text = build_translation_prompt(prompt, cobol_source=source, type_table=type_table)
        print(f"  model {args.model}, prompt {prompt.label}, seed {args.seed}, temperature 0")
        with OllamaClient(args.ollama_url) as client:
            generation = client.generate(model=args.model, prompt=text, seed=args.seed)
        (work_dir / "llm_response.md").write_text(generation.text, encoding="utf-8")
        record.update(
            model=generation.model,
            prompt_name=prompt.name,
            prompt_version=prompt.version,
            prompt_sha256=prompt.sha256,
            seed=args.seed,
            temperature=0.0,
            prompt_tokens=generation.prompt_tokens,
            output_tokens=generation.output_tokens,
            llm_duration_s=round(generation.duration_s, 2),
        )
        print(f"  {generation.output_tokens} tokens in {generation.duration_s:.1f} s")
        code = extract_python_code(generation.text)
    (work_dir / "translated.py").write_text(code, encoding="utf-8")
    shutil.copyfile(RUNTIME_FILE, work_dir / RUNTIME_FILE.name)

    _step(4, "Running the Python translation in the python sandbox")
    python = sandbox.run_python(name, stdin)
    result_diff = diff_outputs(
        cobol.stdout, python.stdout, expected_label="COBOL", actual_label="Python"
    )
    passed = python.ok and result_diff is None
    record.update(
        status="passed" if passed else "failed",
        python_returncode=python.returncode,
        python_timed_out=python.timed_out,
        diff=result_diff,
    )
    (work_dir / "translation.json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8"
    )

    print()
    if passed:
        print(f"✅ {name}: Python output is identical to COBOL")
        print(f"  {work_dir / 'translated.py'}")
        return EXIT_PASS
    print(f"❌ {name}: Python output differs from COBOL ({SPACE_NOTE})")
    if not python.ok:
        _show_failure("Python", python)
    if result_diff is not None:
        print(_indent(result_diff))
    print(f"  {work_dir / 'translated.py'}")
    return EXIT_FAIL


SPACE_NOTE = "spaces are shown as ·"


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError as exc:
        raise SandboxError(f"missing file {path}") from exc


def _step(number: int, title: str) -> None:
    print(f"[{number}/4] {title}")


def _indent(text: str) -> str:
    return "\n".join(f"    {line}" for line in text.splitlines())


def _show_failure(label: str, result: RunResult) -> None:
    reason = "timed out" if result.timed_out else f"exit code {result.returncode}"
    print(f"✗ {label} run failed ({reason})")
    stderr = result.stderr.decode("utf-8", errors="replace").strip()
    if stderr:
        print(_indent(stderr[-2000:]))


if __name__ == "__main__":
    sys.exit(main())
