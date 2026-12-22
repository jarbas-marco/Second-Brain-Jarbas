import hashlib
import imaplib
import shutil
import socket
import subprocess
import time
import uuid

import pytest
import wacli_schema as wa
from conftest import texts

from sb import search as s
from sb.config import Problem
from sb.sources import calendar, folder, mail, vexa, wacli
from sb.sync import remember_secret, sync

# ---------------------------------------------------------------- the registry itself


def test_registry_refuses_changes(box):
    box.chat("01/03/2026 10:00 - Ana: hello there\n")
    for statement in (
        "UPDATE event SET body = 'x'",
        "DELETE FROM event",
        "DELETE FROM original",
        "UPDATE original SET name = 'x'",
    ):
        with pytest.raises(Exception, match="append-only"):
            box.con.execute(statement)
        box.con.rollback()


def test_original_is_stored_whole_and_private(box):
    box.chat("01/03/2026 10:00 - Ana: hello there\n")
    sha256 = box.one("SELECT sha256 FROM original")
    path = box.home / "originals" / sha256[:2] / sha256
    assert hashlib.sha256(path.read_bytes()).hexdigest() == sha256
    assert path.stat().st_mode & 0o077 == 0 and path.parent.stat().st_mode & 0o077 == 0
    assert not list((box.home / "originals").glob(".partial-*"))
    path.write_bytes(b"tampered")
    event = box.one("SELECT id FROM event")
    assert s.open_event(box.con, box.config, s.owner(box.con), event)["original_intact"] is False


# ---------------------------------------------------------------- mail, against a real Dovecot


def message(subject: str, body: str, sender: str = "Mei Tan <mei@mill.example>", extra: str = "") -> bytes:
    return (
        f"From: {sender}\r\nTo: Nora <nora@shop.example>\r\nSubject: {subject}\r\nDate: Mon, 09 Mar 2026 11:24:00 +0000\r\n"
        f"Message-ID: <{uuid.uuid4()}@mill.example>\r\n{extra}\r\n{body}\r\n"
    ).encode()


@pytest.fixture(scope="session")
def dovecot(tmp_path_factory):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    settings = tmp_path_factory.mktemp("dovecot") / "test.conf"
    settings.write_text("auth_allow_cleartext = yes\nssl = no\n")
    settings.chmod(0o644)
    settings.parent.chmod(0o755)
    name = f"sbaberto-test-imap-{uuid.uuid4().hex[:6]}"
    subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--rm",
            "--name",
            name,
            "-e",
            "USER_PASSWORD={PLAIN}secret",
            "-p",
            f"127.0.0.1:{port}:31143",
            "-v",
            f"{settings}:/etc/dovecot/conf.d/99-test.conf:ro",
            "dovecot/dovecot:2.4.2",
        ],
        check=True,
        capture_output=True,
    )
    for _ in range(60):
        try:
            imaplib.IMAP4("127.0.0.1", port, timeout=2).logout()
            break
        except (OSError, imaplib.IMAP4.error):
            time.sleep(0.5)
    yield port
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)


@pytest.fixture
def mailbox(dovecot, box):
    user = f"u{uuid.uuid4().hex[:8]}"
    server = imaplib.IMAP4("127.0.0.1", dovecot)
    server.login(user, "secret")
    source = box.source("mail", "imap", host="127.0.0.1", port=dovecot, user=user, tls=False, mailboxes=["INBOX"])
    remember_secret("mail", "secret")
    yield server, source
    server.logout()


def flags(server) -> list[bytes]:
    server.select("INBOX", readonly=True)
    return server.fetch("1:*", "(FLAGS)")[1]


