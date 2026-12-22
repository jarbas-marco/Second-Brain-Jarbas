"""The archive feeds itself: what arrives is captured, read and indexed with no command in between."""

import imaplib
import os
import plistlib
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager

from conftest import texts
from test_sources import dovecot, message, segment  # noqa: F401  dovecot is a fixture

from sb import auto, db, search
from sb.config import REPO, source_secret, variable
from sb.sync import remember_secret, sync, watch


@contextmanager
def watching(box, every: int = 5):
    command = [sys.executable, "-m", "sb.cli", "sync", "--watch", "--every", str(every)]
    process = subprocess.Popen(command, env=os.environ | {"SB_HOME": str(box.home)}, stdout=subprocess.PIPE, text=True)
    try:
        yield process
    finally:
        process.terminate()
        process.wait(20)


def until(box, question: str, answer: str, seconds: float = 60) -> float:
    start = time.monotonic()
    while time.monotonic() - start < seconds:
        if answer in "\n".join(texts(box.ask(question))):
            return time.monotonic() - start
        time.sleep(0.3)
    raise AssertionError(f"{question!r} did not bring {answer!r} in {seconds} s")


def test_five_kinds_arrive_and_can_be_asked(models, dovecot, tmp_path):  # noqa: F811
    box = models
    server = imaplib.IMAP4("127.0.0.1", dovecot)
    server.login("feeds", "secret")
    empty = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nEND:VCALENDAR\r\n"
    box.fake.calendar = empty
    for name, value in (("mail", "secret"), ("cal", f"{box.fake.url}/calendar.ics"), ("vexa", "vexa-key")):
        remember_secret(name, value)
    for name in ("sound", "papers"):
        (tmp_path / name).mkdir()
    login = {"host": "127.0.0.1", "port": dovecot, "user": "feeds", "tls": False, "mailboxes": ["INBOX"]}
    for name, kind, settings in (
        ("mail", "imap", login),
        ("cal", "calendar", {}),
        ("vexa", "vexa", {"url": box.fake.url}),
        ("audio", "audio", {"path": str(tmp_path / "sound")}),
        ("files", "files", {"path": str(tmp_path / "papers")}),
    ):
        box.source(name, kind, **settings)
    box.con.execute("UPDATE source SET automatic = true")
    box.con.commit()

    with watching(box):
        time.sleep(3)  # the first round finds nothing
        assert box.ask("sign painter")["state"] == "not_found"
        server.append("INBOX", None, None, message("Keys", "The spare keys are with the florist"))
        box.fake.calendar = (
            b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nBEGIN:VEVENT\r\nUID:9\r\nDTSTART:20260601T090000Z\r\n"
            b"SUMMARY:Chimney inspection\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        meeting = {"id": 3, "title": "Suppliers", "status": "completed", "start_time": "2026-05-01T10:00:00Z"}
        box.fake.transcripts["3"] = meeting | {"segments": [segment(0, "We switch to the cardamom supplier in Leith")]}
        box.fake.meetings = [meeting]
        shutil.copy(next((REPO / "demo" / "recordings").iterdir()), tmp_path / "sound")
        shutil.copy(next((REPO / "demo" / "files").iterdir()), tmp_path / "papers")
        for question, answer in (
            ("who has the spare keys florist", "florist"),
            ("when is the chimney inspection", "Monday, 01 June 2026 09:00"),
            ("cardamom supplier", "Leith"),
            ("sign painter charged", "240"),
            ("deliveries are not allowed before", "06:30"),
        ):
            until(box, question, answer)
    assert box.one("SELECT count(*) FROM source WHERE synced_at IS NULL OR last_error IS NOT NULL") == 0
    server.logout()


def test_one_broken_source_does_not_stop_the_others(box, tmp_path):
    box.source("gone", "files", path=str(tmp_path / "nowhere"))
    (tmp_path / "ok").mkdir()
    (tmp_path / "ok" / "a.txt").write_text("the piano was tuned")
    box.source("fine", "files", path=str(tmp_path / "ok"))
    box.con.execute("UPDATE source SET automatic = true")
    box.con.commit()
    assert sync(box.con, box.config, say=lambda _: None) is False
    box.process()
    assert texts(box.ask("piano tuned")) == ["the piano was tuned"]
    out = subprocess.run(
        [sys.executable, "-m", "sb.cli", "doctor"],
        env=os.environ | {"SB_HOME": str(box.home)},
        capture_output=True,
        text=True,
    ).stdout
    assert "FAIL source gone: never read. Now failing" in out and "ok   source fine: last read" in out


def test_a_late_source_shows_up_everywhere(box):
    box.chat("01/03/2026 10:00 - Ana: the walnut cake recipe\n")
    box.source("mail", "imap")
    box.con.execute("UPDATE source SET automatic = true, synced_at = now() - interval '2 hours' WHERE name = 'mail'")
    box.con.commit()
    assert not search.late(box.con, search.owner(box.con).sources)  # by hand, two hours are nothing
    box.con.execute("INSERT INTO heartbeat (every) VALUES (300)")
    box.con.commit()
    assert "mail is late" in box.ask("walnut cake")["notes"][0]
    assert box.ask("walnut cake", source="whatsapp")["notes"] == []
    rows = {s["source"]: s for s in search.coverage(box.con, box.config, search.owner(box.con))["sources"]}
    assert rows["mail"]["late"] and not rows["whatsapp"]["late"]
    box.con.rollback()
    assert "LATE" in box.sb("coverage")


def test_watch_survives_the_database_going_away(box, monkeypatch):
    real, calls, said = db.connect, [], []

    def flaky(*args, **options):
        calls.append(1)
        if len(calls) == 1:
            from sb.config import Problem

            raise Problem("The database did not answer.")
        return real(*args, **options)

    def rest(_seconds):
        if len(calls) >= 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(db, "connect", flaky)
    monkeypatch.setattr(time, "sleep", rest)
    try:
        watch(box.config, 5, say=lambda text, **_: said.append(text))
    except KeyboardInterrupt:
        pass
    assert "did not answer" in said[0] and box.one("SELECT count(*) FROM heartbeat") == 1


def test_a_failed_file_is_tried_again_by_itself(box, tmp_path):
    (tmp_path / "f").mkdir()
    (tmp_path / "f" / "a.pdf").write_bytes(b"not a pdf")
    from sb.sources import folder

    folder.sync(box.con, box.config, box.source("files", "files", path=str(tmp_path / "f")))
    assert box.process()["files"]["failed"] == 1
    assert box.process()["files"]["failed"] == 0  # not at once
    for tries in (2, 3, 4):
        box.con.execute("UPDATE asset SET tried_at = now() - interval '1 day'")
        assert box.process()["files"]["failed"] == 1 and box.one("SELECT tries FROM asset") == tries
    box.con.execute("UPDATE asset SET tried_at = now() - interval '9 days'")
    assert box.process()["files"]["failed"] == 0


def test_a_command_waits_for_the_round_to_finish(box):
    with db.connect(box.config) as busy:
        busy.execute("SELECT pg_advisory_lock(7331)")
        busy.commit()
        command = [sys.executable, "-m", "sb.cli", "process"]
        waiting = subprocess.Popen(
            command, env=os.environ | {"SB_HOME": str(box.home)}, stderr=subprocess.PIPE, text=True
        )
        assert "Waiting" in waiting.stderr.readline() and waiting.poll() is None
        busy.execute("SELECT pg_advisory_unlock(7331)")
        busy.commit()
        assert waiting.wait(20) == 0


def test_keys_of_the_service_come_from_a_file(box, monkeypatch):
    monkeypatch.delenv("MAIL_PW", raising=False)
    (box.home / "env").write_text("# keys\nMAIL_PW = 'pass word'\n")
    assert variable("MAIL_PW") == "pass word" and source_secret("mail", {"secret_env": "MAIL_PW"}) == "pass word"
    monkeypatch.setenv("MAIL_PW", "other")
    assert variable("MAIL_PW") == "other"


def test_service_files(box):
    text = auto.unit(300)
    assert "Restart=always" in text and "StartLimitIntervalSec=0" in text and f"SB_HOME={box.home}" in text
    plist = plistlib.loads(auto.agent_plist(300))
    assert (
        plist["KeepAlive"]
        and plist["RunAtLoad"]
        and plist["ProgramArguments"][-4:] == ["sync", "--watch", "--every", "300"]
    )
    if shutil.which("systemd-analyze"):
        file = box.home / "check.service"
        file.write_text(text)
        checked = subprocess.run(["systemd-analyze", "--user", "verify", str(file)], capture_output=True, text=True)
        assert "check.service" not in checked.stderr, checked.stderr


def test_new_whatsapp_exports_left_in_a_folder(box, tmp_path):
    root = tmp_path / "exports"
    root.mkdir()
    (root / "WhatsApp Chat with Ana.txt").write_text("13/03/2026 10:00 - Ana: the tulips arrived\n")
    box.sb("add", "whatsapp", root)
    (root / "WhatsApp Chat with Aaron.zip").write_bytes(b"PK half a copy \xff\xfe")
    (root / "WhatsApp Chat with Bia.txt").write_text("14/03/2026 10:00 - Bia: the violin is ready\n")
    out = box.sb("sync", fails=True) or box.one("SELECT last_error FROM source")
    assert "Aaron" in out + box.one("SELECT last_error FROM source")
    assert texts(box.ask("violin ready")) == ["the violin is ready"]
    (root / "WhatsApp Chat with Aaron.zip").unlink()
    assert "0 read" in box.sb("sync")
    box.con.rollback()
    box.sb("forget", "whatsapp", "--chat", "Bia", "--yes")
    assert "0 read" in box.sb("sync")  # the file is still in the folder, and stays forgotten
    assert box.ask("violin ready")["state"] == "not_found"
