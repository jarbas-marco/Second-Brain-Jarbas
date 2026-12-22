"""Everything that talks to a model or to the network goes through this file.

Two doors only. `_local` refuses any address that is not this machine. `_api` needs a Release, and a Release only
exists if the owner switched that piece to an API and released every source involved."""

from __future__ import annotations

import base64
import io
import ipaddress
import json
import math
import time
import urllib.error
import urllib.request
import uuid
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

from .config import Config, Piece, Problem, variable

MODELS = "models"
GEMMA = ("title: {title} | text: {text}", "task: search result | query: {query}")  # the format it was trained with
PLAIN = ("{title}: {text}", "{query}")


class Release:
    """Proof that the texts of these sources may go to the API of this piece."""

    def __init__(self, config: Config, piece: str, sources: list[dict]) -> None:
        self.piece = config.pieces[piece]
        if self.piece.mode != "api":
            raise Problem(f"[{piece}] runs locally: nothing may be sent out.")
        if held := [s["name"] for s in sources if piece not in s["api_pieces"]]:
            raise Problem(
                f"{', '.join(held)} is local only. Release it with: sb privacy --allow {held[0]} --piece {piece}"
            )


def goes_to(config: Config, piece: str, source: dict) -> str | None:
    """Where a source's content is processed. None: nowhere, because only a blocked API could do it."""
    settings = config.pieces[piece]
    if settings.mode == "api":
        if piece in source["api_pieces"]:
            return "api"
        return "local" if piece in ("transcription", "ocr") else None
    return None if settings.mode == "off" else "local"


# ---------------------------------------------------------------- the network


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # a redirect could carry private text or a key to another address
        return None


def _send(request: urllib.request.Request, who: str, timeout: float = 300, tries: int = 1, proxy: bool = True) -> bytes:
    handlers = [_NoRedirect] if proxy else [_NoRedirect, urllib.request.ProxyHandler({})]
    opener = urllib.request.build_opener(*handlers)
    for attempt in range(1, tries + 1):
        try:
            with opener.open(request, timeout=timeout) as reply:
                return reply.read()
        except urllib.error.HTTPError as e:
            if (e.code == 429 or e.code >= 500) and attempt < tries:
                wait = e.headers.get("Retry-After", "")
                time.sleep(min(60, int(wait) if wait.isdigit() else 2**attempt))
                continue
            raise Problem(f"{who} answered {e.code}: {e.read(300).decode('utf-8', 'replace').strip()}") from None
        except (OSError, TimeoutError) as e:
            if attempt == tries:
                raise Problem(f"{who} did not answer: {getattr(e, 'reason', e)}") from None
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def _local(url: str, path: str, body: dict, timeout: float = 300) -> dict:
    if not is_loopback(urlsplit(url).hostname or ""):
        raise Problem(f'mode = "local" only talks to this machine, and {url} is not. Use mode = "api".')
    request = urllib.request.Request(
        url.rstrip("/") + path, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    return json.loads(_send(request, f"Ollama at {url}", timeout, proxy=False))


def _api(release: Release, path: str, data: bytes, content_type: str) -> dict:
    piece = release.piece
    headers = {"Content-Type": content_type}
    if piece.key_env:
        headers["Authorization"] = f"Bearer {variable(piece.key_env)}"
    request = urllib.request.Request(piece.base_url.rstrip("/") + path, data, headers)
    return json.loads(_send(request, urlsplit(piece.base_url).netloc, tries=4))


def download(url: str, purpose: str, headers: dict | None = None, timeout: float = 60) -> bytes:
    """Reads from a source the owner added. Sends the address and its key, never archive content."""
    parts = urlsplit(url.replace("webcal://", "https://", 1))
    if parts.scheme != "https" and not is_loopback(parts.hostname or ""):
        raise Problem(f"{purpose}: only https addresses are accepted outside this machine.")
    request = urllib.request.Request(parts.geturl(), headers={"User-Agent": "sb"} | (headers or {}))
    return _send(request, purpose, timeout, tries=3, proxy=not is_loopback(parts.hostname or ""))


def fetch_json(url: str, headers: dict, purpose: str):
    try:
        return json.loads(download(url, purpose, headers))
    except json.JSONDecodeError:
        raise Problem(f"{purpose}: the server did not answer with JSON.") from None


# ---------------------------------------------------------------- meaning


def _templates(piece: Piece) -> tuple[str, str]:
    document, query = GEMMA if "embeddinggemma" in piece.model else PLAIN
    return piece.options.get("document_template", document), piece.options.get("query_template", query)


def embed_documents(config: Config, units: list[tuple[str, str]], release: Release | None) -> list[list[float]]:
    template = _templates(config.pieces["embeddings"])[0]
    return _embed(config, [template.format(title=title or "none", text=text) for title, text in units], release)


def embed_query(config: Config, query: str, release: Release | None) -> list[float]:
    return _embed(config, [_templates(config.pieces["embeddings"])[1].format(query=query)], release)[0]


def dimensions(config: Config) -> int:
    return int(config.pieces["embeddings"].options.get("dimensions", 768))


def _embed(config: Config, texts: list[str], release: Release | None) -> list[list[float]]:
    piece, size = config.pieces["embeddings"], dimensions(config)
    if piece.mode == "local":
        vectors = _local(piece.url, "/api/embed", {"model": piece.model, "input": texts})["embeddings"]
    else:
        if release is None:
            raise Problem("Embeddings run in an API and no source is released for it.")
        body = json.dumps({"model": piece.model, "input": texts}).encode()
        data = _api(release, "/embeddings", body, "application/json")["data"]
        vectors = [d["embedding"] for d in sorted(data, key=lambda d: d["index"])]
    if len(vectors) != len(texts) or any(len(v) != size for v in vectors):
        got = len(vectors[0]) if vectors else 0
        raise Problem(f"{piece.model} returned vectors of {got}, not {size}. Correct dimensions in config.toml.")
    lengths = [math.sqrt(sum(x * x for x in v)) or 1.0 for v in vectors]  # not every server returns unit vectors
    return [[x / n for x in v] for v, n in zip(vectors, lengths)]


# ---------------------------------------------------------------- speech


@cache
def _whisper(path: str, device: str):
    from faster_whisper import WhisperModel  # heavy: only loaded when there is something to hear

    return WhisperModel(path, device=device, compute_type="int8")


def rest() -> None:
    """Gives back the memory of the speech model. A service that waits most of the time should not hold it."""
    _whisper.cache_clear()


def transcribe(config: Config, sound: bytes, name: str, release: Release | None) -> list[dict]:
    """[{"text", "position": {"seconds": [start, end]}}]. Automatic, so it can be wrong."""
    piece = config.pieces["transcription"]
    if release:
        fields = {"model": piece.model, "response_format": piece.options.get("response_format", "verbose_json")}
        data, content_type = _multipart(fields, name, sound)
        reply = _api(release, "/audio/transcriptions", data, content_type)
        parts = reply.get("segments") or [{"text": reply.get("text", ""), "start": None, "end": None}]
        found = [(p["text"], p.get("start"), p.get("end")) for p in parts]
    else:
        folder = config.path(MODELS, f"whisper-{local_speech_model(config)}")
        if not (folder / "model.bin").is_file():
            raise Problem(f"The speech model is not here yet ({folder.name}). Run: sb init")
        language = piece.options.get("language")
        parts, _ = _whisper(str(folder), piece.options.get("device", "cpu")).transcribe(
            io.BytesIO(sound), language=language, vad_filter=True
        )
        found = [(p.text, round(p.start, 1), round(p.end, 1)) for p in parts]
    return [{"text": text.strip(), "position": {"seconds": [a, b]}} for text, a, b in found if text.strip()]


def local_speech_model(config: Config) -> str:
    """Sources that are not released are still transcribed here, even when the piece points to an API."""
    piece = config.pieces["transcription"]
    return piece.model if piece.mode == "local" and piece.model else piece.options.get("local_model", "small")


def _multipart(fields: dict, name: str, content: bytes) -> tuple[bytes, str]:
    mark, safe = uuid.uuid4().hex, "".join(c if c.isalnum() or c in "._-" else "_" for c in name)
    head = "".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields.items())
    head += f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{safe}"\r\nContent-Type: application/octet-stream\r\n\r\n'
    return head.encode() + content + f"\r\n--{mark}--\r\n".encode(), f"multipart/form-data; boundary={mark}"