def test_imap_reads_without_marking_anything(box, mailbox):
    server, source = mailbox
    server.append("INBOX", None, None, message("Flour", "The flour is £18 per sack"))
    server.append("INBOX", "(\\Seen \\Flagged)", None, message("Rye", "Rye is £23"))
    before = flags(server)
    assert server.status("INBOX", "(UNSEEN)")[1] == [b"INBOX (UNSEEN 1)"]
    counts = mail.sync(box.con, box.config, source)
    assert counts.new == 2
    assert [f.replace(b" \\Recent", b"").replace(b"\\Recent", b"") for f in flags(server)] == [
        f.replace(b" \\Recent", b"").replace(b"\\Recent", b"") for f in before
    ]
    assert server.status("INBOX", "(UNSEEN)")[1] == [b"INBOX (UNSEEN 1)"]
    box.process()
    hit = box.ask("price of the flour per sack")["hits"][0]
    assert hit["proof"]["author"] == "Mei Tan" and hit["proof"]["position"]["uid"] == 1


def test_imap_is_incremental_and_survives_new_uidvalidity(box, mailbox):
    server, source = mailbox
    kept = message("One", "first message")
    server.append("INBOX", None, None, kept)
    assert mail.sync(box.con, box.config, source).new == 1
    server.append("INBOX", None, None, message("Two", "second message"))
    counts = mail.sync(box.con, box.config, source)
    assert (counts.read, counts.new) == (1, 1)
    assert mail.sync(box.con, box.config, source).read == 0
    # The server forgets its numbering: everything is read again, nothing is duplicated, nothing is deleted.
    box.con.execute("""UPDATE container SET cursor = '{"uidvalidity": 1, "uid": 999}'""")
    counts = mail.sync(box.con, box.config, source)
    assert (counts.read, counts.new, counts.deleted) == (2, 0, 0)
    server.select("INBOX")
    server.store("1:*", "+FLAGS", "\\Deleted")
    server.expunge()
    mail.sync(box.con, box.config, source)
    assert box.one("SELECT count(*) FROM current_event WHERE NOT deleted") == 2


def test_a_wrong_mailbox_name_shows_the_right_ones(box, mailbox):
    server, source = mailbox
    server.create('"Sent Mail"')
    source["config"]["mailboxes"] = ["INBOX", "Sent"]
    with pytest.raises(Problem, match="no mailbox called Sent. There are: .*Sent Mail"):
        mail.sync(box.con, box.config, source)


def test_imap_without_tls_is_refused_outside_this_machine(box):
    source = box.source("far", "imap", host="mail.example", port=143, user="u", tls=False, mailboxes=["INBOX"])
    with pytest.raises(Problem, match="without TLS"):
        mail.connect(box.config, source)


def test_the_line_in_the_proof_is_the_line_in_the_original(box):
    body = "\n\nHello\n> old text\n> more old text\n\nThe violin is ready\nand tuned\n\n\nand so is the cello"
    note = "\n\nfirst\nsecond\n\n\nthe tuba is sold\n"
    (box.home / "m").mkdir()
    (box.home / "m" / "a.eml").write_bytes(message("Strings", body.replace("\n", "\r\n")))
    (box.home / "m" / "b.txt").write_text(note)
    mail.add_folder(box.con, box.config, box.source("mail", "mail-folder"), box.home / "m")
    folder.sync(box.con, box.config, box.source("files", "files", path=str(box.home / "m")))
    box.process()
    for original, first_line in (
        (body, "Hello"),
        (body, "The violin"),
        (body, "and so is"),
        (note, "first"),
        (note, "the tuba"),
    ):
        rows = box.con.execute("SELECT position FROM unit WHERE text LIKE %s", (first_line + "%",)).fetchall()
        assert rows, first_line
        assert all(original.split("\n")[r["position"]["line"] - 1].startswith(first_line) for r in rows)
    assert box.one("SELECT count(*) FROM passage WHERE body LIKE '%old text%'") == 0


