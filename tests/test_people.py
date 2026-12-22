import wacli_schema as wa

from sb import people
from sb import search as s
from sb.sources import calendar, mail, wacli

MAIL = b"From: Mona Field <MONA@choir.example>\r\nTo: me@home.example\r\nSubject: Programme\r\nDate: Mon, 09 Mar 2026 11:24:00 +0000\r\n\r\nWe open with Bach\r\n"
ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:x
BEGIN:VEVENT
UID:1
DTSTART:20260422T113000Z
SUMMARY:Concert
ORGANIZER;CN=M. Field:mailto:mona@choir.example
END:VEVENT
END:VCALENDAR
"""


def fill(box, tmp_path):
    (tmp_path / "m").mkdir()
    (tmp_path / "m" / "a.eml").write_bytes(MAIL)
    (tmp_path / "c.ics").write_text(ICS)
    wa.build(tmp_path / "wacli.db").close()
    mail.add_folder(box.con, box.config, box.source("mail", "mail-folder"), tmp_path / "m")
    calendar.sync(box.con, box.config, box.source("cal", "calendar", path=str(tmp_path / "c.ics")))
    wacli.sync(box.con, box.config, box.source("wa", "wacli", path=str(tmp_path / "wacli.db")))
    box.chat("01/03/2026 10:00 - +44 20 7946 0111: I lost my phone\n01/03/2026 10:01 - Mona Field: found it\n")
    return s.owner(box.con)


def test_equal_address_joins_and_equal_name_only_suggests(box, tmp_path):
    owner = fill(box, tmp_path)
    by_mail = people.person(box.con, box.config, owner, "mona@choir.example")
    assert {x["source"] for x in by_mail["appears_in"]} == {"mail", "cal"}
    by_phone = people.person(box.con, box.config, owner, "+44 20 7946 0111")
    assert {x["source"] for x in by_phone["appears_in"]} == {"wa", "whatsapp"}
    assert by_mail["person_id"] != by_phone["person_id"]
    pairs = {frozenset((a["id"], b["id"])) for a, b in people.suggestions(box.con, owner)}
    assert frozenset((by_mail["person_id"], by_phone["person_id"])) in pairs


def test_the_owner_joins_and_separates(box, tmp_path):
    owner = fill(box, tmp_path)
    a = people.person(box.con, box.config, owner, "mona@choir.example")["person_id"]
    b = people.person(box.con, box.config, owner, "+44 20 7946 0111")["person_id"]
    people.link(box.con, a, b)
    joined = people.person(box.con, box.config, owner, "mona@choir.example")
    assert {x["source"] for x in joined["appears_in"]} == {"mail", "cal", "wa", "whatsapp"}
    people.unlink(box.con, "mona@choir.example")
    assert {x["source"] for x in people.person(box.con, box.config, owner, "mona@choir.example")["appears_in"]} == {
        "mail",
        "cal",
    }
