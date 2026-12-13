"""Proof of concept: translate one COBOL sample to Python or PHP and prove it.

    python engine/poc.py samples/01-payroll [--target php] [--mode program] [--max-attempts 3]

Steps:
  1. read the COBOL, reject unsupported constructs, map PIC types by rules
  2. run the original COBOL on every test case (samples/<name>/cases/*/input.txt);
     each output must match that case's expected_output.txt
  3. ask Ollama for a translation (temperature 0, fixed seed), run it in the
     target's sandbox on every case and compare with the COBOL output;
     on a crash or a difference, send the error back to the model and try again,
     up to --max-attempts translations in total (stops early on identical code,
     or before a repair prompt that would repeat)

Modes:
  paragraphs (default)  rules generate the whole program except the paragraph
                        bodies (engine/translate/skeleton*.py); the model writes
                        one body per call, and a repair redoes only the
                        paragraphs that need it
  program               the model writes the whole program in one call

Everything is written to .work/<sample>/: program.cbl, and in <target>/
translated.py or translated.php (the last attempt), attempt_N.* and
llm_response_N.md for every attempt, and translation.json (model, prompt
versions, seed, every attempt and case, result). A translation counts as passed
only when every case of its last attempt passes. The work is done by
engine.pipeline, which the job worker uses too.

Exit codes: 0 = equivalent, 1 = not equivalent, 2 = could not run the check.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from engine.cobol.datatypes import PictureError, UnsupportedConstructError
from engine.llm.ollama_client import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_URL,
    OllamaClient,
    OllamaError,
)
from engine.llm.prompts import load_prompt
from engine.pipeline import (
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_MODEL,
    DEFAULT_SEED,
    LAYOUT_MODES,
    MODES,
    REPO_ROOT,
    TARGETS,
    CaseInput,
    CobolReferenceError,
    Settings,
    Target,
    TranslationOutcome,
    Workspace,
    analyse,
    ollama_generate,
    prompt_of,
    run_reference,
    sample_copybooks,
    sample_dir,
    sample_inputs,
    translate,
)
from engine.translate.common import TranslationError
from engine.translate.repair_loop import Attempt, Generate, error_summary
from engine.verify.sandbox import Sandbox, SandboxError

SPACE_NOTE = "spaces are shown as ·"

EXIT_PASS, EXIT_FAIL, EXIT_ERROR = 0, 1, 2


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        return run(args)
    except CobolReferenceError as exc:
        print(f"✗ {exc}")
        print(_indent(exc.detail))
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
    parser.add_argument(
        "--mode",
        choices=MODES,
        default=os.environ.get("MODE", "expressions"),
        help="expressions: rules write each paragraph, the model fills the holes (default);"
        " paragraphs: rules write the skeleton, the model the bodies;"
        " program: the model writes the whole program",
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
    settings = Settings(
        model=args.model,
        seed=args.seed,
        ollama_url=args.ollama_url,
        max_attempts=args.max_attempts,
        max_output_tokens=args.max_output_tokens,
        mode=args.mode,
    )
    directory = sample_dir(args.sample)
    name = directory.name
    source = _read(directory / "program.cbl").decode("utf-8")
    inputs = sample_inputs(directory)

    _step(1, "Reading the COBOL and mapping PIC types")
    with_layout = args.mode in LAYOUT_MODES and args.translation is None
    analysis = analyse(
        source, copybooks=sample_copybooks(directory), target=target, with_layout=with_layout
    )
    print(_indent(analysis.type_table))
    layout = analysis.layout
    if layout is not None:
        print(
            f"  skeleton by rules: {len(layout.fields)} data items, {len(layout.groups)} records,"
            f" {len(layout.conditions)} conditions, {len(analysis.paragraphs)} paragraphs"
        )

    workspace = Workspace(name)
    workspace.write_program(analysis)
    sandbox = Sandbox(REPO_ROOT)
    _step(2, f"Running the original COBOL in the gnucobol sandbox ({len(inputs)} cases)")

    def matched(test: CaseInput) -> None:
        print(f"  ✓ {test.name}: COBOL output matches expected_output.txt")

    cases = run_reference(sandbox, workspace, inputs, on_case=matched)

    def on_attempt(attempt: Attempt) -> None:
        verdict = "✓ equivalent" if attempt.passed else "✗ " + _short_failure(attempt)
        generation = attempt.generation
        timing = f"{generation.output_tokens} tokens in {generation.duration_s:.0f} s"
        which = ""
        if attempt.parts and len(attempt.parts) < len(layout.paragraphs if layout else ()):
            which = ", " + " ".join(part.paragraph for part in attempt.parts)
        print(f"  attempt {attempt.number} ({prompt_of(attempt)}{which}, {timing}): {verdict}")

    def go(
        generate: Generate | None = None,
        manual_code: str | None = None,
        extra: dict[str, str] | None = None,
    ) -> TranslationOutcome:
        return translate(
            name=name,
            analysis=analysis,
            target=target,
            cases=cases,
            settings=settings,
            workspace=workspace,
            sandbox=sandbox,
            generate=generate,
            manual_code=manual_code,
            on_attempt=on_attempt,
            extra=extra,
        )

    if args.translation is not None:
        _step(3, f"Checking a given {target.label} file (no model call)")
        outcome = go(
            manual_code=_read(args.translation).decode("utf-8"),
            extra={"source_file": str(args.translation)},
        )
    else:
        _step(
            3,
            f"Translating to {target.label} and checking (up to {args.max_attempts} attempts)",
        )
        with OllamaClient(args.ollama_url) as client:
            print(
                f"  {args.mode} mode, model {args.model}, seed {args.seed}, temperature 0"
                + _prompt_labels(target, args.mode if with_layout else "program")
            )
            outcome = go(generate=ollama_generate(client, settings))
    return _report(name, target, outcome)


def _prompt_labels(target: Target, mode: str) -> str:
    if mode in LAYOUT_MODES:
        task = load_prompt(target.paragraph_prompt)
        repair = load_prompt(target.paragraph_repair_prompt)
    else:
        task, repair = target.task_prompt(), target.repair_prompt()
    labels = f", prompts {task.label} / {repair.label}"
    if mode == "expressions":
        expression = load_prompt(target.expression_prompt)
        expression_repair = load_prompt(target.expression_repair_prompt)
        labels += f", {expression.label} / {expression_repair.label}"
    return labels


def _report(name: str, target: Target, outcome: TranslationOutcome) -> int:
    print()
    result = outcome.result
    final = result.final
    translation = outcome.folder / target.file_name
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
    if result.stop_detail is not None:
        print(f"  {result.stop_detail}")
    print(_indent(final.failure()))
    print(f"  {translation}")
    return EXIT_FAIL


def _short_failure(attempt: Attempt) -> str:
    if attempt.parts and attempt.extract_error is not None:
        return attempt.extract_error[:160]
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


if __name__ == "__main__":
    sys.exit(main())
