"""The worker against the real PostgreSQL and Redis of `make up`.

Each test gets a throwaway schema with every app migration applied (and a
throwaway Redis key prefix), so it never sees or changes the app's data. The
sandbox and the model are fakes: these tests check the job flow and what is
stored, not translations. They are skipped, with the reason, when PostgreSQL
or Redis is not running.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
import redis
from psycopg import sql

from engine.jobs.queue import JobQueue
from engine.jobs.store import Store, conninfo
from engine.jobs.worker import JobRunner
from engine.llm.ollama_client import Generation
from engine.pipeline import SAMPLES_DIR, Settings, analyse, sample_inputs
from engine.verify.sandbox import RunResult, Sandbox

MIGRATIONS = Path(__file__).resolve().parents[2] / "app" / "migrations"
PAYROLL = SAMPLES_DIR / "01-payroll"


@pytest.fixture
def conn() -> Iterator[psycopg.Connection[Any]]:
    try:
        connection = psycopg.connect(conninfo(), autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL is not reachable (make up): {exc}")
    schema = sql.Identifier(f"test_{secrets.token_hex(6)}")
    connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
    connection.execute(sql.SQL("SET search_path TO {}").format(schema))
    for migration in sorted(MIGRATIONS.glob("*.sql")):
        connection.execute(migration.read_text())
    try:
        yield connection
    finally:
        connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        connection.close()


class FakeSandbox(Sandbox):
    """COBOL prints the hand-checked output; a translation prints it only when it is GOOD."""

    def __init__(self, cobol: dict[bytes, bytes]) -> None:
        super().__init__(Path("/nonexistent"))
        self.cobol = cobol
        self.code = ""

    def run_cobol(self, key: str, stdin: bytes) -> RunResult:
        return RunResult(self.cobol[stdin], b"", 0, duration_s=0.25)

    def run_python(self, sample: str, stdin: bytes) -> RunResult:
        good = "GOOD" in self.code
        return RunResult(self.cobol[stdin] if good else b"wrong\n", b"", 0, duration_s=0.5)


def model(code: str) -> tuple[list[str], Any]:
    asked: list[str] = []

    def generate(prompt: str) -> Generation:
        asked.append(prompt)
        return Generation(f"```python\n{code}\n```", "fake-model", 10, 20, 1.0)

    return asked, generate


def explain_model(prompt: str, schema: dict[str, Any]) -> Generation:
    source = (PAYROLL / "program.cbl").read_text()
    paragraphs = {
        p.name: "Handles one step of the payroll run." for p in analyse(source).paragraphs
    }
    reply = {
        "program": "Reads employee hours and rates and prints the pay with totals.",
        "paragraphs": paragraphs,
    }
    return Generation(json.dumps(reply), "fake-model", 10, 20, 1.0)


def add_program(conn: psycopg.Connection[Any], source: str, with_cases: bool = True) -> int:
    project = conn.execute("INSERT INTO project (name) VALUES ('Demo') RETURNING id").fetchone()
    assert project is not None
    row = conn.execute(
        "INSERT INTO program (project_id, name, source, source_sha256, loc)"
        " VALUES (%s, 'PAYROLL', %s, repeat('0', 64), 1) RETURNING id",
        (project[0], source),
    ).fetchone()
    assert row is not None
    if with_cases:
        for test in sample_inputs(PAYROLL):
            conn.execute(
                "INSERT INTO test_case (program_id, name, input, expected_output)"
                " VALUES (%s, %s, %s, %s)",
                (row[0], test.name, test.stdin, test.expected),
            )
    return int(row[0])


def add_job(conn: psycopg.Connection[Any], program: int, kind: str, target: str | None) -> int:
    row = conn.execute(
        "INSERT INTO job (program_id, kind, target) VALUES (%s, %s, %s) RETURNING id",
        (program, kind, target),
    ).fetchone()
    assert row is not None
    return int(row[0])


def job_row(conn: psycopg.Connection[Any], job: int) -> tuple[Any, ...]:
    row = conn.execute(
        "SELECT status, error, started_at IS NOT NULL, finished_at IS NOT NULL FROM job"
        " WHERE id = %s",
        (job,),
    ).fetchone()
    assert row is not None
    return tuple(row)


def runner(
    conn: psycopg.Connection[Any],
    tmp_path: Path,
    code: str,
    cobol: dict[bytes, bytes] | None = None,
) -> tuple[JobRunner, FakeSandbox, list[str]]:
    outputs = cobol or {t.stdin: t.expected or b"" for t in sample_inputs(PAYROLL)}
    sandbox = FakeSandbox(outputs)
    sandbox.code = code
    asked, generate = model(code)
    return (
        JobRunner(
            store=Store(conn),
            sandbox=sandbox,
            settings=Settings(mode="program", max_attempts=1),
            generate=generate,
            generate_json=explain_model,
            work_root=tmp_path,
        ),
        sandbox,
        asked,
    )


def test_a_passing_translation_is_stored_with_every_test_run(
    conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    program = add_program(conn, (PAYROLL / "program.cbl").read_text())
    job = add_job(conn, program, "translate", "python")
    work, _, asked = runner(conn, tmp_path, "# GOOD")

    assert work.run(job) == "done"
    assert job_row(conn, job) == ("done", None, True, True)
    assert len(asked) == 1
    row = conn.execute(
        "SELECT target, mode, model, prompt_name, prompt_version, status, attempts, code,"
        " record->>'status' FROM translation WHERE job_id = %s",
        (job,),
    ).fetchone()
    assert row is not None
    assert row[:3] == ("python", "program", "fake-model")
    assert row[3] == "translate_python" and row[4] >= 1
    assert row[5:] == ("passed", 1, "# GOOD\n", "passed")
    runs = conn.execute(
        "SELECT c.name, r.passed, r.reference = c.expected_output, r.actual_output,"
        " r.duration_ms FROM test_run r JOIN test_case c ON c.id = r.test_case_id"
        " ORDER BY c.name"
    ).fetchall()
    assert [(r[0], r[1], r[2], r[4]) for r in runs] == [
        ("01-basic", True, True, 500),
        ("02-empty", True, True, 500),
        ("03-boundaries", True, True, 500),
    ]
    assert (tmp_path / f"job-{job}" / "program.cbl").is_file()
    assert (tmp_path / f"job-{job}" / "python" / "translation.json").is_file()


def test_a_failing_translation_still_ends_the_job_as_done(
    conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    program = add_program(conn, (PAYROLL / "program.cbl").read_text())
    job = add_job(conn, program, "translate", "python")
    work, _, _ = runner(conn, tmp_path, "# BAD")

    assert work.run(job) == "done"
    status = conn.execute("SELECT status FROM translation WHERE job_id = %s", (job,)).fetchone()
    assert status == ("failed",)
    runs = conn.execute("SELECT passed, diff, actual_output FROM test_run").fetchall()
    assert len(runs) == 3
    assert all(
        not passed and "+wrong" in diff and bytes(out) == b"wrong\n" for passed, diff, out in runs
    )


def test_an_explanation_is_stored_with_its_checks(
    conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    program = add_program(conn, (PAYROLL / "program.cbl").read_text(), with_cases=False)
    job = add_job(conn, program, "explain", None)
    work, _, _ = runner(conn, tmp_path, "")

    assert work.run(job) == "done"
    row = conn.execute(
        "SELECT model, status, summary, paragraphs, problems FROM explanation WHERE job_id = %s",
        (job,),
    ).fetchone()
    assert row is not None
    assert row[0] == "fake-model"
    assert row[2].startswith("Reads employee hours")
    assert set(row[3]) == {"MAIN-PARA", "READ-EMPLOYEE", "CALC-PAY", "PRINT-LINE"}
    assert row[1] == ("passed_checks" if row[4] == [] else "failed_checks")


def test_an_unsupported_construct_fails_the_job_with_a_clear_message(
    conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    source = (PAYROLL / "program.cbl").read_text().replace("PIC 9(3)V99.", "PIC 9(3)V99 COMP-3.", 1)
    assert "COMP-3" in source
    program = add_program(conn, source)
    job = add_job(conn, program, "translate", "php")
    work, _, asked = runner(conn, tmp_path, "# GOOD")

    assert work.run(job) == "failed"
    status, error, _, finished = job_row(conn, job)
    assert (status, finished) == ("failed", True)
    assert "unsupported construct" in error and "COMP-3" in error
    assert asked == [], "nothing goes to the model"


def test_cobol_that_does_not_match_its_hand_checked_output_fails_the_job(
    conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    program = add_program(conn, (PAYROLL / "program.cbl").read_text())
    job = add_job(conn, program, "translate", "python")
    off = {t.stdin: b"something else\n" for t in sample_inputs(PAYROLL)}
    work, _, asked = runner(conn, tmp_path, "# GOOD", cobol=off)

    assert work.run(job) == "failed"
    error = job_row(conn, job)[1]
    assert "does not match its expected output" in error and "+something·else" in error
    assert asked == []


def test_a_job_that_is_not_queued_is_skipped_and_running_jobs_are_requeued(
    conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    program = add_program(conn, (PAYROLL / "program.cbl").read_text())
    job = add_job(conn, program, "translate", "python")
    conn.execute("UPDATE job SET status = 'running' WHERE id = %s", (job,))
    work, _, _ = runner(conn, tmp_path, "# GOOD")
    assert work.run(job) == "skipped"
    assert Store(conn).requeue_running() == 1
    assert job_row(conn, job)[0] == "queued"


def test_the_queue_is_first_in_first_out_and_recovers_working_jobs() -> None:
    client = redis.Redis(host="127.0.0.1", port=6379, socket_connect_timeout=3)
    try:
        client.ping()
    except redis.exceptions.ConnectionError as exc:
        pytest.skip(f"Redis is not reachable (make up): {exc}")
    prefix = f"test-{secrets.token_hex(6)}"
    queue = JobQueue(client, prefix)
    try:
        for job in (1, 2, 3):
            queue.push(job)
        assert queue.next(1) == 1
        assert queue.next(1) == 2
        queue.done(1)
        assert queue.recover() == [2], "2 was running when the worker stopped"
        assert [queue.next(1), queue.next(1), queue.next(1)] == [2, 3, None]
    finally:
        client.delete(queue.waiting, queue.working)
        client.close()
