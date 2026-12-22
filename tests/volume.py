"""How long does it take with 300,000 messages?   uv run python tests/volume.py [messages]

Everything is synthetic, in a container of its own that is removed at the end. The messages are built from a word list
and the vectors are clusters of random numbers served by a local fake, so this measures the database and the search,
not the embedding model. The speed of the real model depends on your machine: `sb process` shows it."""

import datetime
import json
import random
import shutil
import statistics
import sys
import tempfile
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import conftest  # noqa: E402
import numpy as np  # noqa: E402  comes with faster-whisper
from conftest import Box  # noqa: E402
from fakes import Fake  # noqa: E402

from sb import process  # noqa: E402
from sb import search as s  # noqa: E402
from sb.sources import whatsapp_export  # noqa: E402

TOTAL = int(sys.argv[1]) if len(sys.argv) > 1 else 300_000
CHATS = 60
rng, words = np.random.default_rng(7), []
random.seed(7)
for _ in range(20_000):
    words.append("".join(random.choice("bcdfglmnprstv") + random.choice("aeiou") for _ in range(random.randint(2, 4))))
centres = rng.normal(size=(2000, 768)).astype("float32")


def sentence() -> str:
    return " ".join(words[min(int(random.paretovariate(0.6)) + 5, 19_999)] for _ in range(random.randint(3, 18)))


def vector(text: str) -> list[float]:
    seed = zlib.crc32(text.encode())
    v = centres[seed % 2000] + np.random.default_rng(seed).normal(scale=0.6, size=768)
    return np.round(v, 4).tolist()


class Vectors(Fake):
    def answer(self, path, headers, body):
        self.requests.clear()
        if path == "/api/embed":
            return 200, {"embeddings": [vector(t) for t in json.loads(body)["input"]]}, {}
        return super().answer(path, headers, body)


def timed(label: str, work):
    start = time.perf_counter()
    result = work()
    print(f"{label}: {time.perf_counter() - start:.1f} s", flush=True)
    return result


def main() -> None:
    stack = getattr(conftest.stack, "__wrapped__", None) or conftest.stack.__pytest_wrapped__.obj  # outside pytest

    class Factory:
        def mktemp(self, name):
            return Path(tempfile.mkdtemp(prefix="sbaberto-volume-"))

    running = stack(Factory())
    values = next(running)
    home = Path(tempfile.mkdtemp(prefix="sbaberto-volume-"))
    try:
        box = Box(home, values, Vectors())
        files = []
        for c in range(CHATS):
            at, lines = datetime.datetime(2020, 1, 1, 8) + datetime.timedelta(hours=c), []
            for _ in range(TOTAL // CHATS):
                at += datetime.timedelta(minutes=random.choice((1, 1, 2, 3, 5, 45, 600)))
                lines.append(f"{at:%d/%m/%Y %H:%M} - {random.choice(('Ana', 'Rui', 'Leo', 'Mia'))}: {sentence()}")
            path = home / f"WhatsApp Chat with chat {c}.txt"
            path.write_text("\n".join(lines) + "\n")
            files.append(path)

        def read():
            for n, path in enumerate(files):
                whatsapp_export.add(box.con, box.config, box.source(f"source-{n % 6}"), path, order="dmy")
                box.con.commit()

        timed(f"import of {TOTAL:,} messages", read)
        timed("importing the same files again", read)
        timed("passages and word index", lambda: process.rebuild(box.con))
        count = box.one("SELECT count(*) FROM unit")
        timed(f"storing {count:,} vectors and building their index", lambda: process.embed(box.con, box.config, 128))
        for table in ("passage", "unit"):
            box.con.execute(f"ANALYZE {table}")
        box.con.commit()
        print(
            "database:",
            box.one("SELECT pg_size_pretty(pg_database_size(current_database()))"),
            "· passages:",
            f"{box.one('SELECT count(*) FROM passage'):,}",
        )

        owner = s.owner(box.con)
        questions = [sentence() for _ in range(60)]
        for label, options in (
            ("everything", {}),
            ("one source of six", {"source": "source-3"}),
            ("one month", {"since": "2020-03-01", "until": "2020-03-31"}),
        ):
            times = []
            for q in questions:
                start = time.perf_counter()
                s.search(box.con, box.config, owner, q, **options)
                times.append(time.perf_counter() - start)
                box.con.rollback()
            times = sorted(times[10:])
            print(
                f"search in {label}: median {statistics.median(times) * 1000:.0f} ms, 95% under {times[int(len(times) * 0.95)] * 1000:.0f} ms"
            )

        hits = 0
        for q in questions[:30]:
            v = str(vector(f"task: search result | query: {q}"))
            near = s._by_meaning(box.con, box.config, v, "source_id = ANY(%(sources)s)", {"sources": owner.ids})[:10]
            real = [
                r["passage_id"]
                for r in box.con.execute(
                    "SELECT passage_id FROM unit ORDER BY (embedding::halfvec(768) <#> %s::halfvec(768)) + 0 LIMIT 100",
                    (v,),
                )
            ]
            hits += len(set(near) & set(list(dict.fromkeys(real))[:10]))
            box.con.rollback()
        print(f"the vector index finds {hits / 300:.0%} of the ten nearest passages")
        new = files[0].read_text() + "01/01/2030 10:00 - Ana: one more message about the harbour\n"
        files[0].write_text(new)

        def one_more():
            whatsapp_export.add(box.con, box.config, box.source("source-0"), files[0], order="dmy")
            box.con.commit()
            process.process(box.con, box.config)

        timed("one more message, from export to searchable", one_more)
        assert s.search(box.con, box.config, owner, "message about the harbour")["state"] == "found"
        box.con.close()
    finally:
        for _ in running:
            pass
        shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    main()
