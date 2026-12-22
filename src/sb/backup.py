"""Encrypted backup, a restore that proves it, and forgetting."""

from __future__ import annotations

import hashlib
import io
import json
import os
import secrets as random
import tarfile
import tempfile
import threading
from datetime import datetime
from pathlib import Path

import pyrage

from . import db, originals
from .config import Config, Problem, write_private
from .install import compose

# What must come back identical. The index is counted too, but it could always be rebuilt.
HASHED = (
    "original",
    "source",
    "container",
    "person",
    "identity",
    "item",
    "event",
    "event_person",
    "extraction",
    "asset",
)
COUNTED = ("passage", "unit", "calibration", "agent", "access_log", "forgotten", "gap")


def ensure_key(config: Config) -> None:
    path = config.path("backup-key.txt")
    if not path.exists():
        key = pyrage.x25519.Identity.generate()
        write_private(path, f"# public key: {key.to_public()}\n{key}\n".encode())


def _key(path: Path) -> pyrage.x25519.Identity:
    try:
        line = next(x for x in path.read_text().splitlines() if x.startswith("AGE-SECRET-KEY-"))
        return pyrage.x25519.Identity.from_str(line)
    except (OSError, StopIteration, pyrage.IdentityError):
        raise Problem(f"No backup key in {path}.") from None


def fingerprint(con) -> dict:
    """Counts, and a hash of every row of the registry."""
    result = {}
    for table in HASHED + COUNTED:
        digest = "md5(string_agg(md5(t::text), '' ORDER BY md5(t::text)))" if table in HASHED else "NULL"
        r = con.execute(f"SELECT count(*) AS n, {digest} AS h FROM {table} t").fetchone()
        result[table] = [r["n"], r["h"]]
    return result


class _Pipe(threading.Thread):
    """Runs the writer in a thread so that a backup of any size is encrypted without a plain copy on disk."""

    def __init__(self, work) -> None:
        super().__init__(daemon=True)
        self.work, self.error = work, None
        read, write = os.pipe()
        self.reader, self.writer = os.fdopen(read, "rb"), os.fdopen(write, "wb")

    def run(self) -> None:
        try:
            with self.writer:
                self.work(self.writer)
        except BrokenPipeError:
            pass
        except BaseException as e:  # told to the main thread by finish()
            self.error = e

    def finish(self) -> None:
        self.reader.close()
        self.join()
        if self.error:
            raise self.error


