"""E-mail. IMAP is opened with EXAMINE and read with BODY.PEEK[], so nothing is ever marked as read."""

from __future__ import annotations

import email
import email.policy
import imaplib
import re
import ssl
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

from .. import originals, registry
from ..config import Config, Problem, local_now, source_secret
from ..providers import is_loopback
from ..registry import Asset, Counts, Item

LARGEST = 50 << 20
imaplib._MAXLINE = 10 << 20  # long UID lists come in a single line


class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "table", "blockquote"}

    def __init__(self) -> None:
        super().__init__()
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in ("script", "style", "head")
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    return re.sub(r"\n\s*\n+", "\n\n", "".join(parser.parts)).strip()


def _content(part: EmailMessage) -> str:
    try:
        return part.get_content()
    except (LookupError, UnicodeError, AssertionError):  # unknown or wrong charset
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def _header(message: EmailMessage, name: str) -> str:
    try:
        return registry.clean(str(message.get(name, "")))
    except Exception:  # the standard parser raises many types on malformed headers
        raw = next((v for k, v in message.raw_items() if k.lower() == name.lower()), "")
        return registry.clean(str(raw))


def to_item(raw: bytes, sha256: str, tz: str, received: datetime | None = None, position: dict | None = None) -> Item:
    message = email.message_from_bytes(raw, policy=email.policy.default)
    note = None
    try:
        at = parsedate_to_datetime(_header(message, "Date"))
        at = at if at.tzinfo else at.replace(tzinfo=UTC)
    except (TypeError, ValueError, IndexError):
        at, note = received or local_now(), "no valid Date header: this is when the server received it"
    body, body_part, assets = "", None, []
    for n, part in enumerate(message.walk()):
        if part.is_multipart():
            continue
        name = part.get_filename()
        if name or part.get_content_disposition() == "attachment":
            assets.append(Asset(registry.clean(name or f"attachment-{n}"), member=f"part:{n}"))
        elif part.get_content_type() == "text/plain" and (body_part is None or body_part[1] == "html"):
            body, body_part = _content(part), (n, "plain")
        elif part.get_content_type() == "text/html" and body_part is None:
            body, body_part = html_to_text(_content(part)), (n, "html")
    sender = getaddresses([_header(message, "From")])
    people = [
        (registry.email_id(address, name), role)
        for role in ("To", "Cc")
        for name, address in getaddresses([_header(message, role)])
        if "@" in address
    ]
    # A Message-ID can be missing, repeated or forged. The bytes cannot.
    return Item(
        key=sha256,
        kind="email",
        at=at,
        tz=tz,
        sha256=sha256,
        note=note,
        position=(position or {}) | ({"part": body_part[0]} if body_part else {}),
        author=registry.email_id(sender[0][1], sender[0][0]) if sender and "@" in sender[0][1] else None,
        title=_header(message, "Subject"),
        body=body.replace("\r\n", "\n").rstrip(),
        people=[(w, r.lower()) for w, r in people],
        assets=assets,
        meta={
            k: v
            for k, v in (("message_id", _header(message, "Message-ID")), ("reply_to", _header(message, "In-Reply-To")))
            if v
        },
    )


def connect(config: Config, source: dict) -> imaplib.IMAP4:
    c = source["config"]
    try:
        if c.get("tls", True):
            server = imaplib.IMAP4_SSL(c["host"], c["port"], ssl_context=ssl.create_default_context(), timeout=60)
        elif is_loopback(c["host"]):
            server = imaplib.IMAP4(c["host"], c["port"], timeout=60)
        else:
            raise Problem("IMAP without TLS is only accepted on this machine (127.0.0.1).")
        server.login(c["user"], source_secret(source["name"], c))
    except (OSError, imaplib.IMAP4.error) as e:
        raise Problem(f"{source['name']}: could not open the mailbox: {e}") from None
    return server


