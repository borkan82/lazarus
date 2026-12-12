"""Shared fixtures.

Tests that need PostgreSQL or Redis (`make up`) are skipped, with the reason,
when the service is not running. With REQUIRE_SERVICES=1 (set in CI) they fail
instead, so a broken service setup cannot pass as a row of skips.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NoReturn

import psycopg
import pytest
import redis
from psycopg import sql

from engine.jobs.store import conninfo

MIGRATIONS = Path(__file__).resolve().parents[2] / "app" / "migrations"


def unavailable(reason: str) -> NoReturn:
    """Skip, or fail when REQUIRE_SERVICES=1."""
    if os.environ.get("REQUIRE_SERVICES") == "1":
        pytest.fail(f"{reason} (REQUIRE_SERVICES=1)")
    pytest.skip(reason)


@pytest.fixture
def conn() -> Iterator[psycopg.Connection[Any]]:
    """The PostgreSQL of `make up`, in a throwaway schema with every app migration applied."""
    try:
        connection = psycopg.connect(conninfo(), autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        unavailable(f"PostgreSQL is not reachable (make up): {exc}")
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


@pytest.fixture
def redis_client() -> Iterator[redis.Redis]:
    """The Redis of `make up`; each test uses its own key prefix."""
    client = redis.Redis(
        host=os.environ.get("REDIS_HOST", "127.0.0.1"),
        port=int(os.environ.get("REDIS_PORT", "6379")),
        socket_connect_timeout=3,
    )
    try:
        client.ping()
    except redis.exceptions.ConnectionError as exc:
        unavailable(f"Redis is not reachable (make up): {exc}")
    try:
        yield client
    finally:
        client.close()
