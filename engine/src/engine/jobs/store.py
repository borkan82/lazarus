"""PostgreSQL access for the worker. The schema is app/migrations/*.sql.

Every query uses parameters; nothing is built from strings.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from engine.pipeline import CaseInput, ExplanationOutcome, TranslationOutcome
from engine.translate.repair_loop import clean_stderr


@dataclass(frozen=True)
class Job:
    id: int
    program_id: int
    kind: str  # explain / translate
    target: str | None  # python / php for translate


@dataclass(frozen=True)
class Program:
    id: int
    name: str
    source: str
    copybooks: dict[str, str] = field(default_factory=dict)  # of its project: name -> text


def conninfo(env: Mapping[str, str] = os.environ) -> str:
    """Connection settings for the worker on the host (see .env.example)."""
    return psycopg.conninfo.make_conninfo(
        host=env.get("DB_HOST", "127.0.0.1"),
        port=env.get("DB_PORT", "5432"),
        dbname=env.get("DB_NAME", "cobol"),
        user=env.get("DB_USER", "cobol"),
        password=env.get("DB_PASSWORD", "cobol"),
    )


class Store:
    def __init__(self, conn: psycopg.Connection[Any]) -> None:
        self.conn = conn

    def claim(self, job_id: int) -> Job | None:
        """Mark a queued job running. None when it is gone or not queued any more."""
        with self.conn.transaction(), self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "UPDATE job SET status = 'running', started_at = now(), error = NULL"
                " WHERE id = %s AND status = 'queued'"
                " RETURNING id, program_id, kind, target",
                (job_id,),
            )
            row = cur.fetchone()
        return (
            None if row is None else Job(row["id"], row["program_id"], row["kind"], row["target"])
        )

    def requeue_running(self) -> int:
        """At start-up (one worker only): jobs left running by a stopped worker go back."""
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.execute(
                "UPDATE job SET status = 'queued', started_at = NULL WHERE status = 'running'"
            )
            return cur.rowcount

    def program(self, program_id: int) -> Program:
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, project_id, name, source FROM program WHERE id = %s", (program_id,)
            )
            row = cur.fetchone()
            if row is None:
                raise LookupError(f"program {program_id} does not exist")
            cur.execute(
                "SELECT name, source FROM copybook WHERE project_id = %s ORDER BY name",
                (row["project_id"],),
            )
            copybooks = {book["name"]: book["source"] for book in cur.fetchall()}
        return Program(row["id"], row["name"], row["source"], copybooks)

    def test_cases(self, program_id: int) -> dict[str, tuple[int, CaseInput]]:
        """name -> (test_case id, input) in name order."""
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, name, input, expected_output FROM test_case"
                " WHERE program_id = %s ORDER BY name",
                (program_id,),
            )
            rows = cur.fetchall()
        return {
            row["name"]: (
                row["id"],
                CaseInput(
                    row["name"],
                    bytes(row["input"]),
                    None if row["expected_output"] is None else bytes(row["expected_output"]),
                ),
            )
            for row in rows
        }

    def save_explanation(self, job: Job, outcome: ExplanationOutcome) -> int:
        record = outcome.record
        explanation = outcome.explanation
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO explanation (program_id, job_id, model, prompt_version, status,"
                " summary, paragraphs, problems, record)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (
                    job.program_id,
                    job.id,
                    record["model"],
                    record.get("prompt_version", 0),
                    explanation.status,
                    explanation.program,
                    Jsonb(explanation.paragraphs),
                    Jsonb(explanation.problems),
                    Jsonb(record),
                ),
            )
            row = cur.fetchone()
        assert row is not None
        return int(row[0])

    def save_translation(
        self, job: Job, outcome: TranslationOutcome, case_ids: Mapping[str, int]
    ) -> int:
        """The translation and the test runs of its last attempt, in one transaction."""
        record = outcome.record
        final = outcome.result.final
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO translation (program_id, job_id, target, mode, model, prompt_name,"
                " prompt_version, status, attempts, stop_reason, code, record)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (
                    job.program_id,
                    job.id,
                    record["target"],
                    record["mode"],
                    record["model"],
                    record.get("prompt_name", "manual"),
                    record.get("prompt_version", 0),
                    record["status"],
                    record["attempts_used"],
                    record["stop_reason"],
                    final.code,
                    Jsonb(record),
                ),
            )
            row = cur.fetchone()
            assert row is not None
            translation_id = int(row[0])
            for run in final.runs:
                cur.execute(
                    "INSERT INTO test_run (translation_id, test_case_id, passed, reference,"
                    " actual_output, stderr, diff, duration_ms)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        translation_id,
                        case_ids[run.case.name],
                        run.passed,
                        run.case.reference,
                        run.result.stdout,
                        clean_stderr(run.result.stderr)[-20000:],
                        run.diff or "",
                        round(run.result.duration_s * 1000),
                    ),
                )
        return translation_id

    def finish(self, job_id: int, error: str | None = None) -> None:
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.execute(
                "UPDATE job SET status = %s, error = %s, finished_at = now() WHERE id = %s",
                ("failed" if error is not None else "done", error, job_id),
            )
