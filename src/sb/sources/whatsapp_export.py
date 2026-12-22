"""The export WhatsApp itself offers: a .txt, or a .zip with media. iPhone and Android, in pt, en, es and zh."""

from __future__ import annotations

import hashlib
import re
import unicodedata
import zipfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import originals, registry
from ..config import Config, Problem
from ..registry import Asset, Counts, Item

INVISIBLE = dict.fromkeys(map(ord, "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\ufeff"))
_DATE = r"(\d{1,4})[./年-](\d{1,2})[./月-](\d{1,4})日?"
_ZH = r"(?:(凌晨|早上|清晨|上午|中午|下午|傍晚|晚上)\s?)?"
_TIME = _ZH + r"(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s*([ap])\.?\s?m\.?)?"
IPHONE = re.compile(rf"\[{_DATE},?\s+{_TIME}\]\s?(.*)", re.I)
ANDROID = re.compile(rf"{_DATE},?\s+{_TIME}\s+[-–]\s(.*)", re.I)
AUTHOR = re.compile(r"([^:：\n]{1,100})[:：](?: ?(.*)|$)", re.S)
MEDIA_OMITTED = re.compile(
    r"<(m[íi]dia oculta|media omitted|multimedia omitido|(?:省略|忽略)?(?:多?媒体文件|多媒体)(?:已)?(?:省略|忽略)?)>"
    r"|(imagem|v[íi]deo|[áa]udio|figurinha|gif|documento|cart[ãa]o d[eo] contato|nota de v[íi]deo"
    r"|image|video|audio|sticker|document|contact card|video note|imagen)"
    r" (ocultad[oa]|omitid[oa]|omitted)"
    r"|(?:图像|图片|视频|音频|语音|贴图|文档|GIF|联系人卡片)(?:已)?(?:省略|忽略)",
    re.I,
)
ATTACHED = re.compile(
    r"<[^:：<>\n]{1,20}[:：] ?([^<>\n]+\.\w{2,5})>"  # iPhone: <attached: 00000012-AUDIO-….opus>
    r"|([^\n<>:]+\.\w{2,5}) [(（][^()（）\n]{2,30}[)）]",
    re.I,
)  # Android: PTT-….opus (file attached)
EDITED = re.compile(
    r"\s*<(?:this message was edited|mensagem editada|esta mensagem foi editada"
    r"|se editó este mensaje\.?|此消息已编辑|这条消息已(?:经过)?编辑)>\s*$",
    re.I,
)
DELETED = re.compile(
    r"(?:this message was deleted|you deleted this message|(?:esta )?mensagem (?:foi )?apagada"
    r"|você apagou (?:esta|essa) mensagem|se eliminó este mensaje|eliminaste este mensaje"
    r"|(?:此|这条)消息已(?:被)?删除|[您你](?:已)?删除了?(?:此|这条)消息)\.?",
    re.I,
)
# On an iPhone, what WhatsApp itself says is signed with a name and starts with an invisible mark. Photos do too.
MARKED = re.compile(r"[^\]]*\][^:：]{1,101}[:：] ?\u200e")
ENCRYPTED = re.compile(
    r"end-to-end encrypted|criptografia de ponta a ponta|cifrad[oa]s de extremo a extremo|端到端加密", re.I
)
ORDERS = {"dmy": (2, 1, 0), "mdy": (2, 0, 1), "ymd": (0, 1, 2)}  # where year, month and day are
CHAT_NAME = re.compile(
    r"^(?:conversa do whatsapp|whatsapp chat|chat de whatsapp)(?: com| with| con| -)\s+"
    r"|^与\s?|\s?的\s?whatsapp\s?聊天(?:记录)?$",
    re.I,
)


def read_export(path: Path) -> tuple[str, list[str]]:
    """The conversation text and the names of the files that came with it."""
    if not zipfile.is_zipfile(path):
        data, members = path.read_bytes(), []
    else:
        with zipfile.ZipFile(path) as z:
            members = [i.filename for i in z.infolist() if not i.is_dir()]
            texts = [m for m in members if m.lower().endswith(".txt")]
            chats = [m for m in texts if re.search(r"(^|/)(_chat|.*whatsapp.*)\.txt$", m, re.I)] or texts
            if len(chats) != 1:
                raise Problem(f"Expected one conversation inside {path.name}, found {len(chats)} text files.")
            data = z.read(chats[0])
    try:
        return data.decode("utf-8-sig"), members
    except UnicodeDecodeError:
        raise Problem(f"{path.name} does not look like a WhatsApp export (.txt or .zip).") from None


