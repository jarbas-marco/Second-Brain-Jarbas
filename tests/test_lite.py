"""The one-file version, without Ollama: only words."""

import os
import subprocess
import sys

import pytest

from sb.config import REPO

LITE, CHAT = REPO / "lite" / "sb.py", REPO / "demo" / "WhatsApp Chat - Marlow Street Bakery.zip"


@pytest.fixture
def lite(tmp_path):
    def run(*args, fails=False):
        r = subprocess.run(
            [sys.executable, str(LITE), *map(str, args)],
            capture_output=True,
            text=True,
            cwd=tmp_path,
            env=os.environ | {"SB_DATA": str(tmp_path / "data"), "SB_OLLAMA": "http://127.0.0.1:9"},
        )
        assert (r.returncode != 0) == fails and "Traceback" not in r.stderr, r.stdout + r.stderr
        return r.stderr if fails else r.stdout

    run.folder = tmp_path
    return run


def test_import_search_and_open(lite):
    assert "30 messages in the file, 30 new" in lite("import", CHAT)
    assert " 0 new" in lite("import", CHAT)
    out = lite("search", "new date we open")
    assert "April 25" in out and "proof: event 21, line 24" in out
    assert "> 2026-03-19 18:52  Nora" in lite("open", 21)
    assert "Not found" in lite("search", "passport renewal")


def test_backup_and_forget(lite):
    lite("import", CHAT)
    lite("backup", lite.folder / "sb.tar")
    assert "30 messages" in lite("verify", lite.folder / "sb.tar")
    data = bytearray((lite.folder / "sb.tar").read_bytes())
    data[data.find(b"walnut")] ^= 1
    (lite.folder / "sb.tar").write_bytes(data)
    assert "damaged" in lite("verify", lite.folder / "sb.tar", fails=True)
    lite("forget", "Marlow Street Bakery", "--yes")
    left = b"".join(p.read_bytes() for p in (lite.folder / "data").rglob("*") if p.is_file())
    assert b"walnut" not in left
