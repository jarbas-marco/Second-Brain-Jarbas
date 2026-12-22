"""Meeting transcripts from a Vexa server (https://docs.vexa.ai/api/meetings.md), over its own API."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from .. import originals, registry
from ..config import Config, Problem, source_secret
from ..providers import fetch_json
from ..registry import Counts, Item

PAGE = 50
SETTLE = timedelta(days=2)  # transcripts can still be corrected shortly after the call


def sync(con, config: Config, source: dict) -> Counts:
    c = source["config"]
    headers = {"X-API-Key": source_secret(source["name"], c)}
    total, offset = Counts(), 0
    while True:
        page = fetch_json(
            f"{c['url']}/meetings?limit={PAGE}&offset={offset}&exclude_planned=true", headers, source["name"]
        )
        meetings = page.get("meetings") if isinstance(page, dict) else page
        if meetings is None:
            raise Problem(f"{source['name']}: the answer of /meetings is not what the Vexa documentation describes.")
        for meeting in meetings:
            if meeting.get("status") == "completed" and _wanted(con, source, meeting):
                data = fetch_json(f"{c['url']}/transcripts/by-id/{meeting['id']}", headers, source["name"])
                total += add_transcript(con, config, source, meeting | data)
                con.commit()
        if len(meetings) < PAGE:
            return total
        offset += PAGE


def _wanted(con, source: dict, meeting: dict) -> bool:
    row = con.execute(
        "SELECT cursor FROM container WHERE source_id = %s AND key = %s", (source["id"], str(meeting["id"]))
    ).fetchone()
    end = _time(meeting.get("end_time"))
    return (
        not row
        or row["cursor"].get("end_time") != meeting.get("end_time")
        or bool(end and datetime.now(UTC) - end < SETTLE)
    )


def _time(value: str | None) -> datetime | None:
    if not value:
        return None
    at = datetime.fromisoformat(value)
    return at if at.tzinfo else at.replace(tzinfo=UTC)  # the API answers in UTC, not always with the suffix


def add_transcript(con, config: Config, source: dict, meeting: dict) -> Counts:
    data = json.dumps(meeting, ensure_ascii=False, sort_keys=True, indent=1).encode()
    title = registry.clean(
        str(
            meeting.get("title")
            or (meeting.get("data") or {}).get("title")
            or f"{meeting.get('platform', 'meeting')} {meeting.get('native_meeting_id', '')}"
        )
    )
    box = registry.container(con, source, str(meeting["id"]), title, "conversation")
    if not box:
        return Counts()
    sha256 = originals.store(con, config, data, f"vexa meeting {meeting['id']}.json")
    tz, begin = source["config"].get("timezone") or config.timezone, _time(meeting.get("start_time"))
    items = []
    for n, s in enumerate(meeting.get("segments", [])):
        text = str(s.get("text", "")).strip()
        at = _time(s.get("absolute_start_time")) or (begin and begin + timedelta(seconds=s.get("start") or 0))
        if not text or not at or s.get("completed") is False:
            continue
        speaker = registry.clean(s.get("speaker") or "")
        key = str(s.get("segment_id") or f"{s.get('start')}:{n}")
        items.append(
            Item(
                key=key,
                kind="speech",
                at=at,
                tz=tz,
                sha256=sha256,
                body=text,
                author=registry.named(source["name"], speaker) if speaker else None,
                position={"segment": key, "seconds": [s.get("start"), s.get("end")]},
                note="automatic transcript: names and numbers may be wrong",
            )
        )
    counts = registry.record(con, config, box, items)
    originals.drop_if_unused(con, config, sha256)  # a call where nobody spoke
    registry.save_cursor(con, box["id"], {"end_time": meeting.get("end_time")})
    return counts