# ---------------------------------------------------------------- text in images


def read_image(config: Config, picture: bytes, release: Release | None) -> str:
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(picture)) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise Problem(f"unreadable image: {e}") from None
    if release:
        image.thumbnail((2048, 2048))
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=90)
        url = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
        ask = "Copy every piece of text in this image, exactly as written. Answer only with that text, or with nothing."
        return _chat(
            release,
            [
                {
                    "role": "user",
                    "content": [{"type": "text", "text": ask}, {"type": "image_url", "image_url": {"url": url}}],
                }
            ],
        )
    import tesserocr

    folder, languages = config.path(MODELS, "tessdata"), config.pieces["ocr"].options.get("languages", "eng")
    if missing := [x for x in languages.split("+") if not (folder / f"{x}.traineddata").is_file()]:
        raise Problem(f"The reading model for {', '.join(missing)} is not here yet. Run: sb init")
    if min(image.size) < 1000:  # Tesseract expects about 300 dpi
        image = image.resize((image.width * 2, image.height * 2), Image.LANCZOS)
    with tesserocr.PyTessBaseAPI(path=str(folder), lang=languages) as reader:
        reader.SetImage(image)
        return reader.GetUTF8Text().strip()


# ---------------------------------------------------------------- summary, optional


def _chat(release: Release, messages: list[dict]) -> str:
    body = json.dumps({"model": release.piece.model, "messages": messages}).encode()
    return (
        _api(release, "/chat/completions", body, "application/json")["choices"][0]["message"]["content"] or ""
    ).strip()


def summarize(config: Config, instructions: str, text: str, release: Release | None) -> str:
    piece = config.pieces["summary"]
    messages = [{"role": "system", "content": instructions}, {"role": "user", "content": text}]
    if release:
        return _chat(release, messages)
    if not piece.model:
        raise Problem("[summary] needs a model in config.toml, for example qwen3:8b.")
    body = {"model": piece.model, "messages": messages, "stream": False, "think": False}
    return _local(piece.url, "/api/chat", body, 600)["message"]["content"].strip()


def ollama_models(url: str) -> list[str] | None:
    """None when no Ollama answers there."""
    if not is_loopback(urlsplit(url).hostname or ""):
        return None
    try:
        reply = _send(urllib.request.Request(url.rstrip("/") + "/api/tags"), "Ollama", 5, proxy=False)
        return [m["name"].removesuffix(":latest") for m in json.loads(reply)["models"]]
    except (Problem, ValueError, KeyError):
        return None


def save_download(url: str, path: Path, sha256: str) -> None:
    """Model files, during `sb init` only. Checked before they take their final name."""
    import hashlib

    from .config import write_private

    data = download(url, path.name, timeout=300)
    if hashlib.sha256(data).hexdigest() != sha256:
        raise Problem(f"{path.name} arrived different from the expected file. Nothing was installed.")
    write_private(path, data)
