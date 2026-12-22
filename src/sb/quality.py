"""Two measurements: where this model's cut-offs are, and whether the search answers your questions."""

from __future__ import annotations

import json
from pathlib import Path

from psycopg.types.json import Jsonb

from .config import Config, Problem
from .providers import Release, embed_documents, embed_query
from .search import Scope, fold, search

BUILT_IN = Path(__file__).parent / "calibration.json"


def calibrate(con, config: Config) -> dict:
    """Uses a small invented set, so it measures the model without reading, or sending, anything of yours.

    weak: low enough to keep almost every right passage. strong: above almost every question that has no answer."""
    data = json.loads(BUILT_IN.read_text(encoding="utf-8"))
    piece = config.pieces["embeddings"]
    release = Release(config, "embeddings", []) if piece.mode == "api" else None  # no source: the text is invented
    texts = [(p["who"], p["text"]) for p in data["passages"]]
    vectors = []
    for start in range(0, len(texts), 32):
        vectors += embed_documents(config, texts[start : start + 32], release)
    right, empty = [], []
    for q in data["questions"]:
        v = embed_query(config, q["question"], release)
        near = [sum(a * b for a, b in zip(v, w)) for w in vectors]
        if q["answer"] is None:
            empty.append(max(near))
        else:
            right.append(max(n for n, p in zip(near, data["passages"]) if p.get("id") == q["answer"]))
    right.sort()
    empty.sort()
    weak = right[len(right) // 20] - 0.02
    strong = max(empty[-1 - len(empty) // 20] + 0.02, weak)
    detail = {
        "questions": len(right),
        "without_answer": len(empty),
        "passages": len(texts),
        "right": [round(right[0], 3), round(right[len(right) // 2], 3), round(right[-1], 3)],
        "empty": [round(empty[0], 3), round(empty[len(empty) // 2], 3), round(empty[-1], 3)],
        "right_above_strong": sum(r >= strong for r in right),
    }
    con.execute(
        "INSERT INTO calibration (model, strong, weak, detail) VALUES (%s, %s, %s, %s) ON CONFLICT (model) DO UPDATE"
        " SET strong = excluded.strong, weak = excluded.weak, detail = excluded.detail, measured_at = now()",
        (piece.id, strong, weak, Jsonb(detail)),
    )
    con.commit()
    return {"model": piece.id, "strong": strong, "weak": weak} | detail


def _flat(text: str) -> str:
    return " ".join(fold(text).split())  # a PDF breaks lines in the middle of a sentence


def evaluate(con, config: Config, scope: Scope, file: Path) -> dict:
    """[{"question": "...", "expect": "a piece of the answer"}], or "expect": null when there is no answer.

    With an answer: it has to be in the first five results. Without one: the search must not say found."""
    try:
        questions = json.loads(file.read_text(encoding="utf-8"))
        assert all({"question", "expect"} <= q.keys() for q in questions)
    except (OSError, ValueError, AssertionError, AttributeError, TypeError):
        raise Problem(f'{file} must be a list like [{{"question": "...", "expect": "..."}}].') from None
    rows = []
    for q in questions:
        r = search(con, config, scope, q["question"])
        place = None
        if q["expect"] is not None:
            wanted = _flat(q["expect"])
            said = [_flat(" ".join([h["excerpt"], *(c["text"] for c in h.get("context", []))])) for h in r["hits"]]
            place = next((n for n, text in enumerate(said, 1) if wanted in text), None)
        rows.append(
            {
                "question": q["question"],
                "answerable": q["expect"] is not None,
                "state": r["state"],
                "place": place,
                "ok": bool(place) if q["expect"] is not None else r["state"] != "found",
            }
        )
    yes, no = [r for r in rows if r["answerable"]], [r for r in rows if not r["answerable"]]
    return {
        "rows": rows,
        "answerable": len(yes),
        "answered": sum(r["ok"] for r in yes),
        "first_place": sum(r["place"] == 1 for r in yes),
        "without_answer": len(no),
        "refused": sum(r["ok"] for r in no),
    }
