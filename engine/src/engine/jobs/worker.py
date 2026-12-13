"""The job worker: runs explain and translate jobs queued by the PHP app.

    python -m engine.jobs.worker        (make worker)

It runs on the host, like poc.py, because it starts the sandbox containers
with `docker compose run`; no container gets the Docker socket. One worker
runs one job at a time (there is one GPU). Each job works in .work/job-<id>/.

A job ends as ``done`` when the pipeline ran to the end, whatever the result:
a translation that is not equivalent is stored with status ``failed`` and its
test runs. The job itself is ``failed`` only when the pipeline could not run,
with a message for the user (an unsupported construct, the original COBOL
failing on a case, Ollama unreachable, ...).
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from types import FrameType

import psycopg
import redis

from engine.cobol.datatypes import PictureError, UnsupportedConstructError
from engine.jobs.queue import JobQueue
from engine.jobs.store import Job, Store, conninfo
from engine.llm.ollama_client import OllamaClient, OllamaError
from engine.pipeline import (
    LAYOUT_MODES,
    REPO_ROOT,
    TARGETS,
    WORK_DIR,
    CobolReferenceError,
    GenerateJson,
    Settings,
    Workspace,
    analyse,
    explain,
    ollama_generate,
    ollama_generate_json,
    run_reference,
    translate,
)
from engine.translate.common import TranslationError
from engine.translate.repair_loop import Generate
from engine.verify.sandbox import Sandbox, SandboxError

log = logging.getLogger("engine.worker")

POLL_S = 5
MAX_ERROR_LENGTH = 4000


@dataclass
class JobRunner:
    store: Store
    sandbox: Sandbox
    settings: Settings
    generate: Generate
    generate_json: GenerateJson
    work_root: Path = WORK_DIR

    def run(self, job_id: int) -> str:
        """Run one job; returns its final status ('done', 'failed' or 'skipped')."""
        job = self.store.claim(job_id)
        if job is None:
            log.info("job %s is not queued any more, skipped", job_id)
            return "skipped"
        log.info("job %s: %s %s", job.id, job.kind, job.target or "")
        try:
            self._run(job)
        except Exception as exc:  # every failure ends the job, never the worker
            message = _user_message(exc)
            if message is None:
                log.error("job %s crashed:\n%s", job.id, traceback.format_exc())
                message = (
                    f"internal error ({type(exc).__name__}); the details are in the worker log"
                )
            self.store.finish(job.id, message[:MAX_ERROR_LENGTH])
            log.info("job %s failed: %s", job.id, message.splitlines()[0])
            return "failed"
        self.store.finish(job.id)
        log.info("job %s done", job.id)
        return "done"

    def _run(self, job: Job) -> None:
        program = self.store.program(job.program_id)
        workspace = Workspace(f"job-{job.id}", self.work_root)
        if job.kind == "explain":
            analysis = analyse(program.source, copybooks=program.copybooks)
            workspace.write_program(analysis)
            outcome = explain(
                name=program.name,
                analysis=analysis,
                settings=self.settings,
                workspace=workspace,
                generate=self.generate_json,
            )
            self.store.save_explanation(job, outcome)
            return

        if job.target not in TARGETS:
            raise ValueError(f"unknown target {job.target!r}")
        target = TARGETS[job.target]
        analysis = analyse(
            program.source,
            copybooks=program.copybooks,
            target=target,
            with_layout=self.settings.mode in LAYOUT_MODES,
        )
        workspace.write_program(analysis)
        tests = self.store.test_cases(program.id)
        cases = run_reference(self.sandbox, workspace, [test for _, test in tests.values()])
        translated = translate(
            name=program.name,
            analysis=analysis,
            target=target,
            cases=cases,
            settings=self.settings,
            workspace=workspace,
            sandbox=self.sandbox,
            generate=self.generate,
        )
        self.store.save_translation(
            job, translated, {name: id_ for name, (id_, _) in tests.items()}
        )


def _user_message(exc: Exception) -> str | None:
    """What to show the user, or None for an unexpected error (logged in full)."""
    if isinstance(exc, CobolReferenceError):
        return f"{exc}\n\n{exc.detail}".rstrip()
    if isinstance(
        exc,
        UnsupportedConstructError | PictureError | OllamaError | SandboxError | TranslationError,
    ):
        return str(exc)
    return None


@dataclass
class _Stop:
    requested: bool = False
    signals: list[int] = field(default_factory=list)

    def __call__(self, signum: int, frame: FrameType | None) -> None:
        self.requested = True
        self.signals.append(signum)
        log.info("stopping after the current job")


def main() -> int:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings.from_env()
    stop = _Stop()
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    # The socket timeout is longer than a blocking wait for a job, so a reply that
    # is lost (seen after a signal) ends in TimeoutError instead of hanging forever.
    client = redis.Redis(
        host=os.environ.get("REDIS_HOST", "127.0.0.1"),
        port=int(os.environ.get("REDIS_PORT", "6379")),
        socket_timeout=POLL_S + 5,
        socket_connect_timeout=5,
    )
    queue = JobQueue(client)
    with (
        psycopg.connect(conninfo(), autocommit=True) as conn,
        OllamaClient(settings.ollama_url) as ollama,
    ):
        store = Store(conn)
        requeued = store.requeue_running()
        recovered = queue.recover()
        if requeued or recovered:
            log.info("recovered %d running job(s), queue ids %s", requeued, recovered)
        runner = JobRunner(
            store=store,
            sandbox=Sandbox(REPO_ROOT),
            settings=settings,
            generate=ollama_generate(ollama, settings),
            generate_json=ollama_generate_json(ollama, settings),
        )
        log.info(
            "worker ready: model %s, %s mode, up to %d attempts",
            settings.model,
            settings.mode,
            settings.max_attempts,
        )
        while not stop.requested:
            try:
                job_id = queue.next(POLL_S)
            except (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError) as exc:
                if stop.requested:
                    break
                log.warning("Redis is not reachable (%s); trying again in %d s", exc, POLL_S)
                time.sleep(POLL_S)
                continue
            if job_id is None:
                continue
            try:
                runner.run(job_id)
            finally:
                queue.done(job_id)
    log.info("worker stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
