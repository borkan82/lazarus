"""Shared fixtures."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql

from engine.jobs.store import conninfo

MIGRATIONS = Path(__file__).resolve().parents[2] / "app" / "migrations"


@pytest.fixture
def conn() -> Iterator[psycopg.Connection[Any]]:
    """The PostgreSQL of `make up`, in a throwaway schema with every app migration applied.

    Skipped, with the reason, when PostgreSQL is not running.
    """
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
