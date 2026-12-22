"""Writes to the archive. Nothing is overwritten: a change is a new revision, a deletion is a mark."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from itertools import batched

from psycopg.types.json import Jsonb

from . import originals
from .config import Config, Problem, machine_timezone

FROM_THE_FILE = "date taken from the file itself"  # weaker than a date in its name: a copy or an edit changes it


@dataclass(frozen=True)
class Who:
    kind: str  # email, phone or name
    value: str  # what makes it the same identity again
    name: str


@dataclass
class Asset:
    name: str
    member: str = ""
    sha256: str = ""  # defaults to the original of the item


@dataclass
class Item:
    key: str
    kind: str
    at: datetime  # with a time zone, always
    tz: str
    sha256: str
    position: dict
    author: Who | None = None
    title: str = ""
    body: str = ""
    people: Sequence[tuple[Who, str]] = ()
    assets: Sequence[Asset] = ()
    deleted: bool = False
    note: str | None = None
    meta: dict = field(default_factory=dict)
    version: str = ""  # hash of the file, when the item is a file and its content is what can change

    def content_hash(self) -> str:
        """Only what the author can change. Where it was read from does not make a new revision."""
        what = [
            self.kind,
            self.at.timestamp(),
            self.author and self.author.value,
            self.title,
            self.body,
            self.deleted,
            self.version,
        ]
        return hashlib.sha256(json.dumps(what, ensure_ascii=False).encode("utf-8", "replace")).hexdigest()


@dataclass
class Counts:
    read: int = 0
    new: int = 0
    revised: int = 0
    deleted: int = 0

    def __add__(self, o: Counts) -> Counts:
        return Counts(self.read + o.read, self.new + o.new, self.revised + o.revised, self.deleted + o.deleted)

    def __str__(self) -> str:
        extra = "".join(f", {n} {w}" for n, w in ((self.revised, "revised"), (self.deleted, "deleted")) if n)
        return f"{self.read} read, {self.new} new{extra}"


def email_id(address: str, name: str = "") -> Who:
    address = address.strip().lower()
    return Who("email", address, clean(name) or address)


def phone_digits(text: str) -> str | None:
    """Digits of an international number. Without the country code two people could look like one."""
    digits = re.sub(r"\D", "", text)
    return digits if text.strip().startswith("+") and 8 <= len(digits) <= 15 else None


def named(source: str, name: str) -> Who:
    """A display name only identifies someone inside its own source. A phone number does so everywhere."""
    if digits := phone_digits(name):
        return Who("phone", digits, name)
    return Who("name", f"{source}:{name.casefold()}", name)


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


class Forgotten(Problem):
    """The owner asked to forget this conversation."""


def add_source(con, name: str, kind: str, config: dict, automatic: bool = False) -> dict:
    row = con.execute("SELECT * FROM source WHERE name = %s", (name,)).fetchone()
    if row and row["kind"] != kind:
        raise Problem(f'"{name}" already exists as a {row["kind"]} source. Choose another --source name.')
    return con.execute(
        "INSERT INTO source (name, kind, config, automatic) VALUES (%s, %s, %s, %s)"
        " ON CONFLICT (name) DO UPDATE SET config = excluded.config, automatic = excluded.automatic RETURNING *",
        (name, kind, Jsonb(config), automatic),
    ).fetchone()


def container(con, source: dict, key: str, name: str, shape: str) -> dict | None:
    """None when the owner asked to forget this one."""
    if con.execute(
        "SELECT 1 FROM forgotten WHERE source_name = %s AND key_sha256 = %s",
        (source["name"], hashlib.sha256(key.encode()).hexdigest()),
    ).fetchone():
        return None
    return con.execute(
        "INSERT INTO container (source_id, key, name, shape) VALUES (%s, %s, %s, %s)"
        " ON CONFLICT (source_id, key) DO UPDATE SET name = excluded.name RETURNING *",
        (source["id"], key, name, shape),
    ).fetchone()


def save_cursor(con, container_id: int, cursor: dict) -> None:
    con.execute("UPDATE container SET cursor = %s WHERE id = %s", (Jsonb(cursor), container_id))


def note_gap(con, container_id: int, key: str, reason: str) -> None:
    con.execute(
        "INSERT INTO gap (container_id, key, reason) VALUES (%s, %s, %s)"
        " ON CONFLICT (container_id, key) DO UPDATE SET reason = excluded.reason, seen_at = now()",
        (container_id, key, reason),
    )


def identify(con, people: Iterable[Who]) -> dict[tuple[str, str], int]:
    """Same e-mail or same phone is the same person, in any source. Same name is only a suggestion."""
    ids = {}
    for who in set(people):
        row = con.execute("SELECT id FROM identity WHERE kind = %s AND value = %s", (who.kind, who.value)).fetchone()
        if not row:
            person = con.execute("INSERT INTO person (name) VALUES (%s) RETURNING id", (who.name,)).fetchone()
            row = con.execute(
                "INSERT INTO identity (person_id, kind, value, name) VALUES (%s, %s, %s, %s) RETURNING id",
                (person["id"], who.kind, who.value, who.name),
            ).fetchone()
        elif who.name not in (who.value, "+" + who.value):  # an address seen first without a name now has one
            con.execute(
                "UPDATE person p SET name = %s FROM identity i WHERE i.id = %s AND p.id = i.person_id"
                " AND p.name = i.name AND i.name IN (i.value, '+' || i.value)",
                (who.name, row["id"]),
            )
            con.execute(
                "UPDATE identity SET name = %s WHERE id = %s AND name IN (value, '+' || value)", (who.name, row["id"])
            )
        ids[who.kind, who.value] = row["id"]
    return ids


def record(con, config: Config, box: dict, items: Iterable[Item]) -> Counts:
    """Adds what is new, revises what changed, ignores what is already there. Safe to repeat."""
    total, used = Counts(), set()
    for batch in batched(items, 5000):
        total += _record(con, config, box, batch)
        used |= {i.sha256 for i in batch}
    for sha256 in used:
        originals.drop_if_unused(con, config, sha256)
    return total


def _record(con, config: Config, box: dict, batch: Sequence[Item]) -> Counts:
    counts = Counts(read=len(batch))
    latest = {i.key: i for i in batch}  # one key twice in a batch: the last one is the newest
    known = {
        r["key"]: r
        for r in con.execute(
            "SELECT i.key, i.id, i.event_id, e.revision, e.content_hash, e.occurred_at, e.deleted, e.title, e.body"
            " FROM item i JOIN event e ON e.id = i.event_id WHERE i.container_id = %s AND i.key = ANY(%s)",
            (box["id"], list(latest)),
        )
    }
    fresh, touched, same = [], [], []
    for item in latest.values():
        old = known.get(item.key)
        if old and item.deleted:
            if old["deleted"]:
                continue
            item.title, item.body = "", ""  # the mark carries no text; the old revision keeps it
        digest = item.content_hash()
        if old and old["content_hash"] == digest:
            same.append((item, old["event_id"]))
            continue
        fresh.append((item, old, digest))
        touched += [item.at, old["occurred_at"]] if old else [item.at]
        counts.new += not old
        counts.revised += bool(old and not item.deleted)
        counts.deleted += item.deleted
    people = identify(
        con, [w for i, _, _ in fresh for w in ([i.author] if i.author else []) + [p for p, _ in i.people]]
    )

    ids = [
        r["id"]
        for r in con.execute(
            "SELECT nextval(pg_get_serial_sequence('event', 'id')) AS id FROM generate_series(1, %s)", (len(fresh),)
        )
    ]
    created = iter(
        con.execute(
            "INSERT INTO item (container_id, key, event_id) SELECT %s, k, e FROM unnest(%s::text[], %s::bigint[])"
            " WITH ORDINALITY u(k, e, n) ORDER BY n RETURNING id, event_id",
            (
                box["id"],
                [i.key for i, old, _ in fresh if not old],
                [e for e, (_, old, _) in zip(ids, fresh) if not old],
            ),
        ).fetchall()
    )
    item_of = {r["event_id"]: r["id"] for r in created}
    with con.cursor() as cur:
        with cur.copy(
            "COPY event (id, item_id, source_id, container_id, revision, kind, occurred_at, occurred_tz,"
            " captured_tz, author_id, title, body, position, original_sha256, deleted, note, meta, content_hash)"
            " FROM STDIN"
        ) as copy:
            here = machine_timezone()
            for event_id, (i, old, digest) in zip(ids, fresh):
                copy.write_row(
                    (
                        event_id,
                        old["id"] if old else item_of[event_id],
                        box["source_id"],
                        box["id"],
                        old["revision"] + 1 if old else 1,
                        i.kind,
                        i.at,
                        i.tz,
                        here,
                        people[i.author.kind, i.author.value] if i.author else None,
                        _text(i.title),
                        _text(i.body),
                        Jsonb(i.position),
                        i.sha256,
                        i.deleted,
                        i.note,
                        Jsonb(i.meta),
                        digest,
                    )
                )
        cur.executemany(
            "UPDATE item SET event_id = %s WHERE id = %s", [(e, old["id"]) for e, (_, old, _) in zip(ids, fresh) if old]
        )
        cur.executemany(
            "INSERT INTO event_person VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
            [(e, people[w.kind, w.value], role) for e, (i, _, _) in zip(ids, fresh) for w, role in i.people],
        )
        from .process import piece_for  # imported here because process also reads the registry

        rows = [
            (
                e,
                a.sha256 or i.sha256,
                a.member,
                a.name,
                piece_for(a.name),
                "pending" if piece_for(a.name) else "unsupported",
            )
            for i, e in [(i, e) for e, (i, _, _) in zip(ids, fresh)] + same
            for a in i.assets
        ]
        # An old message can gain its audio later, when the same chat is exported again with media.
        cur.executemany(
            "INSERT INTO asset (event_id, original_sha256, member, name, piece, state)"
            " SELECT %s, %s, %s, %s, %s, %s WHERE NOT EXISTS (SELECT 1 FROM asset WHERE event_id = %s AND name = %s)",
            [(*r, r[0], r[3]) for r in rows],
        )
    if touched:
        con.execute(
            "INSERT INTO dirty VALUES (%s, %s, %s) ON CONFLICT (container_id) DO UPDATE SET"
            " from_at = least(dirty.from_at, excluded.from_at), to_at = greatest(dirty.to_at, excluded.to_at)",
            (box["id"], min(touched), max(touched)),
        )
    return counts


def _text(text: str) -> str:
    """Postgres text holds neither NUL nor the lone surrogates that broken e-mail headers produce."""
    return text.replace("\x00", "").encode("utf-8", "replace").decode()
