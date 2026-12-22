"""`sb init` and `sb doctor`: the containers, the passwords, the models, and whether each one works."""

from __future__ import annotations

import logging
import os
import secrets as random
import shutil
import socket
import subprocess
import time
import warnings
from pathlib import Path

from . import db
from .config import (
    REPO,
    TEMPLATE,
    Config,
    Problem,
    home,
    machine_timezone,
    save_secrets,
    secrets,
    variable,
    write_private,
)
from .providers import MODELS, _local, local_speech_model, ollama_models, save_download
from .search import SOURCES, late

OLLAMA = "http://127.0.0.1:11434"
TESSDATA = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/{}.traineddata"
TESSDATA_SHA256 = {
    "eng": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
    "por": "c4932b937207a9514b7514d518b931a99938c02a28a5a5a553f8599ed58b7deb",
    "spa": "6f2e04d02774a18f01bed44b1111f2cd7f3ba7ac9dc4373cd3f898a40ea6b464",
    "chi_sim": "a5fcb6f0db1e1d6d8522f39db4e848f05984669172e584e8d76b6b3141e1f730",
}
SPEECH_REVISIONS = {"small": "536b0662742c02347bc0e980a01041f333bce120"}  # other sizes use the latest


def _free_port(first: int) -> int:
    for port in range(first, first + 200):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise Problem("No free port found on 127.0.0.1.")


def compose(*args: str, **options) -> subprocess.CompletedProcess:
    """Docker Compose for this installation only. The password goes by environment, not by command line."""
    s = secrets()
    env = os.environ | {
        "COMPOSE_PROJECT_NAME": s["project"],
        "SB_DB_PASSWORD": s["db_password"],
        "SB_DB_PORT": str(s["db_port"]),
        "SB_OLLAMA_PORT": str(s.get("ollama_port", 11434)),
    }
    options = {"check": True, "capture_output": True} | options
    try:
        return subprocess.run(["docker", "compose", "-f", str(REPO / "compose.yaml"), *args], env=env, **options)
    except FileNotFoundError:
        raise Problem("Docker was not found. Install it from https://docs.docker.com/get-docker/") from None
    except subprocess.CalledProcessError as e:
        error = (e.stderr or b"").decode("utf-8", "replace") if isinstance(e.stderr, bytes) else e.stderr or ""
        raise Problem(f"Docker Compose failed: {error.strip()[-600:]}") from None


def init(say=print) -> None:
    """Safe to repeat: keeps what exists and completes what is missing."""
    if not shutil.which("docker"):
        raise Problem("Docker was not found. Install it from https://docs.docker.com/get-docker/")
    home().mkdir(parents=True, exist_ok=True, mode=0o700)
    home().chmod(0o700)
    s = secrets()
    if not s:
        s = {
            "project": os.environ.get("SB_PROJECT") or f"second-brain-{random.token_hex(3)}",
            "db_port": _free_port(55450),
            "db_password": random.token_urlsafe(24),
            "agent_password": random.token_urlsafe(24),
            "sources": {},
        }
        save_secrets(s)
    say(f"Database: starting PostgreSQL on 127.0.0.1:{s['db_port']}")
    compose("up", "-d", "db")

    url = OLLAMA
    bundled = os.environ.get("SB_OLLAMA") == "bundled" or "ollama_port" in s or ollama_models(OLLAMA) is None
    if bundled:
        if "ollama_port" not in s:
            s["ollama_port"] = _free_port(11434)
            save_secrets(s)
        url = f"http://127.0.0.1:{s['ollama_port']}"
        say(f"Ollama: starting it on {url}")
        compose("--profile", "ollama", "up", "-d", "ollama")
    if not (home() / "config.toml").exists():
        write_private(home() / "config.toml", TEMPLATE.format(timezone=machine_timezone(), ollama=url).encode())
    config = Config()
    _wait("the database", lambda: db.connect(config, database="postgres").close())
    db.migrate(config)

    piece = config.pieces["embeddings"]
    if piece.mode == "local":
        _wait("Ollama", lambda: _need(ollama_models(piece.url) is not None))
        if piece.model not in ollama_models(piece.url):
            say(f"Meaning: downloading {piece.model}")
            _local(piece.url, "/api/pull", {"model": piece.model, "stream": False}, timeout=3600)
    speech = config.path(MODELS, f"whisper-{local_speech_model(config)}")
    if not (speech / "model.bin").is_file():
        say(f"Speech: downloading Whisper {local_speech_model(config)}")
        _download_speech(local_speech_model(config), speech)
    for language in config.pieces["ocr"].options.get("languages", "eng").split("+"):
        file = config.path(MODELS, "tessdata", f"{language}.traineddata")
        if not file.is_file():
            if language not in TESSDATA_SHA256:
                raise Problem(
                    f"Put {language}.traineddata in {file.parent} yourself: I only know {', '.join(TESSDATA_SHA256)}."
                )
            say(f"Text in images: downloading {language}")
            save_download(TESSDATA.format(language), file, TESSDATA_SHA256[language])

    from .backup import ensure_key

    ensure_key(config)
    with db.connect(config) as con:
        if not con.execute("SELECT 1 FROM calibration WHERE model = %s", (piece.id,)).fetchone():
            from .quality import calibrate

            say("Meaning: measuring the cut-offs of this model")
            calibrate(con, config)
    say(f"Ready. Everything is in {home()}")


