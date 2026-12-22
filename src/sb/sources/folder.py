"""Folders the owner keeps: recordings, or documents and pictures. Files are read, never moved or changed."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import originals, registry
from ..config import Config, Problem
from ..process import piece_for
from ..registry import Asset, Counts, Item

STAMP = re.compile(
    r"(?<!\d)(20\d\d)[-_. ]?([01]\d)[-_. ]?([0-3]\d)(?:[-_. T]*([0-2]\d)[-_.:h ]?([0-5]\d)(?:[-_.: ]?([0-5]\d))?)?(?!\d)"
)
WANTED = {"audio": {"transcription"}, "files": {"ocr", "pdf", "text"}}


def when(path: Path, zone: ZoneInfo) -> tuple[datetime, str]:
    """Recorders write the date in the file name, which survives copies better than the file's own date."""
    if m := STAMP.search(path.stem):
        try:
            return datetime(*(int(g or 0) for g in m.groups()), tzinfo=zone), "date taken from the file name"
        except ValueError:
            pass
    return datetime.fromtimestamp(path.stat().st_mtime, zone), "date taken from the file itself"


def sync(con, config: Config, source: dict) -> Counts:
    root = Path(source["config"]["path"])
    if not root.is_dir():
        raise Problem(f"{source['name']}: the folder {root} is not there.")
    box = registry.container(con, source, "folder", root.name, "documents")
    if not box:
        return Counts()
    tz = source["config"].get("timezone") or config.timezone
    seen, items = dict(box["cursor"]), []
    for path in sorted(p for p in root.rglob("*") if p.is_file() and not p.name.startswith(".")):
        name = path.relative_to(root).as_posix()
        if piece_for(name) not in WANTED[source["kind"]]:
            continue
        stat = path.stat()
        if seen.get(name) == [stat.st_size, stat.st_mtime_ns]:
            continue
        sha256 = originals.store(con, config, path, path.name)
        at, basis = when(path, ZoneInfo(tz))
        items.append(
            Item(
                key=name,
                kind=source["kind"].removesuffix("s"),
                at=at,
                tz=tz,
                sha256=sha256,
                position={"file": name},
                title=name,
                assets=[Asset(path.name)],
                version=sha256,
                meta={"date": basis},
            )
        )
        seen[name] = [stat.st_size, stat.st_mtime_ns]
    counts = registry.record(con, config, box, items)
    registry.save_cursor(con, box["id"], seen)
    return counts
