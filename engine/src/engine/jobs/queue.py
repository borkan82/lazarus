"""The Redis job queue between the PHP app and the worker.

The app pushes a job id (as text) onto the left of ``<prefix>:jobs`` with
LPUSH, after it has inserted the job row with status ``queued``. The worker
moves the oldest id to ``<prefix>:jobs:working`` with BLMOVE while it runs the
job, and removes it when the job is finished, so a job a crashed worker was
running is not lost: recover() puts it back. PostgreSQL keeps the job status;
Redis only says what to run next.
"""

from __future__ import annotations

from typing import Protocol

DEFAULT_PREFIX = "cobol"


class RedisLike(Protocol):
    """The few Redis commands the queue uses (redis.Redis satisfies it)."""

    def lpush(self, name: str, *values: str) -> int: ...

    def blmove(
        self, first_list: str, second_list: str, timeout: int, src: str = ..., dest: str = ...
    ) -> bytes | str | None: ...

    def lmove(
        self, first_list: str, second_list: str, src: str, dest: str
    ) -> bytes | str | None: ...

    def lrem(self, name: str, count: int, value: str) -> int: ...


class JobQueue:
    def __init__(self, redis: RedisLike, prefix: str = DEFAULT_PREFIX) -> None:
        self.redis = redis
        self.waiting = f"{prefix}:jobs"
        self.working = f"{prefix}:jobs:working"

    def push(self, job_id: int) -> None:
        self.redis.lpush(self.waiting, str(job_id))

    def next(self, timeout_s: int) -> int | None:
        """The oldest waiting job id, or None after ``timeout_s`` with nothing to do."""
        value = self.redis.blmove(self.waiting, self.working, timeout_s, "RIGHT", "LEFT")
        return None if value is None else _job_id(value)

    def done(self, job_id: int) -> None:
        self.redis.lrem(self.working, 1, str(job_id))

    def recover(self) -> list[int]:
        """Put the jobs a stopped worker was running back in front of the queue."""
        recovered = []
        while (value := self.redis.lmove(self.working, self.waiting, "LEFT", "RIGHT")) is not None:
            recovered.append(_job_id(value))
        return recovered


def _job_id(value: bytes | str) -> int:
    text = value.decode() if isinstance(value, bytes) else value
    return int(text)
