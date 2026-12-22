"""One local server that plays Ollama, an OpenAI-compatible API, Vexa and a calendar host. It records what it receives."""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SAME = {"lodging": "hotel", "inn": "hotel", "pousada": "hotel", "hospedagem": "hotel"}  # enough "meaning" for a test


def vector(text: str, size: int = 768) -> list[float]:
    """Words hashed into a vector: texts that share words, or synonyms above, come out close."""
    v = [0.0] * size
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    for word in re.findall(r"\w+", plain):
        if word not in ("title", "text", "task", "search", "result", "query", "none"):
            v[int(hashlib.md5(SAME.get(word, word).encode()).hexdigest(), 16) % size] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v] if any(v) else [1.0] + [0.0] * (size - 1)


class Fake:
    def __init__(self) -> None:
        self.requests: list[tuple[str, dict, bytes]] = []
        self.meetings: list[dict] = []
        self.transcripts: dict[str, dict] = {}
        self.calendar = b""
        self.failures = 0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def _go(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fake.requests.append((self.path, dict(self.headers), body))
                code, reply, headers = fake.answer(self.path, self.headers, body)
                data = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
                self.send_response(code)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _go

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, path: str, headers, body: bytes):
        ok = lambda reply: (200, reply, {})  # noqa: E731
        if path == "/api/tags":
            return ok({"models": [{"name": "embeddinggemma:latest"}]})
        if path == "/api/embed":
            return ok({"embeddings": [vector(t) for t in json.loads(body)["input"]]})
        if path.startswith("/redirect/"):
            return 307, b"", {"Location": f"{self.url}/stolen"}
        if path.startswith("/v1/"):
            if headers.get("Authorization") != "Bearer test-key":
                return 401, {"error": "bad key"}, {}
            if self.failures:
                self.failures -= 1
                return 429, {"error": "slow down"}, {"Retry-After": "0"}
        if path == "/v1/embeddings":
            data = [{"index": n, "embedding": vector(t)} for n, t in enumerate(json.loads(body)["input"])]
            return ok({"data": data[::-1]})
        if path == "/v1/audio/transcriptions":
            return ok({"text": "x", "segments": [{"text": " the gate code is 5512", "start": 0.0, "end": 2.5}]})
        if path == "/v1/chat/completions":
            return ok({"choices": [{"message": {"content": "INVOICE 9931"}}]})
        if path == "/calendar.ics":
            return ok(self.calendar)
        if path.startswith(("/meetings", "/transcripts")) and headers.get("X-API-Key") != "vexa-key":
            return 401, {"detail": "Invalid API key"}, {}
        if path.startswith("/meetings"):
            offset = int(re.search(r"offset=(\d+)", path)[1])
            return ok({"meetings": self.meetings[offset : offset + 50]})
        if path.startswith("/transcripts/by-id/"):
            return ok(self.transcripts[path.rsplit("/", 1)[1]])
        return 404, {"error": path}, {}

    def sent(self, prefix: str) -> str:
        return "\n".join(b.decode("utf-8", "replace") for p, _, b in self.requests if p.startswith(prefix))
