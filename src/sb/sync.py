"""Adding sources and keeping them up to date."""

from __future__ import annotations

import hashlib
import json
import time
import zipfile
from datetime import datetime
from pathlib import Path

import psycopg

from . import db, registry
from .config import REPO, Config, Problem, save_secrets, secrets
from .process import process
from .providers import rest
from .registry import Counts
from .sources import calendar, folder, mail, vexa, wacli, whatsapp_export

CONNECTORS = {
    "wacli": wacli.sync,
    "imap": mail.sync,
    "calendar": calendar.sync,
    "vexa": vexa.sync,
    "audio": folder.sync,
    "files": folder.sync,
}
DEMO = REPO / "demo"
DEMO_SOURCES = ("demo-whatsapp", "demo-mail", "demo-calendar", "demo-meetings", "demo-recordings", "demo-files")


def remember_secret(source: str, value: str) -> None:
    s = secrets()
    s.setdefault("sources", {})[source] = value
    save_secrets(s)


def forget_secret(source: str) -> None:
    s = secrets()
    if s.get("sources", {}).pop(source, None):
        save_secrets(s)


def exports_in(path: Path) -> list[Path]:
    if path.is_dir():
        return sorted(p for p in path.iterdir() if p.suffix.lower() in (".txt", ".zip"))
    if not path.is_file():
        raise Problem(f"There is no file {path}.")
    return [path]


def sync(con, config: Config, only: str | None = None, say=print) -> bool:
    """One pass over every source that can be read again. One broken source does not stop the others."""
    sources = con.execute("SELECT * FROM source ORDER BY id").fetchall()
    if only and only not in [s["name"] for s in sources]:
        raise Problem(f'There is no source called "{only}".')
    ok = True
    for s in sources:
        if only and s["name"] != only:
            continue
        read = CONNECTORS.get(s["kind"])
        if s["kind"] == "whatsapp" and s["config"].get("folder"):
            read = _whatsapp_folder
        if not read or s["name"] in DEMO_SOURCES:
            if only:
                say(f"{s['name']}: nothing to read again. Import a new export with: sb add whatsapp FILE")
            continue
        try:
            counts = read(con, config, s)
            con.execute("UPDATE source SET synced_at = now(), last_error = NULL WHERE id = %s", (s["id"],))
            con.commit()
            say(f"{s['name']}: {counts}")
        except Exception as e:  # noted in the source, shown by doctor and coverage
            con.rollback()
            reason = str(e) if isinstance(e, Problem) else f"{type(e).__name__}: {e}"
            con.execute("UPDATE source SET last_error = %s WHERE id = %s", (reason[:500], s["id"]))
            con.commit()
            say(f"{s['name']}: failed. {reason}")
            ok = False
    return ok


def _whatsapp_folder(con, config: Config, source: dict) -> Counts:
    """Each new export left in the folder. One that cannot be read, or is still being copied, does not hold the others."""
    total, broken = Counts(), []
    boxes = con.execute("SELECT cursor FROM container WHERE source_id = %s", (source["id"],))
    done = {sha256 for box in boxes for sha256 in box["cursor"].get("exports", [])}
    for path in exports_in(Path(source["config"]["folder"])):
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() in done:
                continue
        order, timezone = source["config"].get("date_order"), source["config"].get("timezone")
        try:
            total += whatsapp_export.add(con, config, source, path, order=order, timezone=timezone)[0]
            con.commit()
        except registry.Forgotten:
            con.rollback()
        except (Problem, zipfile.BadZipFile) as e:
            con.rollback()
            broken.append(f"{path.name}: {e}")
    if broken:
        raise Problem("; ".join(broken))
    return total


def watch(config: Config, every: int, say=print) -> None:
    """Reads, transcribes, splits and indexes in the same round, and rests until the next one. Never gives up:
    a failure is reported and tried again. A long queue of recordings is worked in slices, so that a new e-mail
    does not wait for hours of audio."""
    while True:
        started = time.monotonic()
        try:
            with db.connect(config) as con, db.single_writer(con):
                _beat(con, every)
                sync(con, config, say=lambda text: say(f"{datetime.now():%H:%M:%S} {text}", flush=True))
                process(con, config, seconds=max(every, 60))
                _beat(con, every)
        except (Problem, psycopg.Error) as e:  # the database may be restarting
            say(f"{datetime.now():%H:%M:%S} {e}", flush=True)
        rest()
        time.sleep(max(5, every - (time.monotonic() - started)))


def _beat(con, every: int) -> None:
    con.execute(
        "INSERT INTO heartbeat (every) VALUES (%s) ON CONFLICT (one) DO UPDATE SET beat_at = now(), every = excluded.every",
        (every,),
    )
    con.commit()


def load_demo(con, config: Config, say=print) -> None:
    """An invented story told across every kind of source. Kept in sources of its own, so it can leave as it came."""

    def add(name: str, kind: str, settings: dict) -> dict:
        return registry.add_source(con, name, kind, settings | {"timezone": "Europe/London"})

    chat = DEMO / "WhatsApp Chat - Marlow Street Bakery.zip"
    counts, _ = whatsapp_export.add(con, config, add("demo-whatsapp", "whatsapp", {}), chat, timezone="Europe/London")
    say(f"WhatsApp: {counts}")
    say(f"E-mail: {mail.add_folder(con, config, add('demo-mail', 'mail-folder', {}), DEMO / 'mail')}")
    say(
        f"Calendar: {calendar.sync(con, config, add('demo-calendar', 'calendar', {'path': str(DEMO / 'calendar.ics')}))}"
    )
    meeting = json.loads((DEMO / "meeting" / "planning-call.json").read_text(encoding="utf-8"))
    say(f"Meeting: {vexa.add_transcript(con, config, add('demo-meetings', 'vexa', {}), meeting)}")
    say(f"Recording: {folder.sync(con, config, add('demo-recordings', 'audio', {'path': str(DEMO / 'recordings')}))}")
    say(f"PDF: {folder.sync(con, config, add('demo-files', 'files', {'path': str(DEMO / 'files')}))}")
    con.execute("UPDATE source SET synced_at = now() WHERE name = ANY(%s)", (list(DEMO_SOURCES),))
    con.commit()
