"""Benchmark local models on COBOL translation and explanation (Phase 4).

    python engine/bench.py --models qwen2.5-coder:3b,llama3.2:3b [--modes paragraphs,expressions]
                           [--runs 3] [--samples 01-payroll,...] [--targets python,php]
                           [--id ID]
    python engine/bench.py --summary --id ID     (summary.md of a stopped benchmark)
    python engine/bench.py --import --id ID      (load into PostgreSQL; a run does it at its end)

For every model, run and sample: one explanation (scored by the rule checks),
then one translation per mode and target, each proven by the equivalence tests
in the sandboxes, with the same repair loop as poc.py. See
docs/benchmark-method.md for the scoring.

Results go to .work/bench-<id>/: config.json, results.jsonl (one line per
explanation and per translation, written as it finishes) and summary.md. Give
the same --id again to resume a benchmark that stopped; finished translations
are skipped. Each translation's files are in .work/b<id>-<model>-<sample>-<mode>-r<run>/.

Exit codes: 0 = finished, 2 = could not run.
"""

from __future__ import annotations

import argparse
import io
import os
import subprocess
import sys
from datetime import UTC, datetime

import psycopg

from engine.benchmark.db import import_benchmark
from engine.benchmark.runner import (
    CONFIG_FILE,
    SUMMARY_FILE,
    BenchConfig,
    BenchmarkError,
    ModelCalls,
    Progress,
    check_bench_id,
    missing_models,
    run_benchmark,
    write_summary,
)
from engine.benchmark.scoring import CellResult, score
from engine.cobol.datatypes import PictureError, UnsupportedConstructError
from engine.jobs.store import conninfo
from engine.llm.ollama_client import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_URL,
    OllamaClient,
    OllamaError,
)
from engine.pipeline import (
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_SEED,
    MODES,
    REPO_ROOT,
    SAMPLES_DIR,
    TARGETS,
    WORK_DIR,
    CobolReferenceError,
    Settings,
    ollama_generate,
    ollama_generate_json,
    sample_dir,
)
from engine.verify.sandbox import Sandbox, SandboxError

EXIT_DONE, EXIT_ERROR = 0, 2


def main(argv: list[str] | None = None) -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(line_buffering=True)  # progress shows up in a log file
    args = _parse_args(argv)
    try:
        return run(args)
    except CobolReferenceError as exc:
        print(f"✗ {exc}\n{exc.detail}")
    except (
        BenchmarkError,
        OllamaError,
        SandboxError,
        UnsupportedConstructError,
        PictureError,
    ) as exc:
        print(f"✗ {exc}")
    except KeyboardInterrupt:
        print(f"\nstopped; resume with --id {args.id}")
    return EXIT_ERROR


def _split(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in text.split(",") if part.strip())


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Benchmark local models on the COBOL samples.")
    parser.add_argument(
        "--models",
        type=_split,
        default=_split(os.environ.get("BENCH_MODELS", "")),
        help="comma-separated Ollama models (default: $BENCH_MODELS)",
    )
    parser.add_argument("--modes", type=_split, default=("paragraphs", "expressions"))
    parser.add_argument("--targets", type=_split, default=tuple(TARGETS))
    parser.add_argument(
        "--samples", type=_split, default=(), help="sample names (default: every sample)"
    )
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument(
        "--summary",
        action="store_true",
        help="only write summary.md of benchmark --id from its saved results (no model calls)",
    )
    parser.add_argument(
        "--import",
        dest="load",
        action="store_true",
        help="only load benchmark --id into PostgreSQL from its saved results (no model calls)",
    )
    parser.add_argument(
        "--unload-models",
        type=_split,
        default=(),
        help="models Ollama unloads after every request (for a model that only partly"
        " fits on the GPU and runs out of RAM otherwise)",
    )
    parser.add_argument(
        "--id",
        default=datetime.now().strftime("%Y%m%d-%H%M%S"),
        help="benchmark id; an existing one is resumed (default: the current time)",
    )
    parser.add_argument(
        "--seed", type=int, default=int(os.environ.get("OLLAMA_SEED", DEFAULT_SEED))
    )
    parser.add_argument("--ollama-url", default=os.environ.get("OLLAMA_URL", DEFAULT_URL))
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=int(os.environ.get("MAX_ATTEMPTS", DEFAULT_MAX_ATTEMPTS)),
    )
    parser.add_argument(
        "--max-output-tokens",
        type=int,
        default=int(os.environ.get("MAX_OUTPUT_TOKENS", DEFAULT_MAX_OUTPUT_TOKENS)),
    )
    args = parser.parse_args(argv)
    if args.summary or args.load:
        return args
    if not args.models:
        parser.error("give --models (or set BENCH_MODELS)")
    for mode in args.modes:
        if mode not in MODES:
            parser.error(f"unknown mode {mode!r}; choose from {', '.join(MODES)}")
    return args


