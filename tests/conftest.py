"""A real PostgreSQL in a container of its own, a new database per test, and fakes for everything that is remote."""

from __future__ import annotations

import json
import os
import secrets as random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fakes import Fake  # noqa: E402

from sb import backup, db, process, registry, search  # noqa: E402
from sb.config import REPO, Config, save_secrets, secrets  # noqa: E402
from sb.install import _free_port, _wait, compose  # noqa: E402

MODELS = Path(os.environ.get("SB_TEST_MODELS") or REPO / "data" / "models")
connections: list[tuple] = []  # every address any test process tried to reach


def _watch(event: str, args: tuple) -> None:
    if event == "socket.connect" and isinstance(args[1], tuple):
        connections.append(args[1][:2])


sys.addaudithook(_watch)


@pytest.fixture(scope="session")
def stack(tmp_path_factory):
    home = tmp_path_factory.mktemp("stack")
    os.environ["SB_HOME"] = str(home)
    save_secrets(
        {
            "project": f"sbaberto-test-{random.token_hex(3)}",
            "db_port": _free_port(55650),
            "db_password": random.token_urlsafe(16),
            "agent_password": random.token_urlsafe(16),
            "sources": {},
        }
    )
    os.environ.setdefault("SB_SHARED_BUFFERS", "128MB")
    values = secrets()
    compose("up", "-d", "db")
    (home / "config.toml").write_text('timezone = "UTC"\n')
    _wait("the database", lambda: db.connect(Config(), database="postgres").close())
    yield values
    os.environ["SB_HOME"] = str(home)
    compose("down", "-v")


@pytest.fixture
def fake():
    f = Fake()
    yield f
    f.server.shutdown()


class Box:
    """One installation, with its own folder and database."""

    def __init__(self, folder: Path, stack: dict, fake: Fake) -> None:
        self.home, self.fake, self.stack = folder, fake, stack
        self.database = f"t_{random.token_hex(5)}"
        os.environ["SB_HOME"] = str(folder)
        save_secrets(stack)
        self.settings()
        db.migrate(self.config)
        backup.ensure_key(self.config)
        self.con = db.connect(self.config)
        self.calibrate(0.6, 0.3)

    def settings(self, text: str = "") -> None:
        local = (
            ""
            if "[embeddings]" in text
            else f'[embeddings]\nmode = "local"\nmodel = "embeddinggemma"\nurl = "{self.fake.url}"\n'
        )
        (self.home / "config.toml").write_text(f'timezone = "UTC"\ndatabase = "{self.database}"\n{local}{text}')
        self.config = Config()

    def calibrate(self, strong: float, weak: float) -> None:
        self.con.execute(
            "INSERT INTO calibration (model, strong, weak, detail) VALUES (%s, %s, %s, '{}') ON CONFLICT (model)"
            " DO UPDATE SET strong = excluded.strong, weak = excluded.weak",
            (self.config.pieces["embeddings"].id, strong, weak),
        )
        self.con.commit()

    def source(self, name: str = "whatsapp", kind: str = "whatsapp", **settings) -> dict:
        return registry.add_source(self.con, name, kind, settings)

    def chat(
        self, text: str, name: str = "Trip", source: str = "whatsapp", order: str | None = "dmy", process: bool = True
    ):
        from sb.sources import whatsapp_export

        path = self.home / f"WhatsApp Chat with {name}.txt"
        path.write_text(text, encoding="utf-8")
        counts, about = whatsapp_export.add(self.con, self.config, self.source(source), path, order=order)
        self.con.commit()
        if process:
            self.process()
        return counts, about

    def process(self) -> dict:
        return process.process(self.con, self.config)

    def ask(self, question: str, **options) -> dict:
        r = search.search(self.con, self.config, search.owner(self.con), question, **options)
        self.con.rollback()
        return r

    def one(self, sql: str, *values):
        row = self.con.execute(sql, values or None).fetchone()
        return next(iter(row.values())) if row else None

    def sb(self, *args, fails: bool = False, env: dict | None = None) -> str:
        r = subprocess.run(
            [sys.executable, "-m", "sb.cli", *map(str, args)],
            env=os.environ | {"SB_HOME": str(self.home)} | (env or {}),
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )
        assert (r.returncode != 0) == fails, r.stdout + r.stderr
        assert "Traceback" not in r.stderr, r.stderr
        return r.stderr if fails else r.stdout


@pytest.fixture
def box(tmp_path, stack, fake):
    b = Box(tmp_path, stack, fake)
    yield b
    b.con.close()


@pytest.fixture
def models(box):
    """The real speech and reading models, if `sb init` already downloaded them on this machine."""
    if not (MODELS / "tessdata").is_dir():
        pytest.skip(f"no models in {MODELS}: run sb init, or set SB_TEST_MODELS")
    shutil.rmtree(box.home / "models", ignore_errors=True)
    (box.home / "models").symlink_to(MODELS)
    return box


def texts(result: dict) -> list[str]:
    return [h["excerpt"] for h in result.get("hits", result.get("evidence", []))]


def as_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
