"""Turns the archive into something searchable: files into text, text into passages, passages into vectors.
All of it is derived. Losing it costs time, not data."""

from __future__ import annotations

import hashlib
import io
import sys
import time
from datetime import datetime, timedelta
from pathlib import PurePath
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from . import originals
from .config import Config, Problem
from .providers import Release, dimensions, embed_documents, goes_to, local_speech_model, read_image, transcribe

PAUSE = timedelta(minutes=30)  # a longer silence starts another passage
SIZE = 1200  # characters per passage, more or less
INLINE = 1200  # an extracted text up to this size stays in the flow of the conversation
KINDS = {
    "transcription": "opus ogg oga m4a mp3 aac amr wav flac wma webm",
    "ocr": "jpg jpeg png webp tif tiff bmp",
    "pdf": "pdf",
    "text": "txt md markdown csv log",
}
PIECE = {ext: piece for piece, extensions in KINDS.items() for ext in extensions.split()}


def piece_for(name: str) -> str | None:
    return PIECE.get(PurePath(name).suffix.lower().lstrip("."))


def progress(done: int, total: int, what: str) -> None:
    if sys.stderr.isatty() or done == total:
        print(f"\r  {what}: {done}/{total}", end="\n" if done == total else "", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- files into text


def extract(con, config: Config, retry: bool = False, deadline: float | None = None) -> dict[str, int]:
    """A file that fails is tried again by itself, waiting longer each time, and left alone after four tries."""
    if retry:
        con.execute("UPDATE asset SET state = 'pending', tries = 0 WHERE state = 'failed'")
    waiting = con.execute(
        "SELECT a.*, e.container_id, e.occurred_at, s.name AS source, s.api_pieces FROM asset a"
        " JOIN event e ON e.id = a.event_id JOIN source s ON s.id = e.source_id"
        " WHERE a.state = 'pending' OR (a.state = 'failed' AND a.tries < 4 AND a.tried_at < now() - a.tries * interval '1 hour')"
        " ORDER BY e.occurred_at DESC"
    ).fetchall()  # recent first: they matter sooner
    result = {"done": 0, "empty": 0, "failed": 0}
    for n, asset in enumerate(waiting, 1):
        if deadline and time.monotonic() > deadline:
            break
        state, detail, extraction = "done", None, None
        try:
            data = originals.read_member(config, asset["original_sha256"], asset["member"])
            digest = hashlib.sha256(data).hexdigest()
            engine, read = _reader(config, asset)
            extraction = con.execute(
                "SELECT id, segments FROM extraction WHERE content_sha256 = %s AND engine = %s", (digest, engine)
            ).fetchone()
            if not extraction:  # the same file sent twice is read once
                extraction = con.execute(
                    "INSERT INTO extraction (content_sha256, engine, segments) VALUES (%s, %s, %s) RETURNING id, segments",
                    (digest, engine, Jsonb(read(data))),
                ).fetchone()
            state = "done" if extraction["segments"] else "empty"
        except Exception as e:  # one broken file must not stop the queue
            con.rollback()
            state, detail = "failed", (str(e) if isinstance(e, Problem) else f"{type(e).__name__}: {e}")[:300]
            extraction = None
        con.execute(
            "UPDATE asset SET state = %s, detail = %s, extraction_id = %s, tries = tries + 1, tried_at = now() WHERE id = %s",
            (state, detail, extraction and extraction["id"], asset["id"]),
        )
        con.execute(
            "INSERT INTO dirty VALUES (%s, %s, %s) ON CONFLICT (container_id) DO UPDATE SET"
            " from_at = least(dirty.from_at, excluded.from_at), to_at = greatest(dirty.to_at, excluded.to_at)",
            (asset["container_id"], asset["occurred_at"], asset["occurred_at"]),
        )
        con.commit()
        result[state] += 1
        progress(n, len(waiting), "files read")
    return result


def _reader(config: Config, asset: dict):
    """The engine's name and the function that reads this file, here or in the API this source is released to."""
    source = {"name": asset["source"], "api_pieces": asset["api_pieces"]}

    def release(piece: str) -> Release | None:
        return Release(config, piece, [source]) if goes_to(config, piece, source) == "api" else None

    if asset["piece"] == "transcription":
        r = release("transcription")
        return (
            r.piece.id if r else f"local:whisper-{local_speech_model(config)}",
            lambda data: transcribe(config, data, asset["name"], r),
        )
    if asset["piece"] == "text":
        return "text", _read_text
    r = release("ocr")
    engine = r.piece.id if r else "local:tesseract"
    if asset["piece"] == "ocr":
        return engine, lambda data: _segments([(read_image(config, data, r), {})])
    return f"pypdf+{engine}", lambda data: _read_pdf(config, data, r)


def _segments(found: list[tuple[str, dict]]) -> list[dict]:
    return [
        {"text": text.strip().replace("\x00", ""), "position": position} for text, position in found if text.strip()
    ]


def _read_text(data: bytes) -> list[dict]:
    text = data.decode("utf-8-sig", "replace").replace("\r\n", "\n")
    return _segments([(paragraph, {"line": line}) for paragraph, line in _paragraphs(text)])


def _paragraphs(text: str, skip: str | None = None) -> list[tuple[str, int]]:
    """Each paragraph with the number of its first line in the text as it was, even when some lines are skipped."""
    found, lines, start = [], [], 0
    for n, line in enumerate([*text.split("\n"), ""], 1):
        if line.strip() and not (skip and line.startswith(skip)):
            start = start or n
            lines.append(line)
        elif lines:
            found.append(("\n".join(lines), start))
            lines, start = [], 0
    return found


def _read_pdf(config: Config, data: bytes, release: Release | None) -> list[dict]:
    from pypdf import PdfReader

    pages = []
    for n, page in enumerate(PdfReader(io.BytesIO(data)).pages, 1):
        text = page.extract_text() or ""
        if len(text.strip()) < 20:  # no text layer: a scan
            text = "\n".join([text, *(read_image(config, image.data, release) for image in page.images)])
        pages.append((text, {"page": n}))
    return _segments(pages)


# ---------------------------------------------------------------- text into passages

EVENTS = """
SELECT e.id, e.occurred_at, e.occurred_tz, e.kind, e.title, e.body, e.position, i.name AS author, i.value AS address,
  COALESCE((SELECT jsonb_agg(jsonb_build_object('name', a.name, 'piece', a.piece, 'segments', x.segments) ORDER BY a.id)
            FROM asset a JOIN extraction x ON x.id = a.extraction_id WHERE a.event_id = e.id), '[]') AS files
FROM item t JOIN event e ON e.id = t.event_id LEFT JOIN identity i ON i.id = e.author_id
WHERE t.container_id = %(box)s AND NOT e.deleted AND e.occurred_at BETWEEN %(from)s AND %(to)s
ORDER BY e.occurred_at, e.id
"""


def rebuild(con) -> int:
    """Rebuilds only the stretch that changed, from the silence before it to the silence after it."""
    stretches = con.execute(
        "SELECT d.*, c.name, c.shape, c.source_id, s.kind AS source_kind FROM dirty d"
        " JOIN container c ON c.id = d.container_id JOIN source s ON s.id = c.source_id"
    ).fetchall()
    built = 0
    for n, box in enumerate(stretches, 1):
        try:
            built += _rebuild_one(con, box)
            con.commit()
        except psycopg.OperationalError:
            raise
        except Exception as e:  # it stays marked, and the other conversations go on
            con.rollback()
            print(f"  could not index {box['name']}: {type(e).__name__}: {e}", file=sys.stderr)
        progress(n, len(stretches), "conversations and folders indexed")
    return built


def _rebuild_one(con, box: dict) -> int:
    window = {"box": box["container_id"], "from": box["from_at"], "to": box["to_at"]}
    if box["shape"] == "conversation":
        window["from"], window["to"] = _between_silences(con, window)
    # Vectors are expensive: keep them aside and give them back to every text that did not change.
    con.execute(
        "CREATE TEMP TABLE kept ON COMMIT DROP AS SELECT DISTINCT ON (title, md5(text)) title, text, model,"
        " embedding FROM unit WHERE container_id = %(box)s AND end_at >= %(from)s AND start_at <= %(to)s"
        " AND embedding IS NOT NULL",
        window,
    )
    con.execute(
        "DELETE FROM passage WHERE container_id = %(box)s AND end_at >= %(from)s AND start_at <= %(to)s", window
    )
    events = con.execute(EVENTS, window).fetchall()
    passages = _conversation(box, events) if box["shape"] == "conversation" else _documents(box, events)
    _save(con, box, passages)
    con.execute(
        "UPDATE unit u SET model = k.model, embedding = k.embedding FROM kept k WHERE u.container_id = %s"
        " AND u.embedding IS NULL AND u.title = k.title AND u.text = k.text",
        (box["container_id"],),
    )
    con.execute("DELETE FROM dirty WHERE container_id = %s", (box["container_id"],))
    return len(passages)


def _between_silences(con, window: dict) -> tuple[datetime, datetime]:
    row = con.execute(
        """
        WITH gaps AS (SELECT e.occurred_at AS at, lag(e.occurred_at) OVER (ORDER BY e.occurred_at) AS before
                      FROM item t JOIN event e ON e.id = t.event_id WHERE t.container_id = %(box)s)
        SELECT (SELECT max(at) FROM gaps WHERE at <= %(from)s AND (before IS NULL OR at - before > %(pause)s)) AS start,
               (SELECT min(before) FROM gaps WHERE before >= %(to)s AND at - before > %(pause)s) AS stop""",
        window | {"pause": PAUSE},
    ).fetchone()
    return row["start"] or window["from"], row["stop"] or datetime.max.replace(tzinfo=ZoneInfo("UTC"), year=9000)


def _heading(name: str, at: datetime, tz: str) -> str:
    return f"{name}, {at.astimezone(ZoneInfo(tz)):%A, %d %B %Y}"


def _inline(event: dict) -> str:
    """What a message says, including what was heard or read in its files."""
    parts = [event["body"]]
    for f in event["files"]:
        text = " ".join(s["text"] for s in f["segments"])
        if text and len(text) <= INLINE:
            parts.append(f"[{'audio' if f['piece'] == 'transcription' else f['name']}] {text}")
    return "\n".join(p for p in parts if p)


def _conversation(box: dict, events: list[dict]) -> list[dict]:
    """Joins messages that are close in time. "Could be" says nothing alone; under the question, it does."""
    lines = [(e, text) for e in events if (text := _inline(e))]
    passages: list[dict] = []

    def close(group: list) -> None:
        first = group[0][0]
        heading = _heading(box["name"], first["occurred_at"], first["occurred_tz"])
        body = "\n".join(f"{e['author'] or 'WhatsApp'}: {t}" for e, t in group)
        # The passage gets a vector and so does each message, with the name of who said it. Without the
        # name, a question about a person does not find what that person wrote.
        units = [(None, heading, body, group[0][0]["position"])]
        units += [
            (e["id"], e["author"], t, e["position"])
            for e, t in group
            if e["author"] and len(t) >= 12 and len(group) > 1  # a notice from WhatsApp is only context
        ]
        passages.append(
            {
                "start": first["occurred_at"],
                "end": group[-1][0]["occurred_at"],
                "events": [e["id"] for e, _ in group],
                "body": f"{heading}\n{body}",
                "units": units,
            }
        )

    group: list = []
    for e, text in lines:
        if group:
            pause = e["occurred_at"] - group[-1][0]["occurred_at"] > PAUSE
            if pause or sum(len(t) for _, t in group) + len(text) > SIZE:
                close(group)  # cut in the middle of a subject: repeat the last message
                group = group[-1:] if not pause and len(group[-1][1]) < SIZE / 3 else []
        group.append((e, text))
    if group:
        close(group)
    for e in events:  # a long file inside a chat is a document of its own
        for f in e["files"]:
            if sum(len(s["text"]) for s in f["segments"]) > INLINE:
                heading = _heading(
                    f"{f['name']}, sent by {e['author'] or 'unknown'} in {box['name']}",
                    e["occurred_at"],
                    e["occurred_tz"],
                )
                passages += _split(
                    e, heading, [(s["text"], s["position"] | {"attachment": f["name"]}) for s in f["segments"]]
                )
    return passages


def _from(event: dict) -> str:
    if not event["author"]:
        return ""
    has_address = "@" in event["address"] and event["address"] != event["author"]
    return f" from {event['author']}" + (f" <{event['address']}>" if has_address else "")


def _documents(box: dict, events: list[dict]) -> list[dict]:
    passages = []
    for e in events:
        title = f"{e['title'] or box['name']}{_from(e)}"
        if e["body"]:
            paragraphs = _paragraphs(e["body"], skip=">")  # replies quote the past, which is already here
            found = [(text, e["position"] | {"line": line}) for text, line in paragraphs]
            passages += _split(e, _heading(title, e["occurred_at"], e["occurred_tz"]), found)
        elif not e["files"]:
            passages += _split(e, _heading(box["name"], e["occurred_at"], e["occurred_tz"]), [(title, e["position"])])
        for f in e["files"]:
            name = title if e["title"].endswith(f["name"]) else f"{f['name']}, attached to {title}"
            passages += _split(
                e,
                _heading(name, e["occurred_at"], e["occurred_tz"]),
                [(s["text"], s["position"] | {"file": f["name"]}) for s in f["segments"]],
            )
    return passages


def _split(event: dict, heading: str, segments: list[tuple[str, dict]]) -> list[dict]:
    pieces = []
    for text, position in segments:
        while len(text) > SIZE:
            cut = max(text.rfind(mark, SIZE // 2, SIZE) for mark in ("\n", ". ", "。", " ")) + 1 or SIZE
            pieces.append((text[:cut].strip(), position))
            text = text[cut:]
        if text.strip():
            pieces.append((text.strip(), position))
    passages, group = [], []

    def close() -> None:
        body = "\n".join(t for t, _ in group)
        units = [(event["id"], heading, body, group[0][1])]
        units += [(event["id"], heading.split(",")[0], t, p) for t, p in group if len(t) >= 12 and len(group) > 1]
        passages.append(
            {
                "start": event["occurred_at"],
                "end": event["occurred_at"],
                "events": [event["id"]],
                "body": f"{heading}\n{body}",
                "units": units,
            }
        )

    for text, position in pieces:
        if group and sum(len(t) for t, _ in group) + len(text) > SIZE:
            close()
            group = []
        group.append((text, position))
    if group:
        close()
    return passages


def _save(con, box: dict, passages: list[dict]) -> None:
    ids = [
        r["id"]
        for r in con.execute(
            "SELECT nextval(pg_get_serial_sequence('passage', 'id')) AS id FROM generate_series(1, %s)",
            (len(passages),),
        )
    ]
    with con.cursor() as cur:
        with cur.copy(
            "COPY passage (id, source_id, container_id, start_at, end_at, event_ids, body) FROM STDIN"
        ) as copy:
            for i, p in zip(ids, passages):
                copy.write_row((i, box["source_id"], box["container_id"], p["start"], p["end"], p["events"], p["body"]))
        with cur.copy(
            "COPY unit (passage_id, event_id, source_id, container_id, start_at, end_at, title, text, position)"
            " FROM STDIN"
        ) as copy:
            for i, p in zip(ids, passages):
                for event_id, title, text, position in p["units"]:
                    copy.write_row(
                        (
                            i,
                            event_id,
                            box["source_id"],
                            box["container_id"],
                            p["start"],
                            p["end"],
                            title,
                            text,
                            Jsonb(position),
                        )
                    )


# ---------------------------------------------------------------- passages into vectors


def embed(con, config: Config, batch: int = 32, deadline: float | None = None) -> tuple[int, list[str]]:
    """Fills in the vectors that are missing. Returns how many, and the sources left out because they are local only."""
    piece = config.pieces["embeddings"]
    sources = con.execute("SELECT id, name, api_pieces FROM source ORDER BY id").fetchall()
    allowed = [s for s in sources if goes_to(config, "embeddings", s)]
    held = [s["name"] for s in sources if s not in allowed]
    release = Release(config, "embeddings", allowed) if piece.mode == "api" and allowed else None
    missing = con.execute(
        "SELECT count(*) AS n FROM unit WHERE source_id = ANY(%s) AND model IS DISTINCT FROM %s",
        ([s["id"] for s in allowed], piece.id),
    ).fetchone()["n"]
    if missing > 20_000:  # a graph index is much faster to build at the end than row by row
        con.execute("DROP INDEX IF EXISTS unit_meaning")
    done = 0
    while rows := con.execute(
        "SELECT id, title, text FROM unit WHERE source_id = ANY(%s) AND model IS DISTINCT FROM %s"
        " ORDER BY end_at DESC, id LIMIT %s",
        ([s["id"] for s in allowed], piece.id, batch * 128),
    ).fetchall():
        for start in range(0, len(rows), batch):
            if deadline and time.monotonic() > deadline:
                return done, held
            part = rows[start : start + batch]
            vectors = embed_documents(config, [(r["title"], r["text"]) for r in part], release)
            with con.cursor() as cur:
                cur.executemany(
                    "UPDATE unit SET model = %s, embedding = %s::halfvec WHERE id = %s",
                    [(piece.id, str(v), r["id"]) for r, v in zip(part, vectors)],
                )
            done += len(part)
            progress(done, max(missing, done), "vectors")
            con.commit()  # stopping halfway keeps what is done
    index_vectors(con, config)
    return done, held


def index_vectors(con, config: Config) -> None:
    piece, size = config.pieces["embeddings"], dimensions(config)
    wanted = f"hnsw ((embedding::halfvec({size})) halfvec_ip_ops) WHERE (model = '{piece.id.replace(chr(39), chr(39) * 2)}'::text)"
    row = con.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'unit_meaning'").fetchone()
    if not row or wanted.split(" WHERE ")[1] not in row["indexdef"] or f"halfvec({size})" not in row["indexdef"]:
        con.execute("DROP INDEX IF EXISTS unit_meaning")
        con.execute(f"CREATE INDEX unit_meaning ON unit USING {wanted}")
    con.commit()


def process(con, config: Config, retry: bool = False, seconds: float | None = None) -> dict:
    """Everything between a new item and finding it. With a time limit it stops and the next round goes on from there."""
    con.commit()  # what was captured is safe before anything that can fail starts
    deadline = time.monotonic() + seconds if seconds else None
    files = extract(con, config, retry, deadline)
    passages = rebuild(con)
    vectors, held = embed(con, config, deadline=deadline and max(deadline, time.monotonic() + 60))
    con.commit()
    if passages > 5000:
        con.execute("ANALYZE passage")
        con.execute("ANALYZE unit")
        con.commit()
    return {"files": files, "passages": passages, "vectors": vectors, "held": held}
