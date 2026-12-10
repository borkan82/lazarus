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
llm_response.md. Passing the checks means the explanation is complete; its
content is not verified and is never reported as correct.

Exit codes: 0 = passed the checks, 1 = failed the checks, 2 = could not run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from engine.cobol.data_division import read_program, render_type_table
from engine.cobol.datatypes import PictureError, UnsupportedConstructError
from engine.cobol.procedure import read_paragraphs
from engine.explain.explainer import (
    build_explain_prompt,
    check_explanation,
    explanation_prompt,
    program_words,
    render_markdown,
    render_paragraph_list,
    response_schema,
)
from engine.llm.ollama_client import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_URL,
    Generation,
    OllamaClient,
    OllamaError,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = REPO_ROOT / "samples"
WORK_DIR = REPO_ROOT / ".work"

DEFAULT_MODEL = "qwen2.5-coder:3b"
DEFAULT_SEED = 42

EXIT_PASS, EXIT_FAIL, EXIT_ERROR = 0, 1, 2


class ExplainError(RuntimeError):
    """The sample or the reply file cannot be used."""


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        return run(args)
    except (UnsupportedConstructError, PictureError, OllamaError, ExplainError) as exc:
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
    sample_dir = Path(args.sample).resolve()
    if sample_dir.parent != SAMPLES_DIR:
        raise ExplainError(f"{args.sample} is not a directory directly under {SAMPLES_DIR}")
    name = sample_dir.name
    source = _read_text(sample_dir / "program.cbl")

    print("[1/3] Reading the COBOL: PIC types and paragraphs by rules")
    type_table = render_type_table(read_program(source))
    paragraphs = read_paragraphs(source)
    print(_indent(render_paragraph_list(paragraphs)))

    prompt = explanation_prompt()
    prompt_text = build_explain_prompt(
        prompt, cobol_source=source, type_table=type_table, paragraphs=paragraphs
    )
    record: dict[str, Any] = {
        "sample": name,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "cobol_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "paragraphs_found": [
            {"name": p.name, "line": p.line, "end_line": p.end_line, "performs": list(p.performs)}
            for p in paragraphs
        ],
    }

    if args.reply is not None:
        print(f"[2/3] Using the saved reply {args.reply} (harness test, not a model result)")
        generation = Generation(_read_text(args.reply), "manual", 0, 0, 0.0)
        record.update(model="manual", reply_file=str(args.reply))
    else:
        print(f"[2/3] Asking {args.model} (seed {args.seed}, temperature 0, {prompt.label})")
        schema = response_schema(paragraphs)
        with OllamaClient(args.ollama_url) as client:
            generation = client.generate(
                model=args.model,
                prompt=prompt_text,
                seed=args.seed,
                max_output_tokens=args.max_output_tokens,
                json_schema=schema,
            )
        print(
            f"  {generation.output_tokens} tokens in {generation.duration_s:.0f} s"
            + (" (cut off at the output limit)" if generation.truncated else "")
        )
        record.update(
            model=generation.model,
            prompt_name=prompt.name,
            prompt_version=prompt.version,
            prompt_sha256=prompt.sha256,
            seed=args.seed,
            temperature=0.0,
            max_output_tokens=args.max_output_tokens,
            response_schema_sha256=hashlib.sha256(
                json.dumps(schema, sort_keys=True).encode("utf-8")
            ).hexdigest(),
            prompt_tokens=generation.prompt_tokens,
            output_tokens=generation.output_tokens,
            llm_duration_s=round(generation.duration_s, 2),
            truncated=generation.truncated,
        )

    print("[3/3] Checking the reply by rules")
    explanation = check_explanation(generation.text, paragraphs, program_words(source))
    if generation.truncated:
        explanation.problems.insert(0, "the reply was cut off at the output limit")
    record.update(
        status=explanation.status,
        problems=explanation.problems,
        program=explanation.program,
        paragraphs=explanation.paragraphs,
    )

    work_dir = WORK_DIR / name / "explain"
    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "llm_response.md").write_text(generation.text, encoding="utf-8")
    (work_dir / "explanation.json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8"
    )
    generated_by = (
        "a saved reply (harness test)"
        if args.reply
        else (f"{generation.model} with {prompt.label}, seed {args.seed}")
    )
    report = render_markdown(
        sample=name, explanation=explanation, paragraphs=paragraphs, generated_by=generated_by
    )
    (work_dir / "explanation.md").write_text(report, encoding="utf-8")

    if explanation.problems:
        print(f"❌ {name}: the explanation failed the rule checks")
        print(_indent("\n".join(f"- {problem}" for problem in explanation.problems)))
    else:
        print(f"✅ {name}: complete, and every name it uses exists (content not verified)")
    print(f"  {work_dir / 'explanation.md'}")
    return EXIT_FAIL if explanation.problems else EXIT_PASS


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ExplainError(f"cannot read {path}: {exc.strerror}") from exc


def _indent(text: str) -> str:
    return "\n".join(f"    {line}" for line in text.splitlines())


if __name__ == "__main__":
    sys.exit(main())