def sync(con, config: Config, source: dict) -> Counts:
    total = Counts()
    server = connect(config, source)
    try:
        for mailbox in source["config"]["mailboxes"]:
            box = registry.container(con, source, mailbox, mailbox, "documents")
            if box:
                total += _sync_mailbox(con, config, source, box, server, mailbox)
    except (OSError, imaplib.IMAP4.error) as e:
        raise Problem(f"{source['name']}: the mail server stopped answering: {e}") from None
    finally:
        try:
            server.logout()
        except (OSError, imaplib.IMAP4.error):
            pass
    return total


def _sync_mailbox(con, config: Config, source: dict, box: dict, server, mailbox: str) -> Counts:
    quoted = '"' + mailbox.replace("\\", "\\\\").replace('"', '\\"') + '"'
    status, _ = server.select(quoted, readonly=True)  # readonly=True sends EXAMINE
    if status != "OK":
        raise Problem(
            f"{source['name']}: there is no mailbox called {mailbox}. There are: {', '.join(_mailboxes(server))}"
        )
    validity = int(server.response("UIDVALIDITY")[1][0])
    cursor = box["cursor"]
    last = cursor.get("uid", 0) if cursor.get("uidvalidity") == validity else 0  # new validity: the UIDs were reused
    _, data = server.uid("SEARCH", None, f"UID {last + 1}:*")
    uids = sorted(u for u in map(int, (data[0] or b"").split()) if u > last)  # "n:*" always returns the last one
    total, tz = Counts(), source["config"].get("timezone") or config.timezone
    for start in range(0, len(uids), 50):
        chunk, items = uids[start : start + 50], []
        for uid, size in _sizes(server, chunk).items():
            if size > LARGEST:
                registry.note_gap(con, box["id"], str(uid), f"message larger than {LARGEST >> 20} MB")
                continue
            _, reply = server.uid("FETCH", str(uid), "(INTERNALDATE BODY.PEEK[])")
            raw = next((r for r in reply if isinstance(r, tuple)), None)
            if not raw:  # deleted between the search and the fetch
                continue
            stamp = imaplib.Internaldate2tuple(raw[0]) or imaplib.Internaldate2tuple(
                b"".join(r for r in reply if isinstance(r, bytes))
            )
            received = datetime(*stamp[:6]).astimezone() if stamp else None
            sha256 = originals.store(con, config, raw[1], f"{mailbox} {uid}.eml")
            items.append(to_item(raw[1], sha256, tz, received, {"uid": uid, "uidvalidity": validity}))
        total += registry.record(con, config, box, items)
        registry.save_cursor(con, box["id"], {"uidvalidity": validity, "uid": chunk[-1]})
        con.commit()  # an interrupted first sync resumes from here
    return total


def _mailboxes(server) -> list[str]:
    """The names as the server writes them, which is how they have to be asked for."""
    lines = [line for line in server.list()[1] or [] if isinstance(line, bytes)]
    found = [re.search(r'\) (?:"[^"]*"|NIL) (.+)$', line.decode("ascii", "replace")) for line in lines]
    return [m[1].strip('"') for m in found if m]


def _sizes(server, uids: list[int]) -> dict[int, int]:
    _, reply = server.uid("FETCH", ",".join(map(str, uids)), "(RFC822.SIZE)")
    found = {}
    for line in reply:
        text = (line[0] if isinstance(line, tuple) else line or b"").decode("ascii", "replace")
        if (uid := re.search(r"UID (\d+)", text)) and (size := re.search(r"RFC822\.SIZE (\d+)", text)):
            found[int(uid[1])] = int(size[1])
    return dict(sorted(found.items()))


def add_folder(con, config: Config, source: dict, folder: Path) -> Counts:
    """A folder of .eml files, the way most mail programs export."""
    box = registry.container(con, source, folder.name, folder.name, "documents")
    if not box:
        return Counts()
    items = []
    for path in sorted(folder.rglob("*.eml")):
        raw = path.read_bytes()
        items.append(to_item(raw, originals.store(con, config, raw, path.name), config.timezone))
    return registry.record(con, config, box, items)
