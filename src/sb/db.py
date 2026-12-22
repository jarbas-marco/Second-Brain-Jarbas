"""Connections. The owner writes; agents connect with a role that can only read."""

from __future__ import annotations

import sys
import time
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from .config import Config, Problem, secrets

MIGRATIONS = Path(__file__).parent / "migrations"


def connect(
    config: Config, role: str = "owner", database: str | None = None, autocommit: bool = False
) -> psycopg.Connection:
    s = secrets()
    user, password = ("sb_agent", s.get("agent_password")) if role == "agent" else ("postgres", s.get("db_password"))
    try:
        con = psycopg.connect(
            host="127.0.0.1",
            port=s.get("db_port"),
            dbname=database or config.database,
            user=user,
            password=password,
            row_factory=dict_row,
            autocommit=autocommit,
            connect_timeout=5,
            application_name="sb",
        )
    except psycopg.OperationalError as e:
        raise Problem(
            f"The database did not answer. Is Docker running? Try: sb doctor\n  {str(e).splitlines()[0]}"
        ) from None
    if role == "agent":
        con.read_only = True
    return con


def migrate(config: Config) -> list[str]:
    """Creates the role and the database if needed, then applies the migrations that are missing."""
    with connect(config, database="postgres", autocommit=True) as con:
        password = sql.Literal(secrets()["agent_password"])
        exists = con.execute("SELECT 1 FROM pg_roles WHERE rolname = 'sb_agent'").fetchone()
        con.execute(
            sql.SQL("{} ROLE sb_agent LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE").format(
                sql.SQL("ALTER" if exists else "CREATE"), password
            )
        )
        if not con.execute("SELECT 1 FROM pg_database WHERE datname = %s", (config.database,)).fetchone():
            con.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(config.database)))
    applied = []
    with connect(config) as con:
        con.execute("CREATE EXTENSION IF NOT EXISTS pg_search")
        con.execute("CREATE EXTENSION IF NOT EXISTS vector")
        con.execute("CREATE TABLE IF NOT EXISTS migration (name text PRIMARY KEY, at timestamptz DEFAULT now())")
        done = {r["name"] for r in con.execute("SELECT name FROM migration")}
        for file in sorted(MIGRATIONS.glob("*.sql")):
            if file.name not in done:
                con.execute(file.read_text(encoding="utf-8"))
                con.execute("INSERT INTO migration (name) VALUES (%s)", (file.name,))
                applied.append(file.name)
    return applied


@contextmanager
def single_writer(con: psycopg.Connection):
    """One writer at a time. Two at once would fight over revisions. The automatic capture works in short rounds,
    so a command typed by the owner only has to wait a little."""
    deadline, told = time.monotonic() + 1800, False
    while not con.execute("SELECT pg_try_advisory_lock(7331) AS ok").fetchone()["ok"]:
        con.commit()
        if time.monotonic() > deadline:
            raise Problem("Another sb command has been writing for half an hour. Try again when it finishes.")
        if not told:
            print("Waiting for the capture that is running to finish its round...", file=sys.stderr)
            told = True
        time.sleep(1)
    try:
        yield
    finally:
        con.rollback()
        con.execute("SELECT pg_advisory_unlock(7331)")
        con.commit()
