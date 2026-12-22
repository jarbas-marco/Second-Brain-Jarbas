"""Calendars as .ics, from a file or from the private address that calendar services offer."""

from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import icalendar

from .. import originals, registry
from ..config import Config, Problem, source_secret
from ..providers import download
from ..registry import Counts, Item


def sync(con, config: Config, source: dict) -> Counts:
    c = source["config"]
    if c.get("path"):
        path = Path(c["path"])
        if not path.is_file():
            raise Problem(f"{source['name']}: {path} is not there.")
        data, name = path.read_bytes(), path.name
    else:
        data, name = download(source_secret(source["name"], c), purpose=source["name"]), "calendar.ics"
    try:
        calendars = icalendar.Calendar.from_ical(data, multiple=True)
    except ValueError as e:
        raise Problem(f"{source['name']}: this is not a valid .ics calendar: {e}") from None
    if not calendars:
        raise Problem(f"{source['name']}: this is not a valid .ics calendar.")
    sha256 = originals.store(con, config, data, name)
    total = Counts()
    for calendar in calendars:
        title = registry.clean(str(calendar.get("X-WR-CALNAME") or source["name"]))
        if box := registry.container(con, source, title, title, "documents"):
            zone = c.get("timezone") or str(calendar.get("X-WR-TIMEZONE") or config.timezone)
            items = [i for e in calendar.walk("VEVENT") if (i := _item(e, sha256, zone, config.timezone))]
            total += registry.record(con, config, box, items)
    originals.drop_if_unused(con, config, sha256)  # an empty calendar
    return total


def _moment(value: date | datetime, zone: str) -> tuple[datetime, str]:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=ZoneInfo(zone)), zone
        return value, getattr(value.tzinfo, "key", None) or zone
    return datetime.combine(value, time(), ZoneInfo(zone)), zone


def _address(value) -> registry.Who | None:
    address = str(value).removeprefix("mailto:").removeprefix("MAILTO:")
    return registry.email_id(address, str(value.params.get("CN", ""))) if "@" in address else None


def _item(event, sha256: str, zone: str, fallback: str) -> Item | None:
    if not (start := event.get("DTSTART")):
        return None
    try:
        ZoneInfo(zone)
    except Exception:  # calendars carry invented zone names
        zone = fallback
    at, tz = _moment(start.dt, zone)
    uid = str(event.get("UID") or f"{event.get('SUMMARY')}|{at.isoformat()}")
    recurrence = event.get("RECURRENCE-ID")
    key = uid + (f"|{recurrence.dt.isoformat()}" if recurrence else "")
    cancelled = str(event.get("STATUS", "")).upper() == "CANCELLED"
    title = registry.clean(str(event.get("SUMMARY", ""))) or "(no title)"
    lines = [
        f"{'Cancelled' if cancelled else 'Starts'}: {at:%A, %d %B %Y}"
        + (f" {at:%H:%M}" if isinstance(start.dt, datetime) else ", all day")
    ]
    if end := event.get("DTEND"):
        lines.append(f"Ends: {_moment(end.dt, zone)[0]:%A, %d %B %Y %H:%M}")
    if rule := event.get("RRULE"):
        lines.append(f"Repeats: {rule.to_ical().decode()}")
    lines += [
        f"{label}: {registry.clean(str(event[k]))}"
        for k, label in (("LOCATION", "Where"), ("DESCRIPTION", "Notes"))
        if event.get(k)
    ]
    attendees = event.get("ATTENDEE", [])
    attendees = attendees if isinstance(attendees, list) else [attendees]
    people = [(w, "attendee") for a in attendees if (w := _address(a))]
    if people:
        lines.append("With: " + ", ".join(w.name for w, _ in people))
    organizer = event.get("ORGANIZER")
    return Item(
        key=key,
        kind="calendar",
        at=at,
        tz=tz,
        sha256=sha256,
        position={"uid": key},
        title=title,
        body="\n".join(lines),
        author=_address(organizer) if organizer else None,
        people=people,
        note="cancelled" if cancelled else None,
    )
