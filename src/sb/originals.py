"""The original comes first: stored once under its SHA-256, before anything is read from it."""

from __future__ import annotations

import email
import email.policy
import hashlib
import io
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from .config import Config, Problem


def folder(config: Config) -> Path:
    return config.path("originals")


def path_of(config: Config, sha256: str) -> Path:
    return folder(config) / sha256[:2] / sha256


def store(con, config: Config, data: bytes | Path, name: str) -> str:
    """Copies to a temporary file while hashing, then renames. A crash never leaves half an original."""
    root = folder(config)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    digest, size = hashlib.sha256(), 0
    descriptor, partial = tempfile.mkstemp(dir=root, prefix=".partial-")  # mkstemp creates it as 0600
    try:
        with (
            os.fdopen(descriptor, "wb") as out,
            io.BytesIO(data) if isinstance(data, bytes) else data.open("rb") as src,
        ):
            while block := src.read(1 << 20):
                digest.update(block)
                size += len(block)
                out.write(block)
            out.flush()
            os.fsync(out.fileno())
        sha256 = digest.hexdigest()
        final = path_of(config, sha256)
        if not final.exists():
            final.parent.mkdir(exist_ok=True, mode=0o700)
            os.replace(partial, final)
    finally:
        Path(partial).unlink(missing_ok=True)
    con.execute(
        "INSERT INTO original (sha256, name, bytes) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (sha256, name, size)
    )
    return sha256


def drop_if_unused(con, config: Config, sha256: str) -> None:
    """A second copy that brought nothing new is not evidence of anything. Calendars change some bytes on every read,
    and an unused copy would also be out of reach of `sb forget`."""
    con.execute("SET LOCAL sb.forget = 'on'")
    dropped = con.execute(
        "DELETE FROM original o WHERE sha256 = %s AND NOT EXISTS (SELECT 1 FROM event WHERE original_sha256 = o.sha256)"
        " AND NOT EXISTS (SELECT 1 FROM asset WHERE original_sha256 = o.sha256) RETURNING 1",
        (sha256,),
    ).fetchone()
    con.execute("SET LOCAL sb.forget = 'off'")
    if dropped:
        path_of(config, sha256).unlink(missing_ok=True)


def verify(config: Config, sha256: str) -> bool:
    path = path_of(config, sha256)
    if not path.is_file():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == sha256


def read_member(config: Config, sha256: str, member: str = "", limit: int = 1 << 30) -> bytes:
    """The bytes of an original, or of one file inside it: a zip entry or a MIME part."""
    path = path_of(config, sha256)
    if not path.is_file():
        raise Problem(f"The original {sha256[:12]} is missing from {folder(config)}.")
    if not member:
        return path.read_bytes()
    if member.startswith("part:"):
        message = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
        part = list(message.walk())[int(member[5:])]
        return part.get_payload(decode=True) or b""
    with zipfile.ZipFile(path) as z:
        if z.getinfo(member).file_size > limit:  # a zip can claim to be small and unpack to anything
            raise Problem(f"{member} is too large to read.")
        with z.open(member) as f:
            data = f.read(limit + 1)
    if len(data) > limit:
        raise Problem(f"{member} is too large to read.")
    return data


def copy_out(config: Config, sha256: str, destination: Path) -> None:
    shutil.copyfile(path_of(config, sha256), destination)