def _download_speech(model: str, folder: Path) -> None:
    from faster_whisper import download_model

    partial = folder.with_name(folder.name + ".partial")
    logging.getLogger("huggingface_hub").setLevel(logging.ERROR)  # it asks for an account that is not needed
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        download_model(model, output_dir=str(partial), revision=SPEECH_REVISIONS.get(model))
    partial.rename(folder)


def _need(ok: bool) -> None:
    if not ok:
        raise Problem("not yet")


def _wait(what: str, check, seconds: int = 120) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            return check()
        except Problem as e:
            if time.monotonic() > deadline:
                raise Problem(f"{what} did not start in {seconds} s. {e}") from None
            time.sleep(1)


def doctor() -> list[tuple[bool, str, str]]:
    """(ok, what, detail or how to fix)"""
    found: list[tuple[bool, str, str]] = []

    def check(what: str, test) -> bool:
        try:
            ok, detail = test()
        except Problem as e:
            ok, detail = False, str(e)
        found.append((ok, what, detail))
        return ok

    config = Config()

    def private():
        loose = [p.name for p in (home(), home() / "secrets.json", home() / "config.toml") if p.stat().st_mode & 0o077]
        return (
            not loose,
            f"readable by other users: {', '.join(loose)}. Run: chmod -R go-rwx {home()}" if loose else str(home()),
        )

    def ports():
        shown = [compose("port", "db", "5432", text=True).stdout.strip()]
        if "ollama_port" in secrets():
            shown.append(compose("--profile", "ollama", "port", "ollama", "11434", text=True).stdout.strip())
        return all(p.startswith("127.0.0.1:") for p in shown), ", ".join(shown)

    def database():
        with db.connect(config) as con:
            versions = {
                r["extname"]: r["extversion"] for r in con.execute("SELECT extname, extversion FROM pg_extension")
            }
        return {
            "pg_search",
            "vector",
        } <= versions.keys(), f"pg_search {versions.get('pg_search')}, pgvector {versions.get('vector')}"

    def reader():
        with db.connect(config, "agent") as con:
            row = con.execute(
                "SELECT count(*) AS n FROM information_schema.table_privileges WHERE grantee = 'sb_agent'"
                " AND privilege_type <> 'SELECT'"
            ).fetchone()
        return row["n"] == 0, "the agent role can only read"

    def meaning():
        piece = config.pieces["embeddings"]
        if piece.mode == "api":
            if piece.key_env:
                variable(piece.key_env)
            return True, f"API at {piece.base_url}, key in {piece.key_env or 'none'}"
        models = ollama_models(piece.url)
        if models is None:
            return False, f"no Ollama at {piece.url}"
        return (
            piece.model in models,
            f"{piece.model} in Ollama" if piece.model in models else f"run: ollama pull {piece.model}",
        )

    def calibrated():
        with db.connect(config) as con:
            row = con.execute(
                "SELECT * FROM calibration WHERE model = %s", (config.pieces["embeddings"].id,)
            ).fetchone()
        return bool(
            row
        ), f"found from {row['strong']:.2f}, maybe from {row['weak']:.2f}" if row else "run: sb calibrate"

    def speech():
        ok = config.path(MODELS, f"whisper-{local_speech_model(config)}", "model.bin").is_file()
        return ok, f"Whisper {local_speech_model(config)}" if ok else "run: sb init"

    def reading():
        languages = config.pieces["ocr"].options.get("languages", "eng").split("+")
        missing = [x for x in languages if not config.path(MODELS, "tessdata", f"{x}.traineddata").is_file()]
        return not missing, f"missing {', '.join(missing)}. Run: sb init" if missing else "Tesseract, " + ", ".join(
            languages
        )

    def capture():
        from .auto import installed

        with db.connect(config) as con:
            beat = con.execute("SELECT every, now() - beat_at AS ago FROM heartbeat").fetchone()
        if not beat:
            return not installed(), "installed, but it never ran" if installed() else "off. Turn it on with: sb auto on"
        ago = int(beat["ago"].total_seconds())
        if ago > max(3 * beat["every"], 900):
            return False, f"stopped {ago // 60} minutes ago. Start it again with: sb auto on"
        return True, f"running every {beat['every']} s, last round {ago} s ago"

    def one_source(row: dict, behind: dict[str, str]):
        read = f"last read {row['synced_at'].astimezone():%Y-%m-%d %H:%M}" if row["synced_at"] else "never read"
        if row["last_error"]:
            return False, f"{read}. Now failing: {row['last_error']}"
        if row["name"] in behind:
            return False, f"LATE, {read}"
        return True, read + ("" if row["automatic"] else ", by hand")

    check("private folder", private)
    check("ports only on this machine", ports)
    if check("database", database):
        check("agent access", reader)
        check("calibration", calibrated)
        check("automatic capture", capture)
        with db.connect(config) as con:
            rows = con.execute(f"{SOURCES} ORDER BY id").fetchall()
            behind = late(con, rows)
        for row in rows:
            check(f"source {row['name']}", lambda row=row: one_source(row, behind))
    check("search by meaning", meaning)
    check("speech", speech)
    check("text in images", reading)
    check(
        "backup key",
        lambda: (config.path("backup-key.txt").is_file(), "keep a copy of backup-key.txt outside this machine"),
    )
    return found
