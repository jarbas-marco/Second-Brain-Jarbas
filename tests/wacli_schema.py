"""The three wacli tables sb reads, with the columns of wacli 0.16 and 0.30 that matter. Built from empty stores."""

import sqlite3
import time

SCHEMA = """
CREATE TABLE chats (jid TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT);
CREATE TABLE contacts (jid TEXT PRIMARY KEY, phone TEXT, push_name TEXT, full_name TEXT, first_name TEXT,
  business_name TEXT, system_name TEXT, updated_at INTEGER NOT NULL);
CREATE TABLE groups (jid TEXT PRIMARY KEY, name TEXT, updated_at INTEGER NOT NULL);
CREATE TABLE messages (rowid INTEGER PRIMARY KEY AUTOINCREMENT, chat_jid TEXT NOT NULL, msg_id TEXT NOT NULL,
  sender_jid TEXT, sender_name TEXT, ts INTEGER NOT NULL, from_me INTEGER NOT NULL, text TEXT, display_text TEXT,
  quoted_msg_id TEXT, reaction_to_id TEXT, media_type TEXT, media_caption TEXT, filename TEXT, mime_type TEXT,
  local_path TEXT, downloaded_at INTEGER, revoked INTEGER NOT NULL DEFAULT 0, deleted_for_me INTEGER NOT NULL DEFAULT 0,
  deleted_at INTEGER, deletion_reason TEXT, edited INTEGER NOT NULL DEFAULT 0, edited_ts INTEGER NOT NULL DEFAULT 0,
  UNIQUE(chat_jid, msg_id));
"""
DM, GROUP = "442079460111@s.whatsapp.net", "1203630@g.us"


def build(path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript(SCHEMA)
    con.execute(
        "INSERT INTO chats VALUES (?, 'dm', NULL), (?, 'group', 'Choir'), ('status@broadcast', 'broadcast', 'Status')",
        (DM, GROUP),
    )
    con.execute("INSERT INTO contacts VALUES (?, '442079460111', 'mo', 'Mona Field', NULL, NULL, NULL, 0)", (DM,))
    add(con, DM, "A1", DM, "rehearsal is at seven")
    add(con, DM, "A2", None, "see you there", from_me=1)
    add(con, GROUP, "G1", "442079460111:7@s.whatsapp.net", "bring the blue folder")
    add(con, GROUP, "G2", "99887766@lid", "I will bring cake", name="Otto")
    add(con, "status@broadcast", "S1", DM, "a status nobody asked to keep")
    con.commit()
    return con


def add(con, chat, msg_id, sender, text, from_me=0, name=None, **more) -> None:
    row = {
        "chat_jid": chat,
        "msg_id": msg_id,
        "sender_jid": sender,
        "sender_name": name,
        "ts": int(time.time()) - 3600,
        "from_me": from_me,
        "text": text,
    } | more
    con.execute(f"INSERT INTO messages ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
