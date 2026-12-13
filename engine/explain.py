"""Explain one COBOL sample in plain language with a local model.

    python engine/explain.py samples/01-payroll [--reply FILE]

Steps:
  1. read the COBOL, reject unsupported constructs, map PIC types and find the
     paragraphs (and what each one PERFORMs) by rules
  2. ask Ollama for a program summary and one summary per paragraph, as JSON
     in a fixed schema (temperature 0, fixed seed)
  3. check the reply by rules: valid JSON, every paragraph explained exactly
     once, no empty summaries, no names that are not in the program

Everything is written to .work/<sample>/explain/: explanation.md (readable),
explanation.json (record: model, prompt version, seed, checks, text) and
llm_response.md. The work is done by engine.pipeline, which the job worker
uses too. Passing the checks means the explanation is complete; its
content is not verified and is never reported as correct.

Exit codes: 0 = passed the checks, 1 = failed the checks, 2 = could not run.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from engine.cobol.datatypes import PictureError, UnsupportedConstructError
from engine.explain.explainer import explanation_prompt, render_paragraph_list
from engine.llm.ollama_client import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_URL,
    OllamaClient,
    OllamaError,
)
from engine.pipeline import (
    DEFAULT_MODEL,
    DEFAULT_SEED,
    ExplanationOutcome,
    Settings,
    Workspace,
    analyse,
    explain,
    ollama_generate_json,
    sample_copybooks,
    sample_dir,
)
from engine.verify.sandbox import SandboxError

EXIT_PASS, EXIT_FAIL, EXIT_ERROR = 0, 1, 2


class ExplainError(RuntimeError):
    """The sample or the reply file cannot be used."""


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        return run(args)
    except (
        UnsupportedConstructError,
        PictureError,
        OllamaError,
        ExplainError,
        SandboxError,
    ) as exc:
        print(f"✗ {exc}")
    return EXIT_ERROR


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Explain one COBOL sample in plain language.")
    parser.add_argument("sample", help="sample directory, e.g. samples/01-payroll")
    parser.add_argument("--model", default=os.environ.get("OLLAMA_MODEL", DEFAULT_MODEL))
    parser.add_argument(
        "--seed", type=int, default=int(os.environ.get("OLLAMA_SEED", DEFAULT_SEED))
    )
    parser.add_argument("--ollama-url", default=os.environ.get("OLLAMA_URL", DEFAULT_URL))
    parser.add_argument(
        "--max-output-tokens",
        type=int,
        default=int(os.environ.get("MAX_OUTPUT_TOKENS", DEFAULT_MAX_OUTPUT_TOKENS)),
        help="cut the model reply off after this many tokens (default %(default)s)",
    )
    parser.add_argument(
        "--reply",
        type=Path,
        help="check this saved reply instead of asking the model (for testing the harness)",
    )
    args = parser.parse_args(argv)
    if args.max_output_tokens < 1:
        parser.error("--max-output-tokens must be at least 1")
    return args


def run(args: argparse.Namespace) -> int:
    directory = sample_dir(args.sample)
    name = directory.name
    source = _read_text(directory / "program.cbl")
    settings = Settings(
        model=args.model,
        seed=args.seed,
        ollama_url=args.ollama_url,
        max_output_tokens=args.max_output_tokens,
    )

    print("[1/3] Reading the COBOL: PIC types and paragraphs by rules")
    analysis = analyse(source, copybooks=sample_copybooks(directory))
    print(_indent(render_paragraph_list(analysis.paragraphs)))
    workspace = Workspace(name)

    outcome: ExplanationOutcome
    if args.reply is not None:
        print(f"[2/3] Using the saved reply {args.reply} (harness test, not a model result)")
        outcome = explain(
            name=name,
            analysis=analysis,
            settings=settings,
            workspace=workspace,
            reply_text=_read_text(args.reply),
            extra={"reply_file": str(args.reply)},
        )
    else:
        label = explanation_prompt().label
        print(f"[2/3] Asking {args.model} (seed {args.seed}, temperature 0, {label})")
        with OllamaClient(args.ollama_url) as client:
            outcome = explain(
                name=name,
                analysis=analysis,
                settings=settings,
                workspace=workspace,
                generate=ollama_generate_json(client, settings),
            )
        generation = outcome.generation
        print(
            f"  {generation.output_tokens} tokens in {generation.duration_s:.0f} s"
            + (" (cut off at the output limit)" if generation.truncated else "")
        )

    print("[3/3] Checking the reply by rules")
    problems = outcome.explanation.problems
    if problems:
        print(f"❌ {name}: the explanation failed the rule checks")
        print(_indent("\n".join(f"- {problem}" for problem in problems)))
    else:
        print(f"✅ {name}: complete, and every name it uses exists (content not verified)")
    print(f"  {outcome.folder / 'explanation.md'}")
    return EXIT_FAIL if problems else EXIT_PASS


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ExplainError(f"cannot read {path}: {exc.strerror}") from exc


def _indent(text: str) -> str:
    return "\n".join(f"    {line}" for line in text.splitlines())


if __name__ == "__main__":
    sys.exit(main())