def run(args: argparse.Namespace) -> int:
    bench_id = check_bench_id(args.id)
    if args.summary:
        out = WORK_DIR / f"bench-{bench_id}"
        if not (out / CONFIG_FILE).is_file():
            raise BenchmarkError(f"no benchmark {bench_id} in {WORK_DIR}")
        path = write_summary(out)
        print(path.read_text(encoding="utf-8"))
        print(path)
        return EXIT_DONE
    if args.load:
        out = WORK_DIR / f"bench-{bench_id}"
        with psycopg.connect(conninfo(), connect_timeout=5) as conn:
            imported = import_benchmark(conn, out)
        print(
            f"benchmark {bench_id}: {imported.scores} scores loaded into PostgreSQL"
            f" (benchmark_run {imported.run_id}, {imported.status})"
        )
        return EXIT_DONE
    names = args.samples or tuple(
        sorted(p.name for p in SAMPLES_DIR.iterdir() if (p / "program.cbl").is_file())
    )
    config = BenchConfig(
        models=args.models,
        modes=args.modes,
        samples=tuple(sample_dir(SAMPLES_DIR / name) for name in names),
        targets=args.targets,
        runs=args.runs,
        seed=args.seed,
        max_attempts=args.max_attempts,
        max_output_tokens=args.max_output_tokens,
        ollama_url=args.ollama_url,
        unload_models=args.unload_models,
    )
    with OllamaClient(args.ollama_url) as client:
        pulled = client.models()
        missing = missing_models(config.models, pulled)
        if missing:
            raise BenchmarkError(
                f"not pulled in Ollama: {', '.join(missing)}"
                f" (make pull-model OLLAMA_MODEL=...); pulled: {', '.join(pulled) or 'none'}"
            )
        sizes = client.model_sizes()

        def calls_for(settings: Settings) -> ModelCalls:
            return ModelCalls(
                ollama_generate(client, settings), ollama_generate_json(client, settings)
            )

        total = len(config.models) * config.runs * len(names) * len(config.modes)
        print(
            f"Benchmark {bench_id}: {', '.join(config.models)} x {', '.join(config.modes)}"
            f" x {len(names)} samples x {', '.join(config.targets)} x {config.runs} runs"
            f" = {total * len(config.targets)} translations"
        )
        print("  the original COBOL runs first on every sample")
        cells = run_benchmark(
            config,
            bench_id=bench_id,
            sandbox=Sandbox(REPO_ROOT),
            calls_for=calls_for,
            progress=Progress(on_cell=_print_cell, on_explanation=_print_explanation),
            extra_config={
                "git_commit": _git_commit(),
                "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "model_sizes": {m: sizes.get(m) for m in config.models},
            },
        )
    summary = WORK_DIR / f"bench-{bench_id}" / SUMMARY_FILE
    print()
    print(summary.read_text(encoding="utf-8"))
    print(f"{len(cells)} translations; {summary}")
    _load_quietly(bench_id)
    return EXIT_DONE


def _load_quietly(bench_id: str) -> None:
    """Load the results into PostgreSQL; a database that is down only gets a warning."""
    try:
        with psycopg.connect(conninfo(), connect_timeout=5) as conn:
            imported = import_benchmark(conn, WORK_DIR / f"bench-{bench_id}")
    except psycopg.Error as exc:
        first = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        print(
            f"! not loaded into PostgreSQL ({first}); later: make bench-import BENCH_ID={bench_id}"
        )
        return
    print(f"loaded into PostgreSQL: benchmark_run {imported.run_id}, {imported.scores} scores")


def _print_explanation(model: str, sample: str, run: int, ok: bool) -> None:
    verdict = "passed the checks" if ok else "failed the checks"
    print(f"  {model} run {run} {sample}: explanation {verdict}")


def _print_cell(cell: CellResult, number: int, total: int) -> None:
    if cell.error is not None:
        verdict = f"could not run: {cell.error[:120]}"
    elif cell.passed:
        verdict = f"✓ passed on attempt {cell.attempts_used}"
    else:
        verdict = f"✗ {cell.cases_passed}/{cell.cases_total} cases"
    print(
        f"  [{number}/{total}] {cell.model} {cell.mode} {cell.sample} {cell.target}"
        f" run {cell.run}: {verdict}, score {score(cell).total:.0f}"
        f" ({cell.output_tokens} tokens, {cell.wall_seconds:.0f} s)"
    )


def _git_commit() -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
