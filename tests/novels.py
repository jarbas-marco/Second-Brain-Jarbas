"""Puts two novels among your contacts, to see whether the search gets lost.

    uv run python tests/novels.py
    uv run sb add whatsapp tests/books --source novels
    uv run sb eval demo/questions.json
    uv run sb forget novels --yes

The texts are in the public domain and come from Project Gutenberg."""

import datetime
import pathlib
import re
import urllib.request

FOLDER = pathlib.Path(__file__).resolve().parent / "books"
BOOKS = {"Jane Austen": ("Pride and Prejudice", 1342), "Bram Stoker": ("Dracula", 345)}

if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=True)
    for author, (title, number) in BOOKS.items():
        with urllib.request.urlopen(f"https://www.gutenberg.org/cache/epub/{number}/pg{number}.txt", timeout=60) as r:
            text = r.read().decode("utf-8-sig")
        start = text.index("***", text.index("*** START") + 5) + 3
        paragraphs = [
            re.sub(r"\s+", " ", p).strip() for p in re.split(r"\r?\n\r?\n", text[start : text.index("*** END")])
        ]
        at, lines = datetime.datetime(2025, 1, 1, 8), []
        for p in filter(None, paragraphs):
            lines.append(f"{at:%d/%m/%Y %H:%M} - {author}: {p}")
            at += datetime.timedelta(minutes=7)
        target = FOLDER / f"WhatsApp Chat with {title}.txt"
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"{target.name}: {len(lines)} messages")
