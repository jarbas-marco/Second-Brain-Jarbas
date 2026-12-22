"""Settings, secrets and the data folder. Everything private lives in one folder, outside git."""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

REPO = Path(__file__).resolve().parents[2]
PIECES = ("embeddings", "transcription", "ocr", "summary")


class Problem(Exception):
    """Something the person can fix. Printed as one sentence, without a traceback."""


@dataclass
class Piece:
    """One piece of work that runs here or, if the owner says so, in an OpenAI-compatible API."""

    mode: str = "local"  # local, api, off
    model: str = ""
    url: str = "http://127.0.0.1:11434"  # local: Ollama
    base_url: str = ""  # api
    key_env: str = ""  # api: name of the variable that holds the key
    options: dict = field(default_factory=dict)

    @property
    def id(self) -> str:
        return f"{self.mode}:{self.model}"


def home() -> Path:
    return Path(os.environ.get("SB_HOME") or REPO / "data").expanduser().resolve()


TEMPLATE = """\
# Second brain settings. Passwords are not here: they live in secrets.json.
# Everything runs on this machine until you change a mode below AND release a source
# with `sb privacy --allow SOURCE --piece PIECE`. Check with `sb privacy`.
# An API key is read from the variable in key_env, or from a line NAME=value in the file `env` next to this one.

timezone = "{timezone}"      # used when a source does not say which one it means
database = "sb"

[embeddings]                 # search by meaning
mode = "local"               # local = Ollama
model = "embeddinggemma"
url = "{ollama}"
dimensions = 768
# mode = "api"
# base_url = "https://api.openai.com/v1"
# model = "text-embedding-3-small"
# dimensions = 1536
# key_env = "OPENAI_API_KEY"
# After changing the model run: sb calibrate && sb process

[transcription]              # speech to text
mode = "local"               # local = faster-whisper
model = "small"              # tiny, base, small, medium, large-v3-turbo
device = "cpu"               # cuda with an NVIDIA card
# mode = "api"
# base_url = "https://api.openai.com/v1"
# model = "whisper-1"
# key_env = "OPENAI_API_KEY"

[ocr]                        # text in photos and scanned PDFs
mode = "local"               # local = Tesseract
languages = "eng+por+spa+chi_sim"
# mode = "api"               # any vision model that speaks chat/completions
# base_url = "https://api.openai.com/v1"
# model = "a-vision-model"
# key_env = "OPENAI_API_KEY"

[summary]                    # only used by `sb ask --summary`
mode = "off"                 # local = a chat model in Ollama
# mode = "local"
# model = "qwen3:8b"
# url = "{ollama}"
"""


class Config:
    def __init__(self) -> None:
        self.home = home()
        try:
            raw = tomllib.loads((self.home / "config.toml").read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise Problem(f"Nothing is installed in {self.home} yet. Run: sb init") from None
        except tomllib.TOMLDecodeError as e:
            raise Problem(f"config.toml has a mistake: {e}") from None
        self.timezone: str = raw.get("timezone", "UTC")
        check_timezone(self.timezone)
        self.database: str = raw.get("database", "sb")
        self.pieces: dict[str, Piece] = {}
        for name in PIECES:
            values = dict(raw.get(name, {}))
            known = {k: values.pop(k) for k in ("mode", "model", "url", "base_url", "key_env") if k in values}
            piece = Piece(**({"mode": "off"} if name == "summary" else {}) | known, options=values)
            if piece.mode not in ("local", "api", "off") or (piece.mode == "off" and name != "summary"):
                raise Problem(f'[{name}] mode must be "local" or "api".')
            if piece.mode == "api" and not (piece.base_url and piece.model):
                raise Problem(f'[{name}] mode = "api" also needs base_url and model.')
            self.pieces[name] = piece

    def path(self, *parts: str) -> Path:
        return self.home.joinpath(*parts)


def check_timezone(name: str) -> None:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise Problem(f'Unknown time zone "{name}". Use a name like Europe/London.') from None


def machine_timezone() -> str:
    """The machine's zone by name. An offset is not enough: it loses daylight saving."""
    link = os.path.realpath("/etc/localtime")
    for guess in (os.environ.get("TZ", ""), link.partition("zoneinfo/")[2]):
        try:
            if guess and ZoneInfo(guess):
                return guess
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return "UTC"


def write_private(path: Path, data: bytes) -> None:
    """Atomic write, readable only by the owner from the first byte."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    partial = path.with_name(f".{path.name}.{os.getpid()}.partial")
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    partial.replace(path)


def secrets() -> dict:
    try:
        return json.loads((home() / "secrets.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def save_secrets(values: dict) -> None:
    write_private(home() / "secrets.json", json.dumps(values, indent=1).encode())


def variable(name: str) -> str:
    """A key from the environment or from data/env, which is how a service that starts with the machine finds it."""
    if value := os.environ.get(name):
        return value
    try:
        lines = (home() / "env").read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []
    for line in lines:
        key, found, value = line.partition("=")
        if found and key.strip() == name and value.strip():
            return value.strip().strip("\"'")
    raise Problem(f"The variable {name} is empty. Set it, or write {name}=... in {home() / 'env'}")


def source_secret(source: str, config: dict) -> str:
    """The password, key or private address of a source: from the environment or from secrets.json."""
    if name := config.get("secret_env"):
        return variable(name)
    if value := secrets().get("sources", {}).get(source):
        return value
    raise Problem(f"{source}: no stored secret. Add the source again.")


def local_now() -> datetime:
    return datetime.now().astimezone()