def test_mail_with_broken_headers_and_attachment(box):
    raw = (
        b"From: =?utf-8?B?broken\r\nSubject: =?unknown-9?Q?caf=E9?= offer\r\nDate: not a date\r\nMIME-Version: 1.0\r\n"
        b"Message-ID: <<<>>\r\nContent-Type: multipart/mixed; boundary=X\r\n\r\n--X\r\nContent-Type: text/html\r\n\r\n"
        b"<style>p{}</style><p>Total: <b>90</b></p>\r\n--X\r\nContent-Type: text/plain; name=note.txt\r\n"
        b"Content-Disposition: attachment; filename=note.txt\r\n\r\nthe gate is green\r\n--X--\r\n"
    )
    (box.home / "m").mkdir()
    (box.home / "m" / "a.eml").write_bytes(raw)
    assert mail.add_folder(box.con, box.config, box.source("mail", "mail-folder"), box.home / "m").new == 1
    box.process()
    assert box.one("SELECT body FROM event") == "Total: 90"
    assert "the gate is green" in texts(box.ask("gate green"))[0]


# ---------------------------------------------------------------- calendar, meetings, folders

EVENT = """BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nBEGIN:VEVENT\r\nUID:1\r\nDTSTAMP:20260301T000000Z
DTSTART;TZID=Europe/London:20260422T{hour}3000\r\nSUMMARY:Fire inspection\r\nSTATUS:{status}
ATTENDEE;CN=Mei Tan:mailto:MEI@mill.example\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"""


def test_calendar_moves_and_cancels(box):
    remember_secret("cal", f"{box.fake.url}/calendar.ics")
    source = box.source("cal", "calendar")
    for hour, status, new, revised in (
        ("11", "CONFIRMED", 1, 0),
        ("11", "CONFIRMED", 0, 0),
        ("15", "CONFIRMED", 0, 1),
        ("15", "CANCELLED", 0, 1),
    ):
        box.fake.calendar = EVENT.format(hour=hour, status=status).encode()
        counts = calendar.sync(box.con, box.config, source)
        assert (counts.new, counts.revised) == (new, revised)
    kept = box.one("SELECT count(*) FROM original")
    for n in range(5):  # calendar services stamp the file on every read
        box.fake.calendar = box.fake.calendar.replace(b"DTSTAMP:2026030", b"DTSTAMP:2026040", 1) + b"\r\n" * n
        assert calendar.sync(box.con, box.config, source).revised == 0
    assert box.one("SELECT count(*) FROM original") == kept == 3
    assert len([p for p in (box.home / "originals").rglob("*") if p.is_file()]) == 3
    box.process()
    assert "Cancelled: Wednesday, 22 April 2026 15:30" in texts(box.ask("fire inspection"))[0]
    box.fake.calendar = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nEND:VCALENDAR\r\n"
    assert calendar.sync(box.con, box.config, source).deleted == 0  # gone from the feed is not proof of deletion
    assert box.one("SELECT occurred_tz FROM event LIMIT 1") == "Europe/London"


def test_a_secret_does_not_go_through_the_agent_that_installs(box):
    """Nobody is at a terminal, so the person writes the secret in data/env and the agent only says its name."""
    mail = ("add", "imap", "--host", "127.0.0.1", "--user", "ana@example.com")
    assert "--secret-env NAME" in box.sb(*mail, fails=True)
    assert "MAIL_PW is empty" in box.sb(*mail, "--secret-env", "MAIL_PW", fails=True)
    assert box.one("SELECT count(*) FROM source") == 0
    box.fake.calendar = EVENT.format(hour="10", status="CONFIRMED").encode()
    (box.home / "env").write_text(f"CALENDAR={box.fake.url}/calendar.ics\n")
    assert "1 new" in box.sb("add", "calendar", "--secret-env", "CALENDAR")
    assert box.fake.url not in box.one("SELECT config::text FROM source")
    assert "which file or address" in box.sb("add", "calendar", fails=True)


