import os
import shutil
import subprocess

import pytest
from conftest import connections

from sb.config import REPO, Problem
from sb.providers import Release, _local, download, is_loopback

API = """
[embeddings]
mode = "api"
base_url = "{url}/v1"
model = "far-model"
dimensions = 768
key_env = "TEST_KEY"
[transcription]
mode = "api"
base_url = "{url}/v1"
model = "far-ears"
key_env = "TEST_KEY"
[ocr]
mode = "api"
base_url = "{url}/v1"
model = "far-eyes"
key_env = "TEST_KEY"
"""


@pytest.fixture
def remote(box, monkeypatch):
    """Every piece points to an API. The API is a local fake, so the test can read what it received."""
    monkeypatch.setenv("TEST_KEY", "test-key")
    box.settings(API.format(url=box.fake.url))
    box.calibrate(0.6, 0.3)
    return box


def test_new_sources_are_local_only(remote):
    remote.chat("01/03/2026 10:00 - Ana: the walnut cake recipe\n")
    assert remote.fake.sent("/v1/") == ""
    r = remote.ask("walnut cake recipe")
    assert r["state"] == "found" and "local only" in r["notes"][0]
    assert remote.fake.sent("/v1/") == ""  # and the question stayed here too


def test_only_the_released_source_leaves(remote):
    remote.chat("01/03/2026 10:00 - Ana: the walnut cake recipe\n", source="open")
    remote.chat("01/03/2026 10:00 - Bia: the diagnosis came back\n", source="closed")
    remote.sb("privacy", "--allow", "open", "--piece", "embeddings")
    remote.process()
    sent = remote.fake.sent("/v1/embeddings")
    assert "walnut" in sent and "diagnosis" not in sent and "Bia" not in sent
    remote.ask("diagnosis", source="closed")
    assert "diagnosis" not in remote.fake.sent("/v1/embeddings")
    remote.ask("walnut")
    out = remote.sb("privacy")
    assert "open: embeddings → 127.0.0.1" in out and "closed: nothing" in out
    remote.sb("privacy", "--block", "open")
    before = len(remote.fake.requests)
    remote.ask("walnut")
    assert len(remote.fake.requests) == before


def test_release_is_checked_where_it_is_sent(remote):
    held = {"name": "closed", "api_pieces": ["ocr"]}
    with pytest.raises(Problem, match="closed is local only"):
        Release(remote.config, "embeddings", [held])
    Release(remote.config, "ocr", [held])


def test_files_follow_the_release_of_each_piece(remote, tmp_path):
    from PIL import Image

    from sb.sources import folder

    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        Image.new("RGB", (60, 40), "white").save(tmp_path / name / f"{name}.png")
        (tmp_path / name / f"{name}.ogg").write_bytes(name.encode() * 50)
        for kind in ("files", "audio"):
            folder.sync(remote.con, remote.config, remote.source(f"{name}-{kind}", kind, path=str(tmp_path / name)))
    remote.con.commit()
    remote.sb("privacy", "--allow", "a-files", "--piece", "ocr")
    remote.sb("privacy", "--allow", "a-audio", "--piece", "transcription")
    remote.process()
    assert [p for p, _, _ in remote.fake.requests] == ["/v1/audio/transcriptions", "/v1/chat/completions"] or [
        p for p, _, _ in remote.fake.requests
    ] == ["/v1/chat/completions", "/v1/audio/transcriptions"]
    assert b"a" * 50 in next(b for p, _, b in remote.fake.requests if "audio" in p)
    engines = {
        r["name"]: r["engine"]
        for r in remote.con.execute(
            "SELECT a.name, x.engine FROM asset a LEFT JOIN extraction x ON x.id = a.extraction_id"
        )
    }
    assert engines["a.ogg"] == "api:far-ears" and engines["a.png"] == "api:far-eyes"
    assert engines["b.ogg"] != "api:far-ears" and engines["b.png"] != "api:far-eyes"  # kept here


def test_api_retries_and_never_follows_a_redirect(remote):
    remote.chat("01/03/2026 10:00 - Ana: the walnut cake recipe\n", process=False)
    remote.sb("privacy", "--allow", "whatsapp", "--piece", "embeddings")
    remote.fake.failures = 2
    assert remote.process()["vectors"] == 1
    remote.settings(API.format(url=remote.fake.url).replace("/v1", "/redirect"))
    assert "307" in " ".join(remote.ask("walnut")["notes"])
    assert not remote.fake.sent("/stolen")


def test_the_key_comes_from_the_environment(remote, monkeypatch):
    monkeypatch.delenv("TEST_KEY")
    remote.chat("01/03/2026 10:00 - Ana: the walnut cake recipe\n", process=False)
    remote.sb("privacy", "--allow", "whatsapp", "--piece", "embeddings")
    with pytest.raises(Problem, match="TEST_KEY"):
        remote.process()


def test_local_means_this_machine():
    assert all(map(is_loopback, ("localhost", "127.0.0.1", "127.8.8.8", "::1", "[::1]")))
    assert not any(map(is_loopback, ("localhost.example", "10.0.0.2", "0.0.0.0", "example.com", "")))
    with pytest.raises(Problem, match="only talks to this machine"):
        _local("http://10.0.0.2:11434", "/api/embed", {})
    with pytest.raises(Problem, match="https"):
        download("http://calendar.example/x.ics", "calendar")


def test_summary_is_off_and_asks_for_its_own_release(remote):
    remote.chat("01/03/2026 10:00 - Ana: the walnut cake recipe\n")
    assert "off" in remote.sb("ask", "walnut cake", "--summary", fails=True)
    remote.settings(
        API.format(url=remote.fake.url)
        + f'[summary]\nmode = "api"\nbase_url = "{remote.fake.url}/v1"\nmodel = "m"\nkey_env = "TEST_KEY"\n'
    )
    assert "local only" in remote.sb("ask", "walnut cake", "--summary", fails=True)
    remote.sb("privacy", "--allow", "whatsapp", "--piece", "summary")
    assert "INVOICE 9931" in remote.sb("ask", "walnut cake", "--summary")


def test_everything_local_only_ever_reached_this_machine(box):
    connections.clear()
    box.chat("01/03/2026 10:00 - Ana: the walnut cake recipe\n")
    box.ask("walnut")
    assert connections and all(is_loopback(host) for host, _ in connections)


@pytest.mark.skipif(not shutil.which("strace"), reason="strace is not installed")
def test_no_system_call_reaches_another_machine(models):
    """The check above only sees Python. This one also sees the compiled libraries."""
    script = REPO / "tests" / "network.sh"
    r = subprocess.run(
        ["sh", str(script)], cwd=REPO, env=os.environ | {"SB_HOME": str(models.home)}, capture_output=True, text=True
    )
    assert r.returncode == 0 and "nothing left this machine" in r.stdout, r.stdout + r.stderr