def chat_name(filename: str) -> str:
    name = re.sub(r"\s?\(\d+\)$", "", unicodedata.normalize("NFC", Path(filename).stem))
    for _ in range(2):  # Chinese wraps the name on both sides
        name = CHAT_NAME.sub("", name)
    return name.strip() or "Chat"


def make_date(c: tuple, order: str) -> datetime | None:
    year, month, day = (int(c[i]) for i in ORDERS[order])
    period, hour, half = c[3], int(c[4]), (c[7] or "").lower()
    if period in ("下午", "傍晚", "晚上") or (period == "中午" and hour < 11):
        half = "p"
    elif period and period != "中午":
        half = "a"
    if half and hour <= 12:
        hour = hour % 12 + (12 if half == "p" else 0)
    try:
        return datetime(year + 2000 if year < 100 else year, month, day, hour, int(c[5]), int(c[6] or 0))
    except ValueError:
        return None


def guess_order(headers: list[tuple]) -> str:
    """Day first or month first? The right reading is the one where time does not run backwards."""
    if sum(len(c[0]) == 4 for c in headers) > len(headers) / 2:
        candidates = ("ymd",)
    else:
        candidates = ("dmy", "mdy")
    scores = {}
    for order in candidates:
        dates = [make_date(c, order) for c in headers]
        valid = [d for d in dates if d]
        if valid:
            backwards = dates.count(None) + sum(b < a for a, b in zip(valid, valid[1:]))
            scores[order] = backwards, (max(valid) - min(valid)).days
    if not scores:
        raise Problem("The dates in this file make no sense in any format I know.")
    best, *rest = sorted(scores, key=scores.get)
    if rest and scores[best] == scores[rest[0]]:  # better to stop than to store wrong dates
        raise Problem(
            "This file does not show whether the day or the month comes first."
            " Repeat with --date-order dmy (31/12) or --date-order mdy (12/31)."
        )
    return best


def parse(text: str, order: str | None = None) -> tuple[list[dict], str]:
    lines = text.replace("\r\n", "\n").split("\n")
    pattern = next((p for line in lines for p in (IPHONE, ANDROID) if p.match(line.translate(INVISIBLE))), None)
    if not pattern:
        raise Problem("No message recognised. Is this the file exported by WhatsApp itself?")
    headers = {n: m.groups() for n, line in enumerate(lines, 1) if (m := pattern.match(line.translate(INVISIBLE)))}
    order = order or guess_order(list(headers.values()))
    messages, previous = [], None
    for n, line in enumerate(lines, 1):
        at = make_date(headers[n], order) if n in headers else None
        if at:
            odd = previous and at < previous - timedelta(days=1)
            messages.append(
                {
                    "at": at,
                    "line": n,
                    "raw": headers[n][8],
                    "marked": bool(MARKED.match(line)),
                    "note": "date out of order: may be text pasted inside another message" if odd else None,
                }
            )
            previous = at
        elif messages:  # a message with more than one line
            messages[-1]["raw"] += "\n" + line.translate(INVISIBLE)
    for m in messages:
        raw = m.pop("raw").strip()
        a = AUTHOR.match(raw)
        if a and not re.search(r'["“”]', a[1]):
            m["author"], m["text"] = a[1].lstrip("~ \u202f\u00a0").strip(), (a[2] or "").strip()
        else:  # "Ana added Rafael", the encryption notice...
            m["author"], m["text"] = None, raw
        m["deleted"] = bool(m["author"] and DELETED.fullmatch(m["text"]))
        m["text"], edits = EDITED.subn("", m["text"])
        m["edited"] = bool(edits)
        m["files"] = [(x[1] or x[2]).strip() for x in ATTACHED.finditer(m["text"])] if m["author"] else []
        kept = [line for line in ATTACHED.sub("", m["text"]).split("\n") if not MEDIA_OMITTED.fullmatch(line.strip())]
        m["media"] = bool(m["files"]) or len(kept) < m["text"].count("\n") + 1
        m["text"] = "\n".join(kept).strip()
    _unsign_notices(messages)
    return messages, order