def test_coverage_says_what_a_person_can_check(box):
    box.chat("01/03/2026 10:00 - Ana: hi\n09/03/2026 10:00 - Ana: bye\n", name="Kitchen")
    out = box.sb("coverage", "--source", "whatsapp")
    assert "missing: nothing that I know of" in out and "- Kitchen: 2 items, 2026-03-01 to 2026-03-09" in out
    box.chat(
        "01/03/2026 10:00 - Ana: hi\n09/03/2026 10:00 - Ana: bye\n10/03/2026 10:00 - Ana: <Media omitted>\n"
        "10/03/2026 10:01 - Ana added Rafael\n",
        name="Kitchen",
    )
    out = box.sb(
        "coverage", "--source", "whatsapp"
    )  # a notice is not a message, and a photo that stayed behind is told
    assert (
        "whatsapp (whatsapp): 3 items" in out and "missing: 1 photos, voice messages or files that did not come" in out
    )
    assert "[whatsapp · Kitchen] Ana: bye" in box.sb("timeline")


def segment(n: int, text: str, speaker: str = "Jane", **more) -> dict:
    return {
        "segment_id": f"s{n}",
        "speaker": speaker,
        "text": text,
        "start": n * 5.0,
        "end": n * 5.0 + 4,
        "completed": True,
    } | more


def test_vexa(box):
    meeting = {
        "id": 7,
        "platform": "google_meet",
        "native_meeting_id": "abc",
        "title": "Pricing",
        "status": "completed",
        "start_time": "2026-03-10T10:00:00",
        "end_time": "2026-03-10T10:30:00",
    }
    box.fake.meetings = [{"id": n, "status": "failed"} for n in range(100, 150)] + [
        meeting,
        {"id": 8, "status": "active"},
    ]
    box.fake.transcripts["7"] = meeting | {
        "segments": [
            segment(0, "Let's lock the renewal pricing by July"),
            segment(1, "who said this", ""),
            segment(2, "a draft", completed=False),
        ]
    }
    source = box.source("vexa", "vexa", url=box.fake.url)
    remember_secret("vexa", "vexa-key")
    counts = vexa.sync(box.con, box.config, source)  # the meeting is on the second page
    assert counts.new == 2
    assert vexa.sync(box.con, box.config, source).read == 0
    box.process()
    hit = box.ask("renewal pricing")["hits"][0]
    assert hit["proof"]["occurred_at"].startswith("2026-03-10T10:00:00") and "automatic" in hit["proof"]["warning"]
    remember_secret("vexa", "wrong")
    assert sync(box.con, box.config, "vexa", say=lambda _: None) is False
    assert "401" in box.one("SELECT last_error FROM source WHERE name = 'vexa'")


def test_folder_revises_and_never_deletes(box, tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    (root / "2026-03-02 rules.md").write_text("Quiet hours start at 22:00\n\nPets are allowed")
    (root / "photo.heic").write_bytes(b"?")
    source = box.source("files", "files", path=str(root))
    assert folder.sync(box.con, box.config, source).new == 1
    assert folder.sync(box.con, box.config, box.source("files", "files", path=str(root))).read == 0
    (root / "2026-03-02 rules.md").write_text("Quiet hours start at 23:30\n\nPets are allowed")
    assert folder.sync(box.con, box.config, box.source("files", "files", path=str(root))).revised == 1
    (root / "2026-03-02 rules.md").unlink()
    assert folder.sync(box.con, box.config, box.source("files", "files", path=str(root))).deleted == 0
    box.process()
    found = box.ask("quiet hours start")["hits"]
    assert len(found) == 1 and "23:30" in found[0]["excerpt"] and found[0]["proof"]["revision"] == 2
    assert found[0]["proof"]["occurred_at"].startswith("2026-03-02") and "warning" not in found[0]["proof"]
    (root / "warranty.txt").write_text("The hinges have a warranty of three years")
    folder.sync(box.con, box.config, box.source("files", "files", path=str(root)))
    box.process()
    assert "last changed" in box.ask("warranty of the hinges")["hits"][0]["proof"]["warning"]  # nothing else says when


def test_second_folder_needs_its_own_name(box, tmp_path):
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "note.txt").write_text(f"this is note {name}")
    box.sb("add", "files", tmp_path / "one")
    assert "--source" in box.sb("add", "files", tmp_path / "two", fails=True)
    box.sb("add", "files", tmp_path / "two", "--source", "more")
    box.sb("add", "files", tmp_path / "one")
    assert box.one("SELECT count(*) FROM event") == 2


