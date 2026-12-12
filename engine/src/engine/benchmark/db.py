"""Load a finished or stopped benchmark into PostgreSQL (app/migrations/002_benchmark.sql).

The files in ``.work/bench-<key>/`` stay the source: loading again replaces
the benchmark's scores, so it is safe to repeat after a resume. Every query
uses parameters; nothing is built from strings.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from engine.benchmark.runner import CONFIG_FILE, RESULTS_FILE, BenchmarkError, load_results
from engine.benchmark.scoring import score


@dataclass(frozen=True)
class Imported:
    run_id: int
    scores: int
    status: str  # finished / unfinished


def expected_translations(config: dict[str, Any]) -> int:
    return (
        len(config["models"])
        * len(config["modes"])
        * len(config["samples"])
        * len(config["targets"])
        * int(config["runs"])
    )


def import_benchmark(conn: psycopg.Connection[Any], out: Path) -> Imported:
    """Upsert the benchmark of ``out`` (``.work/bench-<key>/``) with all its scores."""
    config_path = out / CONFIG_FILE
    if not config_path.is_file():
        raise BenchmarkError(f"no benchmark in {out} ({CONFIG_FILE} is missing)")
    config: dict[str, Any] = json.loads(config_path.read_text(encoding="utf-8"))
    cells, _ = load_results(out / RESULTS_FILE)
    prompts = _prompts(out / RESULTS_FILE)
    key = out.name.removeprefix("bench-")
    expected = expected_translations(config)
    status = "finished" if len(cells) >= expected else "unfinished"

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO benchmark_run (bench_key, started_at, models, modes, targets,"
            " sample_set, runs, status, translations_expected, config)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
            " ON CONFLICT (bench_key) DO UPDATE SET started_at = EXCLUDED.started_at,"
            " models = EXCLUDED.models, modes = EXCLUDED.modes, targets = EXCLUDED.targets,"
            " sample_set = EXCLUDED.sample_set, runs = EXCLUDED.runs,"
            " status = EXCLUDED.status, translations_expected = EXCLUDED.translations_expected,"
            " config = EXCLUDED.config, imported_at = now()"
            " RETURNING id",
            (
                key,
                config.get("started_at"),
                Jsonb(config["models"]),
                Jsonb(config["modes"]),
                Jsonb(config["targets"]),
                Jsonb(config["samples"]),
                config["runs"],
                status,
                expected,
                Jsonb(config),
            ),
        )
        row = cur.fetchone()
        assert row is not None
        run_id = int(row[0])
        cur.execute("DELETE FROM benchmark_score WHERE benchmark_run_id = %s", (run_id,))
        for cell in cells:
            parts = score(cell)
            cur.execute(
                "INSERT INTO benchmark_score (benchmark_run_id, model, mode, sample, target,"
                " run, passed, tests_total, tests_ran, tests_passed, repair_attempts,"
                " max_attempts, explanation_ok, score, score_runs, score_tests, score_repairs,"
                " score_explanation, prompt_tokens, output_tokens, llm_ms, duration_ms, error,"
                " prompts)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
                " %s, %s, %s, %s, %s, %s, %s)",
                (
                    run_id,
                    cell.model,
                    cell.mode,
                    cell.sample,
                    cell.target,
                    cell.run,
                    cell.passed,
                    cell.cases_total,
                    cell.cases_ran,
                    cell.cases_passed,
                    cell.attempts_used,
                    cell.max_attempts,
                    cell.explanation_ok,
                    round(parts.total, 2),
                    round(parts.runs, 3),
                    round(parts.tests, 3),
                    round(parts.repairs, 3),
                    round(parts.explanation, 3),
                    cell.prompt_tokens,
                    cell.output_tokens,
                    round(cell.llm_seconds * 1000),
                    round(cell.wall_seconds * 1000),
                    cell.error,
                    Jsonb(
                        prompts.get(
                            _key(cell.model, cell.mode, cell.sample, cell.target, cell.run), {}
                        )
                    ),
                ),
            )
    return Imported(run_id, len(cells), status)


def _key(
    model: str, mode: str, sample: str, target: str, run: int
) -> tuple[str, str, str, str, int]:
    return (model, mode, sample, target, run)


def _prompts(path: Path) -> dict[tuple[str, str, str, str, int], dict[str, Any]]:
    """The prompt names and versions of every translation line."""
    found: dict[tuple[str, str, str, str, int], dict[str, Any]] = {}
    if not path.exists():
        return found
    for text in path.read_text(encoding="utf-8").splitlines():
        if not text.strip():
            continue
        line = json.loads(text)
        if line.get("kind") == "translation":
            key = _key(
                line["model"], line["mode"], line["sample"], line["target"], int(line["run"])
            )
            found[key] = line.get("prompts", {})
    return found
