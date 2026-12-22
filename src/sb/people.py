"""Who is who. Equal e-mail or equal phone joins by itself; a similar name is only a suggestion for the owner."""

from __future__ import annotations

from collections import defaultdict

from .config import Config, Problem
from .search import NOTICE, Scope, _lines, fold, when

SEEN = """
SELECT i.id, i.person_id, i.kind, i.value, i.name, p.name AS person, s.name AS source, count(*) AS events,
       min(e.occurred_at) AS first, max(e.occurred_at) AS last
FROM (SELECT author_id AS identity_id, id AS event_id FROM event WHERE author_id IS NOT NULL AND source_id = ANY(%(ids)s)
      UNION SELECT x.identity_id, x.event_id FROM event_person x JOIN event y ON y.id = x.event_id
      WHERE y.source_id = ANY(%(ids)s)) l
JOIN item t ON t.event_id = l.event_id JOIN event e ON e.id = l.event_id JOIN source s ON s.id = e.source_id
JOIN identity i ON i.id = l.identity_id JOIN person p ON p.id = i.person_id
WHERE NOT e.deleted {extra}
GROUP BY i.id, p.name, s.name ORDER BY i.id
"""


def person(con, config: Config, scope: Scope, name: str, limit: int = 10) -> dict:
    """Finds a person by name, e-mail or number and shows where they appear and what they last wrote."""
    wanted = fold(name.strip())
    digits = "".join(c for c in name if c.isdigit())
    if not wanted:
        raise Problem("Say who you are looking for.")
    rows = con.execute(SEEN.format(extra=""), {"ids": scope.ids}).fetchall()
    people = defaultdict(list)
    for r in rows:
        people[r["person_id"]].append(r)

    def matches(r: dict) -> bool:
        shown = r["value"].partition(":")[2] if r["kind"] == "name" else r["value"]
        return wanted in fold(r["name"]) or wanted in fold(shown) or (len(digits) >= 6 and digits in r["value"])

    found = {i: rs for i, rs in people.items() if any(matches(r) for r in rs)}
    exact = {i: rs for i, rs in found.items() if any(fold(r["name"]) == wanted for r in rs)}
    if len(exact) == 1 and len(found) > 1:
        others = [rs[0]["person"] for i, rs in found.items() if i not in exact]
        found = exact
    else:
        others = []
    if len(found) != 1:
        return {
            "state": "not_found" if not found else "maybe",
            "matches": [
                {"person_id": i, "name": rs[0]["person"], "identities": sorted({_shown(r) for r in rs})}
                for i, rs in found.items()
            ],
            "notice": NOTICE,
        }
    ((person_id, rs),) = found.items()
    ids = list({r["id"] for r in rs})
    latest = con.execute(
        "SELECT * FROM current_event WHERE author_id = ANY(%s) AND source_id = ANY(%s) AND NOT deleted"
        " ORDER BY occurred_at DESC, id DESC LIMIT %s",
        (ids, scope.ids, max(1, min(limit, 100))),
    ).fetchall()
    return {
        "state": "found",
        "person_id": person_id,
        "name": rs[0]["person"],
        "identities": sorted({_shown(r) for r in rs}),
        "appears_in": [
            {
                "source": r["source"],
                "as": r["name"],
                "events": r["events"],
                "first": when(r | {"occurred_at": r["first"], "occurred_tz": config.timezone}),
                "last": when(r | {"occurred_at": r["last"], "occurred_tz": config.timezone}),
            }
            for r in rs
        ],
        "latest": _lines(con, latest[::-1]),
        "similar_names": others,
        "notice": NOTICE,
    }


def _shown(r: dict) -> str:
    return {"email": r["value"], "phone": "+" + r["value"]}.get(r["kind"], f"{r['name']} (name in {r['source']})")


def suggestions(con, scope: Scope) -> list[tuple[dict, dict]]:
    """Pairs that may be the same person: one name contains all the words of the other, and they come from different places."""
    people = {}
    for r in con.execute(SEEN.format(extra=""), {"ids": scope.ids}):
        p = people.setdefault(
            r["person_id"], {"id": r["person_id"], "name": r["person"], "names": set(), "sources": set(), "as": set()}
        )
        p["names"].add(frozenset(fold(r["name"]).replace("@", " ").split()))
        p["sources"].add(r["source"])
        p["as"].add(_shown(r))
    by_word = defaultdict(set)
    for p in people.values():
        for words in p["names"]:
            for w in words:
                by_word[w].add(p["id"])
    pairs = []
    for a in people.values():
        near = {i for words in a["names"] for w in words for i in by_word[w] if len(by_word[w]) < 50}
        for i in sorted(near):
            b = people[i]
            if a["id"] < b["id"] and any(x <= y or y <= x for x in a["names"] for y in b["names"] if x and y):
                pairs.append((a, b))
    return pairs


def link(con, keep: int, other: int) -> str:
    rows = {r["id"]: r["name"] for r in con.execute("SELECT id, name FROM person WHERE id = ANY(%s)", ([keep, other],))}
    if keep == other or len(rows) != 2:
        raise Problem("Give the numbers of two different people. See them with: sb person --suggest")
    con.execute("UPDATE identity SET person_id = %s WHERE person_id = %s", (keep, other))
    con.execute("DELETE FROM person WHERE id = %s", (other,))
    con.commit()
    return rows[keep]


def unlink(con, value: str) -> str:
    """Takes one e-mail, number or name out of a person and makes it a person of its own again."""
    rows = con.execute(
        "SELECT * FROM identity WHERE value = %s OR name = %s", (value.lower().removeprefix("+"), value)
    ).fetchall()
    if len(rows) != 1:
        raise Problem(f"{len(rows)} identities match {value}. Use the exact e-mail, number or name.")
    new = con.execute("INSERT INTO person (name) VALUES (%s) RETURNING id", (rows[0]["name"],)).fetchone()["id"]
    con.execute("UPDATE identity SET person_id = %s WHERE id = %s", (new, rows[0]["id"]))
    con.commit()
    return rows[0]["name"]
