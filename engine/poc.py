"""Proof of concept: translate one COBOL sample to Python or PHP and prove it.

    python engine/poc.py samples/01-payroll [--target php] [--max-attempts 3]

Steps:
  1. read the COBOL, reject unsupported constructs, map PIC types by rules
  2. run the original COBOL on every test case (samples/<name>/cases/*/input.txt);
     each output must match that case's expected_output.txt
  3. ask Ollama for a translation (temperature 0, fixed seed), run it in the
     target's sandbox on every case and compare with the COBOL output;
     on a crash or a difference, send the error back to the model and try again,
     up to --max-attempts translations in total (stops early on identical code)

Everything is written to .work/<sample>/<target>/: translated.py or
translated.php (the last attempt), attempt_N.* and llm_response_N.md for every
attempt, and translation.json (model, prompt versions, seed, every attempt and
case, result). A translation counts as passed only when every case of its last
attempt passes.

Exit codes: 0 = equivalent, 1 = not equivalent, 2 = could not run the check.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from engine.cobol.data_division import read_program, render_type_table
from engine.cobol.datatypes import PictureError, UnsupportedConstructError
from engine.llm.ollama_client import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_URL,
    Generation,
    OllamaClient,
    OllamaError,
)
from engine.llm.prompts import Prompt
from engine.runtime import cobol_runtime
from engine.translate import php_target, python_target
from engine.translate.common import TranslationError
from engine.translate.repair_loop import (
    Attempt,
    Case,
    LoopResult,
    error_summary,
    translate_until_equivalent,
)
from engine.verify.diff import diff_outputs
from engine.verify.sandbox import RunResult, Sandbox, SandboxError

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = REPO_ROOT / "samples"
WORK_DIR = REPO_ROOT / ".work"
RUNTIME_DIR = Path(cobol_runtime.__file__).parent

DEFAULT_MODEL = "qwen2.5-coder:3b"
DEFAULT_SEED = 42
DEFAULT_MAX_ATTEMPTS = 3
SPACE_NOTE = "spaces are shown as ·"

EXIT_PASS, EXIT_FAIL, EXIT_ERROR = 0, 1, 2


@dataclass(frozen=True)
class Target:
    name: str  # "python" / "php": work folder and record
    label: str  # "Python" / "PHP": messages and diffs
    suffix: str  # file extension of the translation
    fence: str  # code-block language for --translation files
    runtime: Path  # copied next to every translation
    task_prompt: Callable[[], Prompt]
    repair_prompt: Callable[[], Prompt]
    build_prompt: Callable[..., str]
    extract: Callable[[str], str]
    run: Callable[[Sandbox, str, bytes], RunResult]

    @property
    def file_name(self) -> str:
        return f"translated{self.suffix}"


TARGETS = {
    "python": Target(
        "python",
        "Python",
        ".py",
        "python",
        RUNTIME_DIR / "cobol_runtime.py",
        python_target.translation_prompt,
        python_target.repair_prompt,
        python_target.build_translation_prompt,
        python_target.extract_python_code,
        Sandbox.run_python,
    ),
    "php": Target(
        "php",
        "PHP",
        ".php",
        "php",
        RUNTIME_DIR / "cobol_runtime.php",
        php_target.translation_prompt,
        php_target.repair_prompt,
        php_target.build_translation_prompt,
        php_target.extract_php_code,
        Sandbox.run_php,
    ),
}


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
        description="Translate one COBOL sample to Python or PHP and check equivalence."
    )
    parser.add_argument("sample", help="sample directory, e.g. samples/01-payroll")
    parser.add_argument(
        "--target", choices=sorted(TARGETS), default=os.environ.get("TARGET", "python")
    )
    parser.add_argument("--model", default=os.environ.get("OLLAMA_MODEL", DEFAULT_MODEL))
    parser.add_argument(
        "--seed", type=int, default=int(os.environ.get("OLLAMA_SEED", DEFAULT_SEED))
    )
    parser.add_argument("--ollama-url", default=os.environ.get("OLLAMA_URL", DEFAULT_URL))
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=int(os.environ.get("MAX_ATTEMPTS", DEFAULT_MAX_ATTEMPTS)),
        help="translations in total: the first one plus repairs (default %(default)s)",
    )
    parser.add_argument(
        "--max-output-tokens",
        type=int,
        default=int(os.environ.get("MAX_OUTPUT_TOKENS", DEFAULT_MAX_OUTPUT_TOKENS)),
        help="cut a model reply off after this many tokens; it counts as failed"
        " (default %(default)s)",
    )
    parser.add_argument(
        "--translation",
        type=Path,
        help="check this file instead of asking the model (for testing the harness)",
    )
    args = parser.parse_args(argv)
    if args.max_attempts < 1:
        parser.error("--max-attempts must be at least 1")
    if args.max_output_tokens < 1:
        parser.error("--max-output-tokens must be at least 1")
    return args


def run(args: argparse.Namespace) -> int:
    target = TARGETS[args.target]
    sample_dir = Path(args.sample).resolve()
    if sample_dir.parent != SAMPLES_DIR:
        raise SandboxError(f"{args.sample} is not a directory directly under {SAMPLES_DIR}")
    name = sample_dir.name
    source = _read(sample_dir / "program.cbl").decode("utf-8")
    case_dirs = sorted(path for path in (sample_dir / "cases").glob("*") if path.is_dir())
    if not case_dirs:
        raise SandboxError(f"no test cases in {sample_dir / 'cases'}")

    _step(1, "Reading the COBOL and mapping PIC types")
    type_table = render_type_table(read_program(source))
    print(_indent(type_table))

    sandbox = Sandbox(REPO_ROOT)
    _step(2, f"Running the original COBOL in the gnucobol sandbox ({len(case_dirs)} cases)")
    cases: list[Case] = []
    for case_dir in case_dirs:
        stdin = _read(case_dir / "input.txt")
        expected = _read(case_dir / "expected_output.txt")
        cobol = sandbox.run_cobol(name, stdin)
        if not cobol.ok:
            _show_failure(f"COBOL, case {case_dir.name}", cobol)
            return EXIT_ERROR
        reference_diff = diff_outputs(
            expected, cobol.stdout, expected_label="expected_output.txt", actual_label="COBOL"
        )
        if reference_diff is not None:
            print(f"✗ Case {case_dir.name}: COBOL output does not match expected_output.txt.")
            print("  Check the case by hand; expected_output.txt is not changed by this tool.")
            print(_indent(reference_diff))
            return EXIT_ERROR
        cases.append(Case(case_dir.name, stdin, cobol.stdout))
        print(f"  ✓ {case_dir.name}: COBOL output matches expected_output.txt")

    work_dir = _fresh_work_dir(name, target)
    task, repair = target.task_prompt(), target.repair_prompt()
    task_text = target.build_prompt(task, cobol_source=source, type_table=type_table)
    record: dict[str, Any] = {
        "sample": name,
        "cobol_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "target": target.name,
        "runtime_sha256": hashlib.sha256(target.runtime.read_bytes()).hexdigest(),
    }

    def run_code(code: str, stdin: bytes) -> RunResult:
        (work_dir / target.file_name).write_text(code, encoding="utf-8")
        shutil.copyfile(target.runtime, work_dir / target.runtime.name)
        return target.run(sandbox, name, stdin)

    def on_attempt(attempt: Attempt) -> None:
        number = attempt.number
        (work_dir / f"llm_response_{number}.md").write_text(
            attempt.generation.text, encoding="utf-8"
        )
        if attempt.code is not None:
            (work_dir / f"attempt_{number}{target.suffix}").write_text(
                attempt.code, encoding="utf-8"
            )
        verdict = "✓ equivalent" if attempt.passed else "✗ " + _short_failure(attempt)
        timing = (
            f"{attempt.generation.output_tokens} tokens in {attempt.generation.duration_s:.0f} s"
        )
        print(f"  attempt {number} ({_prompt_of(attempt)}, {timing}): {verdict}")

    loop_args: dict[str, Any] = {
        "task_prompt": task,
        "task_text": task_text,
        "repair_prompt": repair,
        "cases": cases,
        "extract": target.extract,
        "run": run_code,
        "target": target.label,
        "on_attempt": on_attempt,
    }
    if args.translation is not None:
        _step(3, f"Checking a given {target.label} file (no model call)")
        code = _read(args.translation).decode("utf-8")
        record.update(model="manual", source_file=str(args.translation))
        manual = Generation(f"```{target.fence}\n{code}```", "manual", 0, 0, 0.0)
        result = translate_until_equivalent(
            generate=lambda _prompt: manual, max_attempts=1, **loop_args
        )
    else:
        _step(
            3,
            f"Translating to {target.label} and checking (up to {args.max_attempts} attempts)",
        )
        print(
            f"  model {args.model}, seed {args.seed}, temperature 0, prompts {task.label}"
            f" / {repair.label}"
        )
        record.update(
            model=args.model,
            prompt_name=task.name,
            prompt_version=task.version,
            prompt_sha256=task.sha256,
            repair_prompt_name=repair.name,
            repair_prompt_version=repair.version,
            repair_prompt_sha256=repair.sha256,
            seed=args.seed,
            temperature=0.0,
            max_attempts=args.max_attempts,
            max_output_tokens=args.max_output_tokens,
        )
        with OllamaClient(args.ollama_url) as client:
            result = translate_until_equivalent(
                generate=lambda text: client.generate(
                    model=args.model,
                    prompt=text,
                    seed=args.seed,
                    max_output_tokens=args.max_output_tokens,
                ),
                max_attempts=args.max_attempts,
                **loop_args,
            )

    _write_record(work_dir, record, result)
    return _report(name, target, work_dir, result)


def _fresh_work_dir(name: str, target: Target) -> Path:
    work_dir = WORK_DIR / name / target.name
    work_dir.mkdir(parents=True, exist_ok=True)
    for pattern in ("attempt_*", "llm_response*.md", "translated.*", "translation.json"):
        for old in work_dir.glob(pattern):
            old.unlink()
    return work_dir


def _write_record(work_dir: Path, record: dict[str, Any], result: LoopResult) -> None:
    final = result.final
    record.update(
        status="passed" if result.passed else "failed",
        attempts_used=len(result.attempts),
        passed_on_attempt=final.number if result.passed else None,
        stop_reason=result.stop_reason,
        attempts=[_attempt_record(attempt) for attempt in result.attempts],
    )
    if record.get("model") not in (None, "manual"):
        record["model"] = final.generation.model
    (work_dir / "translation.json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8"
    )


def _attempt_record(attempt: Attempt) -> dict[str, Any]:
    generation = attempt.generation
    entry: dict[str, Any] = {
        "number": attempt.number,
        "prompt": _prompt_of(attempt),
        "prompt_tokens": generation.prompt_tokens,
        "output_tokens": generation.output_tokens,
        "llm_duration_s": round(generation.duration_s, 2),
        "truncated": generation.truncated,
        "passed": attempt.passed,
    }
    if attempt.extract_error is not None:
        entry["extract_error"] = attempt.extract_error
    if attempt.runs:
        entry["cases"] = [
            {
                "case": run.case.name,
                "passed": run.passed,
                "returncode": run.result.returncode,
                "timed_out": run.result.timed_out,
            }
            for run in attempt.runs
        ]
    if not attempt.passed:
        entry["failure"] = attempt.failure()
    return entry


def _report(name: str, target: Target, work_dir: Path, result: LoopResult) -> int:
    print()
    final = result.final
    translation = work_dir / target.file_name
    if result.passed:
        print(
            f"✅ {name}: {target.label} output is identical to COBOL in all "
            f"{len(final.runs)} cases (attempt {final.number} of {len(result.attempts)})"
        )
        print(f"  {translation}")
        return EXIT_PASS
    print(
        f"❌ {name}: {target.label} not equivalent after {len(result.attempts)} "
        f"attempt(s), stopped: {result.stop_reason} ({SPACE_NOTE})"
    )
    print(_indent(final.failure()))
    print(f"  {translation}")
    return EXIT_FAIL


def _prompt_of(attempt: Attempt) -> str:
    return "manual" if attempt.generation.model == "manual" else attempt.prompt_label


def _short_failure(attempt: Attempt) -> str:
    if attempt.generation.truncated:
        return f"reply cut off at the output limit ({attempt.generation.output_tokens} tokens)"
    if attempt.extract_error is not None:
        return "no usable code block"
    failed = attempt.failed_runs
    if not failed:
        return "not run"
    first = failed[0]
    summary = f"{len(failed)}/{len(attempt.runs)} cases failed, first {first.case.name}: "
    if first.result.timed_out:
        return summary + "timed out"
    if first.result.returncode != 0:
        return summary + f"crashed: {error_summary(first.result.stderr)}"
    return summary + "output differs"


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError as exc:
        raise SandboxError(f"missing file {path}") from exc


def _step(number: int, title: str) -> None:
    print(f"[{number}/3] {title}")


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