def test_wacli(box, tmp_path):
    store = wa.build(tmp_path / "wacli.db")
    source = box.source("wa", "wacli", path=str(tmp_path / "wacli.db"))
    counts = wacli.sync(box.con, box.config, source)
    assert counts.new == 4  # the status broadcast stays out
    assert wacli.sync(box.con, box.config, source).read == 0
    assert (
        box.one(
            "SELECT count(DISTINCT author_id) FROM event WHERE author_id IN (SELECT id FROM identity WHERE kind = 'phone')"
        )
        == 1
    )
    now = int(time.time())
    store.execute(
        "UPDATE messages SET text = 'rehearsal is at eight', edited = 1, edited_ts = ? WHERE msg_id = 'A1'", (now,)
    )
    store.execute("UPDATE messages SET text = NULL, revoked = 1, deleted_at = ? WHERE msg_id = 'G2'", (now,))
    wa.add(store, wa.GROUP, "G3", wa.DM, "the folder is on the piano")
    store.execute("DELETE FROM messages WHERE msg_id = 'A2'")
    store.commit()
    counts = wacli.sync(box.con, box.config, source)
    assert (counts.new, counts.revised, counts.deleted) == (1, 1, 1)
    assert box.one("SELECT NOT deleted FROM current_event WHERE position->>'message_id' = 'A2'")
    assert box.one("SELECT count(*) FROM event WHERE body = 'I will bring cake'") == 1
    box.process()
    assert texts(box.ask("when is the rehearsal"))[0] == "rehearsal is at eight"


def test_wacli_is_opened_read_only(tmp_path):
    wa.build(tmp_path / "wacli.db").close()
    with pytest.raises(Exception, match="readonly"):
        wacli.open_store(tmp_path / "wacli.db").execute("DELETE FROM messages")


def test_wacli_needs_the_risk_accepted(box, tmp_path):
    wa.build(tmp_path / "wacli.db").close()
    assert "--accept-risk" in box.sb("add", "wacli", tmp_path / "wacli.db", fails=True)
    assert box.one("SELECT count(*) FROM source") == 0


@pytest.mark.skipif(not shutil.which("wacli"), reason="wacli is not installed")
def test_layout_of_the_installed_wacli(tmp_path):
    """Creates an empty store with the real program, away from any real one, and checks the columns."""
    subprocess.run(
        ["wacli", "--store", str(tmp_path / "store"), "chats", "list"],
        check=True,
        capture_output=True,
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin:" + str(shutil.which("wacli")).rsplit("/", 1)[0]},
    )
    wacli.open_store(tmp_path / "store" / "wacli.db").close()


# ---------------------------------------------------------------- the demo, with the real speech and reading models


def test_demo_from_sound_photo_and_pdf(models):
    box = models
    out = box.sb("demo")
    assert "WhatsApp: 30 read, 30 new" in out
    states = {r["piece"]: r["state"] for r in box.con.execute("SELECT piece, state FROM asset")}
    assert states == {"ocr": "done", "transcription": "done", "pdf": "done"}
    assert "7730" in texts(box.ask("alarm reset code"))[0]
    assert "240" in texts(box.ask("sign painter charged"))[0]
    pdf = box.ask("deliveries are not allowed before")["hits"][0]
    assert "06:30" in pdf["excerpt"] and pdf["proof"]["position"]["page"] in (1, 2)
    assert "WhatsApp: 30 read, 0 new" in box.sb("demo")
    box.sb("demo", "--remove")
    assert box.one("SELECT count(*) FROM event") == 0 and box.one("SELECT count(*) FROM original") == 0