def _unsign_notices(messages: list[dict]) -> None:
    """Nobody said "Messages are end-to-end encrypted" or "Ana added Rafael", but the iPhone signs them with the name
    of the group, or of Ana. The name in the first notice is the group's, unless that name also talks."""
    group = {m["author"] for m in messages if m["marked"] and ENCRYPTED.search(m["text"])}
    group -= {m["author"] for m in messages if not m["marked"] or m["media"] or m["deleted"]}
    for m in messages:
        if m.pop("marked") and (name := m["author"]):
            if name in group or ENCRYPTED.search(m["text"]) or m["text"].startswith(name):
                m["author"] = None


def add(
    con,
    config: Config,
    source: dict,
    path: Path,
    name: str | None = None,
    order: str | None = None,
    timezone: str | None = None,
) -> tuple[Counts, dict]:
    text, members = read_export(path)
    messages, order = parse(text, order)
    name = name or chat_name(path.name)
    box = registry.container(con, source, name, name, "conversation")
    if not box:
        raise registry.Forgotten(f'You asked to forget "{name}". To bring it back, import it with another --name.')
    sha256 = originals.store(con, config, path, path.name)
    tz = timezone or config.timezone
    by_name = {m.rsplit("/", 1)[-1]: m for m in members}

    seen, items = Counter(), []
    for m in messages:
        # An export has no message ids. Time, author and text identify a message, and the counter keeps
        # two "ok" in the same minute as two messages. Media only leaves a mark, so the same chat exported
        # with and without media gives the same keys.
        base = (name, m["at"].isoformat(), m["author"] or "", "(media)" + m["text"] if m["media"] else m["text"])
        seen[base] += 1
        key = hashlib.sha256("\x1f".join((*base, str(seen[base]))).encode()).hexdigest()
        kind = "system" if not m["author"] else "media" if m["media"] else "message"
        items.append(
            Item(
                key=key,
                kind=kind,
                at=m["at"].replace(tzinfo=ZoneInfo(tz)),
                tz=tz,
                sha256=sha256,
                position={"line": m["line"]},
                author=registry.named(source["name"], m["author"]) if m["author"] else None,
                body=m["text"],
                deleted=m["deleted"],
                note=m["note"],
                meta={"edited": True} if m["edited"] else {},
                assets=[Asset(f, by_name[f]) for f in m["files"] if f in by_name],
            )
        )
    _follow_changes(con, box, items)
    counts = registry.record(con, config, box, items)
    registry.save_cursor(con, box["id"], {"exports": sorted({*box["cursor"].get("exports", []), sha256})})
    lost = sum(m["media"] and not any(f in by_name for f in m["files"]) for m in messages)
    return counts, {
        "name": name,
        "first": messages[0]["at"],
        "last": messages[-1]["at"],
        "order": order,
        "without_media": lost,
        "out_of_order": sum(bool(m["note"]) for m in messages),
    }


def _follow_changes(con, box: dict, items: list[Item]) -> None:
    """An edited or deleted message comes back in the next export with other text, so with another key.
    It takes the key of the old one only when there is no doubt: same minute, same author, a single candidate
    that is not in the new file."""
    changed = [i for i in items if i.deleted or i.meta.get("edited")]
    if not changed:
        return
    present = {i.key for i in items}
    for item in changed:
        if con.execute("SELECT 1 FROM item WHERE container_id = %s AND key = %s", (box["id"], item.key)).fetchone():
            continue
        candidates = [
            r["key"]
            for r in con.execute(
                "SELECT i.key FROM item i JOIN event e ON e.id = i.event_id JOIN identity a ON a.id = e.author_id"
                " WHERE i.container_id = %s AND e.occurred_at = %s AND a.value = %s AND a.kind = %s",
                (box["id"], item.at, item.author.value, item.author.kind),
            )
            if r["key"] not in present
        ]
        if len(candidates) == 1:
            item.key = candidates[0]
            present.add(item.key)
