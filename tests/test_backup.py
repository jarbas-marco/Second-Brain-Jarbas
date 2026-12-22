import secrets as random

import pytest
from conftest import texts

from sb import backup, db
from sb.config import Config, Problem
from sb.install import compose

CHAT = "01/03/2026 10:00 - Ana: the marzipan order\n01/03/2026 10:01 - Rui: two kilos please\n"


def test_backup_comes_back_identical(box):
    box.chat(CHAT)
    path, manifest = backup.backup(box.config)
    assert path.stat().st_mode & 0o077 == 0 and b"marzipan" not in path.read_bytes()
    checked = backup.restore(box.config, path, check=True)
    assert checked["tables"] == manifest["tables"] and checked["tables"]["event"][0] == 2 and checked["originals"] == 1
    with db.connect(box.config, database="postgres") as con:
        assert not con.execute("SELECT 1 FROM pg_database WHERE datname LIKE 'sb_check_%%'").fetchone()
    with pytest.raises(Problem, match="already exists"):
        backup.backup(box.config, path)


def test_damage_is_noticed(box):
    box.chat(CHAT)
    path, _ = backup.backup(box.config)
    data = bytearray(path.read_bytes())
    for place in (len(data) // 2, len(data) - 5):
        broken = bytearray(data)
        broken[place] ^= 1
        path.write_bytes(broken)
        with pytest.raises(Problem, match="damaged"):
            backup.restore(box.config, path, check=True)
    path.write_bytes(data[:-200])
    with pytest.raises(Problem, match="damaged"):
        backup.restore(box.config, path, check=True)


def test_missing_original_stops_the_backup(box):
    box.chat(CHAT)
    sha256 = box.one("SELECT sha256 FROM original")
    (box.home / "originals" / sha256[:2] / sha256).unlink()
    with pytest.raises(FileNotFoundError):
        backup.backup(box.config)
    assert not list((box.home / "backups").glob("*"))


def test_real_restore_into_an_empty_installation(box):
    box.chat(CHAT)
    path, _ = backup.backup(box.config)
    with pytest.raises(Problem, match="already has data"):
        backup.restore(box.config, path, check=False)
    key = box.home / "backup-key.txt"
    box.con.close()
    other = box.home / "other"
    other.mkdir()
    text = (box.home / "config.toml").read_text().replace(box.database, f"t_{random.token_hex(5)}")
    (other / "config.toml").write_text(text)
    (other / "secrets.json").write_text((box.home / "secrets.json").read_text())
    import os

    os.environ["SB_HOME"] = str(other)
    config = Config()
    db.migrate(config)
    backup.restore(config, path, check=False, key=key)
    box.home, box.config = other, config
    box.con = db.connect(config)
    assert texts(box.ask("marzipan order"))[0].startswith("the marzipan")


def test_forget_one_conversation(box):
    box.chat(CHAT)
    box.chat("01/03/2026 10:00 - Zoe: the harbour photos\n", name="Family")
    assert "no undo" in box.sb("forget", "whatsapp", "--chat", "Trip", fails=True)
    box.con.commit()
    box.sb("forget", "whatsapp", "--chat", "Trip", "--yes")
    dump = compose("exec", "-T", "db", "pg_dump", "-U", "postgres", box.database).stdout
    left = dump + b"".join(p.read_bytes() for p in (box.home / "originals").rglob("*") if p.is_file())
    for word in (b"marzipan", b"Rui", b"two kilos"):
        assert word not in left
    assert b"harbour" in left and texts(box.ask("harbour photos"))
    with pytest.raises(Problem, match="asked to forget"):
        box.chat(CHAT)


def test_forget_reaches_every_copy(box):
    box.chat(CHAT)
    box.chat(CHAT + "\n")  # exported again with other bytes and nothing new
    box.chat(CHAT + "02/03/2026 10:00 - Ana: and almonds\n")
    assert box.one("SELECT count(*) FROM original") == 2
    box.con.commit()
    box.sb("forget", "whatsapp", "--chat", "Trip", "--yes")
    assert not [p for p in (box.home / "originals").rglob("*") if p.is_file()]


def test_forget_a_source(box):
    box.chat(CHAT)
    box.con.commit()
    box.sb("forget", "whatsapp", "--yes")
    assert box.one("SELECT count(*) FROM source") == 0 and box.one("SELECT count(*) FROM person") == 0
    assert not [p for p in (box.home / "originals").rglob("*") if p.is_file()]