def backup(config: Config, destination: Path | None = None) -> tuple[Path, dict]:
    destination = destination or config.path("backups", f"sb-{datetime.now():%Y%m%d-%H%M%S}.tar.age")
    if destination.exists():
        raise Problem(f"{destination} already exists.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    key = _key(config.path("backup-key.txt"))
    with db.connect(config) as con, tempfile.TemporaryDirectory(dir=config.home) as folder:
        # The dump and the counts see the same instant, even with a sync running.
        con.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        snapshot = con.execute("SELECT pg_export_snapshot() AS s").fetchone()["s"]
        dump = Path(folder) / "database.dump"
        with dump.open("wb") as out:
            compose(
                "exec",
                "-T",
                "db",
                "pg_dump",
                "-U",
                "postgres",
                "-Fc",
                f"--snapshot={snapshot}",
                config.database,
                capture_output=False,
                stdout=out,
                stderr=-1,
            )
        with dump.open("rb") as f:
            dump_hash = hashlib.file_digest(f, "sha256").hexdigest()
        stored = [r["sha256"] for r in con.execute("SELECT sha256 FROM original ORDER BY sha256")]
        manifest = {
            "version": 1,
            "made_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "database": config.database,
            "dump_sha256": dump_hash,
            "tables": fingerprint(con),
            "originals": len(stored),
        }

        def write(out) -> None:
            with tarfile.open(fileobj=out, mode="w|") as tar:
                for name, data in (
                    ("manifest.json", json.dumps(manifest, indent=1).encode()),
                    ("config.toml", config.path("config.toml").read_bytes()),
                ):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
                tar.add(dump, "database.dump")
                for sha256 in stored:
                    tar.add(originals.path_of(config, sha256), f"originals/{sha256}")

        partial = destination.with_name(destination.name + ".partial")
        pipe = _Pipe(write)
        pipe.start()
        try:
            with open(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
                pyrage.encrypt_io(pipe.reader, out, [key.to_public()])
            pipe.finish()
            partial.replace(destination)
        finally:
            partial.unlink(missing_ok=True)
    return destination, manifest


def restore(config: Config, package: Path, check: bool, key: Path | None = None) -> dict:
    """With check, restores into a separate database, compares everything and removes it. Without it, restores for real
    into an installation that is still empty."""
    if not package.is_file():
        raise Problem(f"There is no file {package}.")
    identity = _key(key or config.path("backup-key.txt"))
    target = f"sb_check_{random.token_hex(4)}" if check else config.database
    if not check:
        with db.connect(config) as con:
            if con.execute("SELECT 1 FROM event LIMIT 1").fetchone():
                raise Problem(
                    "This installation already has data. Restore into a new one: another SB_HOME and sb init."
                )
    with tempfile.TemporaryDirectory(dir=config.home) as folder, package.open("rb") as encrypted:
        root, found = Path(folder), set()
        pipe = _Pipe(lambda out: pyrage.decrypt_io(encrypted, out, [identity]))
        pipe.start()
        try:
            with tarfile.open(fileobj=pipe.reader, mode="r|") as tar:
                for member in tar:
                    data = tar.extractfile(member)
                    if member.name.startswith("originals/") and data:
                        found.add(_check_original(config, data, member.name[10:], keep=not check))
                    elif member.name in ("manifest.json", "database.dump") and data:
                        with (root / member.name).open("wb") as out:
                            while block := data.read(1 << 20):
                                out.write(block)
                while pipe.reader.read(1 << 20):  # the end of the file carries the last authentication tag
                    pass
        except (tarfile.TarError, EOFError, OSError) as e:
            raise Problem(f"This backup is damaged or the key is not the right one: {pipe.error or e}") from None
        try:
            pipe.finish()
        except (pyrage.DecryptError, OSError) as e:
            raise Problem(f"This backup is damaged or the key is not the right one: {e}") from None
        manifest = json.loads((root / "manifest.json").read_text())
        with (root / "database.dump").open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != manifest["dump_sha256"]:
                raise Problem("The database inside the backup is damaged.")
        try:
            with db.connect(config, database="postgres", autocommit=True) as con:
                con.execute(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)')
                con.execute(f'CREATE DATABASE "{target}" TEMPLATE template0')
            with (root / "database.dump").open("rb") as f:
                compose("exec", "-T", "db", "pg_restore", "-U", "postgres", "--exit-on-error", "-d", target, stdin=f)
            with db.connect(config, database=target) as con:
                now = fingerprint(con)
                listed = {r["sha256"] for r in con.execute("SELECT sha256 FROM original")}
        finally:
            if check:
                with db.connect(config, database="postgres", autocommit=True) as con:
                    con.execute(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)')
    if different := [t for t, v in manifest["tables"].items() if now.get(t) != v]:
        raise Problem(f"The restored database is different in: {', '.join(different)}")
    if listed != found:
        raise Problem(f"The backup lacks {len(listed - found)} originals.")
    return manifest


def _check_original(config: Config, data, name: str, keep: bool) -> str:
    digest = hashlib.sha256()
    target = originals.path_of(config, name)
    if len(name) != 64 or not all(c in "0123456789abcdef" for c in name):
        raise Problem("There is a file with a strange name inside the backup.")
    if keep:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    partial = target.with_name(target.name + ".partial")
    out = open(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") if keep else None
    try:
        while block := data.read(1 << 20):
            digest.update(block)
            if out:
                out.write(block)
        if digest.hexdigest() != name:
            raise Problem(f"The original {name[:12]} is damaged inside the backup.")
        if out:
            out.close()
            partial.replace(target)
    finally:
        if out:
            out.close()
            partial.unlink(missing_ok=True)
    return name


# ---------------------------------------------------------------- forgetting


def forget(con, config: Config, source: str, conversation: str | None = None) -> dict:
    """Removes a source, or one conversation of it: every revision, the index, and originals nobody else uses."""
    s = con.execute("SELECT * FROM source WHERE name = %s", (source,)).fetchone()
    if not s:
        raise Problem(f'There is no source called "{source}".')
    if conversation:
        boxes = con.execute(
            "SELECT id, key FROM container WHERE source_id = %s AND name = %s", (s["id"], conversation)
        ).fetchall()
        if not boxes:
            raise Problem(
                f'There is no conversation called exactly "{conversation}" in {source}. See the names with: sb coverage'
            )
    else:
        boxes = con.execute("SELECT id, key FROM container WHERE source_id = %s", (s["id"],)).fetchall()
    ids = [b["id"] for b in boxes]
    con.execute("SET LOCAL sb.forget = 'on'")
    used = [
        r["sha256"]
        for r in con.execute(
            "SELECT original_sha256 AS sha256 FROM event WHERE container_id = ANY(%s) UNION"
            " SELECT a.original_sha256 FROM asset a JOIN event e ON e.id = a.event_id WHERE e.container_id = ANY(%s)",
            (ids, ids),
        )
    ]
    events = con.execute("SELECT count(*) AS n FROM event WHERE container_id = ANY(%s)", (ids,)).fetchone()["n"]
    con.execute(
        "UPDATE access_log SET event_ids = '{}' WHERE event_ids && ARRAY(SELECT id FROM event WHERE container_id = ANY(%s))",
        (ids,),
    )
    con.execute("DELETE FROM container WHERE id = ANY(%s)", (ids,))
    con.execute("DELETE FROM extraction x WHERE NOT EXISTS (SELECT 1 FROM asset a WHERE a.extraction_id = x.id)")
    con.execute(
        "DELETE FROM identity i WHERE NOT EXISTS (SELECT 1 FROM event e WHERE e.author_id = i.id)"
        " AND NOT EXISTS (SELECT 1 FROM event_person p WHERE p.identity_id = i.id)"
    )
    con.execute("DELETE FROM person p WHERE NOT EXISTS (SELECT 1 FROM identity i WHERE i.person_id = p.id)")
    if conversation:
        for b in boxes:
            con.execute(
                "INSERT INTO forgotten VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (source, hashlib.sha256(b["key"].encode()).hexdigest()),
            )
    else:
        con.execute("DELETE FROM source WHERE id = %s", (s["id"],))
    gone = [
        r["sha256"]
        for r in con.execute(
            "DELETE FROM original o WHERE sha256 = ANY(%s) AND NOT EXISTS (SELECT 1 FROM event e WHERE e.original_sha256 = o.sha256)"
            " AND NOT EXISTS (SELECT 1 FROM asset a WHERE a.original_sha256 = o.sha256) RETURNING sha256",
            (used,),
        )
    ]
    kept = len(used) - len(gone)
    con.commit()
    for sha256 in gone:
        originals.path_of(config, sha256).unlink(missing_ok=True)
    con.autocommit = True  # a deleted row stays in the file until the table is rewritten
    for table in (
        "event",
        "item",
        "asset",
        "extraction",
        "passage",
        "unit",
        "identity",
        "person",
        "original",
        "event_person",
        "container",
    ):
        con.execute(f"VACUUM FULL {table}")
    con.autocommit = False
    return {"events": events, "originals": len(gone), "originals_kept": kept}
