"""Continuous WhatsApp through the SQLite database of wacli, opened read-only.

wacli is not made by WhatsApp. Using it can get the number blocked, so this source is off until the owner asks."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from .. import originals, registry
from ..config import Config, Problem
from ..registry import Asset, Counts, Item, Who

RISK = (
    "wacli is an unofficial client. WhatsApp's terms forbid unauthorised automated access and WhatsApp may block"
    " the number that uses it. sb only reads the database wacli keeps on this machine, but the risk to your"
    " number is real and yours. The official export (sb add whatsapp) does not have it."
)
COLUMNS = (
    "rowid",
    "chat_jid",
    "msg_id",
    "sender_jid",
    "sender_name",
    "ts",
    "from_me",
    "text",
    "display_text",
    "quoted_msg_id",
    "reaction_to_id",
    "media_type",
    "media_caption",
    "filename",
    "mime_type",
    "local_path",
    "revoked",
    "deleted_for_me",
    "deleted_at",
    "deletion_reason",
    "edited",
    "edited_ts",
    "downloaded_at",
)


def open_store(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise Problem(f"No wacli database at {path}.")
    con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only = ON")
    have = {r["name"] for r in con.execute("PRAGMA table_info(messages)")} | {"rowid"}
    if missing := set(COLUMNS) - have:
        raise Problem(f"This wacli version has another database layout (missing: {', '.join(sorted(missing))}).")
    return con


def sync(con, config: Config, source: dict) -> Counts:
    total = Counts()
    tz = source["config"].get("timezone") or config.timezone
    with closing(open_store(Path(source["config"]["path"]))) as store:
        names = {
            r["jid"]: r["full_name"] or r["business_name"] or r["push_name"] or r["first_name"]
            for r in store.execute("SELECT * FROM contacts")
        }
        chats = store.execute(
            "SELECT c.jid, COALESCE(NULLIF(c.name, ''), g.name) AS name FROM chats c"
            " LEFT JOIN groups g ON g.jid = c.jid ORDER BY c.jid"
        ).fetchall()
        for chat in chats:
            if chat["jid"].endswith(("@broadcast", "@newsletter")):
                continue
            box = registry.container(
                con, source, chat["jid"], chat["name"] or names.get(chat["jid"]) or chat["jid"], "conversation"
            )
            if box:
                total += _sync_chat(con, config, source, box, store, names, tz)
                con.commit()
    return total


def _sync_chat(con, config: Config, source: dict, box: dict, store, names: dict, tz: str) -> Counts:
    """New rows by rowid; edits and deletions by their own clocks, because they change an old row in place.
    A row that disappears is not treated as deleted: wacli may simply have been rebuilt."""
    zero = {"rowid": 0, "edited_ts": 0, "deleted_at": 0, "downloaded_at": 0}
    cursor = zero | box["cursor"]
    top = store.execute("SELECT max(rowid) FROM messages WHERE chat_jid = ?", (box["key"],)).fetchone()[0] or 0
    if top < cursor["rowid"]:  # a new database: read it all again, the keys avoid duplicates
        cursor = zero
    clocks = [c for c in zero if c != "rowid"]  # in seconds, so ">=": the last second may still get another change
    rows = [
        dict(r)
        for r in store.execute(
            f"SELECT {', '.join(COLUMNS)} FROM messages WHERE chat_jid = ? AND COALESCE(reaction_to_id, '') = ''"
            f" AND (rowid > ? OR {' OR '.join(f'({c} > 0 AND {c} >= ?)' for c in clocks)}) ORDER BY ts, rowid",
            (box["key"], cursor["rowid"], *(cursor[c] for c in clocks)),
        )
    ]
    if not rows:
        return Counts()
    # One original per chat and per run, one message per line, exactly as wacli had it.
    data = "\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows).encode()
    sha256 = originals.store(con, config, data, f"wacli {box['name']}.jsonl")
    items = [_item(con, config, source, box, row, line, sha256, names, tz) for line, row in enumerate(rows, 1)]
    counts = registry.record(con, config, box, items)
    registry.save_cursor(
        con,
        box["id"],
        {"rowid": max(top, cursor["rowid"])} | {c: max([cursor[c], *(r[c] or 0 for r in rows)]) for c in clocks},
    )
    return counts


def _item(
    con, config: Config, source: dict, box: dict, row: dict, line: int, sha256: str, names: dict, tz: str
) -> Item:
    jid = row["sender_jid"] or ("" if row["from_me"] else box["key"])
    user, _, server = jid.partition("@")
    user = user.partition(":")[0]  # 4470…:12@s.whatsapp.net is the same person on another device
    name = names.get(f"{user}@{server}") or row["sender_name"] or ""
    if server == "s.whatsapp.net" and user.isdigit():
        author = Who("phone", user, registry.clean(name) or "+" + user)
    elif row["from_me"]:
        author = Who("name", f"{source['name']}:(me)", "Me")
    else:  # @lid hides the number: all there is, is a name
        author = Who("name", f"{source['name']}:{jid}", registry.clean(name) or jid)
    deleted = bool(row["revoked"] or row["deleted_for_me"] or row["deleted_at"])
    assets = []
    if row["media_type"] and row["local_path"] and not deleted:
        path = Path(row["local_path"])
        if path.is_file():
            label = row["filename"] or path.name
            con.execute("DELETE FROM gap WHERE container_id = %s AND key = %s", (box["id"], row["msg_id"]))
            assets = [
                Asset(label if Path(label).suffix else path.name, sha256=originals.store(con, config, path, path.name))
            ]
        else:
            registry.note_gap(con, box["id"], row["msg_id"], "media not on disk")
    elif row["media_type"] and not deleted:
        registry.note_gap(con, box["id"], row["msg_id"], "media not downloaded by wacli")
    return Item(
        key=row["msg_id"],
        kind="media" if row["media_type"] else "message",
        at=datetime.fromtimestamp(row["ts"], UTC),
        tz=tz,
        sha256=sha256,
        position={"line": line, "message_id": row["msg_id"]},
        author=author,
        body=(row["text"] or row["media_caption"] or "").strip(),
        deleted=deleted,
        assets=assets,
        note=("deleted in WhatsApp" if row["revoked"] else row["deletion_reason"] or "deleted") if deleted else None,
        meta={k: v for k, v in (("reply_to", row["quoted_msg_id"]), ("edited", bool(row["edited"]))) if v},
    )
