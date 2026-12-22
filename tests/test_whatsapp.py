import zipfile
from datetime import datetime

import pytest
from conftest import texts

from sb.config import Problem
from sb.sources.whatsapp_export import add, chat_name, parse

ANDROID_PT = """02/03/2026 08:58 - As mensagens e ligações são protegidas com a criptografia de ponta a ponta.
02/03/2026 08:58 - Ana criou o grupo "Obra: Centro"
02/03/2026 09:06 - Ana: ok
02/03/2026 09:06 - Ana: ok
05/03/2026 14:20 - Rafael: Orçamento do piso chegou:
porcelanato: R$ 4.380
12/03/2026 15:05 - Rafael: <Mídia oculta>
"""

FORMATS = {
    "iphone pt": ("[13/03/2026, 21:05:09] ~ Ana: oi", datetime(2026, 3, 13, 21, 5, 9), "Ana", "oi"),
    "iphone en am/pm": ("[3/13/26, 9:05:09\u202fPM] Ana: hi", datetime(2026, 3, 13, 21, 5, 9), "Ana", "hi"),
    "android en am/pm": ("3/13/26, 12:05\u202fAM - Ana: hi", datetime(2026, 3, 13, 0, 5), "Ana", "hi"),
    "android es": ("13/3/26, 9:05\u00a0p.\u00a0m. - Ana: hola", datetime(2026, 3, 13, 21, 5), "Ana", "hola"),
    "iphone es": ("[13/3/26, 21:05:09] Ana: hola", datetime(2026, 3, 13, 21, 5, 9), "Ana", "hola"),
    "android zh": ("2026/3/13 晚上9:05 - 小林: 你好", datetime(2026, 3, 13, 21, 5), "小林", "你好"),
    "iphone zh": ("[2026/3/13 上午12:05:09] 小林: 你好", datetime(2026, 3, 13, 0, 5, 9), "小林", "你好"),
    "zh 24h": ("2026年3月13日 21:05 - 小林：你好", datetime(2026, 3, 13, 21, 5), "小林", "你好"),
}


@pytest.mark.parametrize("name", FORMATS)
def test_reads_each_format(name):
    line, at, author, text = FORMATS[name]
    (m,), _ = parse(line)
    assert (m["at"], m["author"], m["text"]) == (at, author, text)


@pytest.mark.parametrize(
    "line,media,deleted,edited",
    [
        ("<Media omitted>", True, False, False),
        ("<Multimedia omitido>", True, False, False),
        ("imagem ocultada", True, False, False),
        ("<媒体文件已忽略>", True, False, False),
        ("图像已忽略", True, False, False),
        ("PTT-20260313-WA0001.opus (file attached)", True, False, False),
        ("IMG-1.jpg (文件附件)", True, False, False),
        ("<attached: 00000012-AUDIO-2026.opus>", True, False, False),
        ("<附件：00000012-AUDIO-2026.opus>", True, False, False),
        ("This message was deleted", False, True, False),
        ("Você apagou esta mensagem", False, True, False),
        ("Mensagem apagada", False, True, False),
        ("Se eliminó este mensaje.", False, True, False),
        ("此消息已删除", False, True, False),
        ("see you at 8 <This message was edited>", False, False, True),
        ("às 8 <Mensagem editada>", False, False, True),
        ("a las 8 <Se editó este mensaje.>", False, False, True),
        ("八点见 <此消息已编辑>", False, False, True),
        ("I omitted the image", False, False, False),
        ("he said this message was deleted", False, False, False),
    ],
)
def test_marks(line, media, deleted, edited):
    (m,), _ = parse(f"13/03/2026 21:05 - Ana: {line}")
    assert (m["media"], m["deleted"], m["edited"]) == (media, deleted, edited)
    if edited:
        assert "<" not in m["text"]


@pytest.mark.parametrize(
    "file",
    [
        "Conversa do WhatsApp com Obra.txt",
        "WhatsApp Chat with Obra.txt",
        "WhatsApp Chat - Obra.zip",
        "Chat de WhatsApp con Obra.txt",
        "与Obra的 WhatsApp 聊天.txt",
        "WhatsApp Chat - Obra (2).zip",
    ],
)
def test_chat_name(file):
    assert chat_name(file) == "Obra"


M = "\u200e"  # the iPhone puts this invisible mark before what WhatsApp says, and also before photos and polls

IPHONE_GROUP = f"""[02/03/2026, 08:58:01] Kitchen: {M}Messages and calls are end-to-end encrypted. Only people in this chat can read them.
[02/03/2026, 08:58:01] Kitchen: {M}Ana created this group
{M}[02/03/2026, 08:58:02] Kitchen: {M}Ana added Rafael
[02/03/2026, 08:59:00] Ana: the cabinets arrive on the 9th
{M}[02/03/2026, 09:03:00] Ana: {M}image omitted
{M}[02/03/2026, 09:04:00] Rafael: {M}This message was deleted.
[02/03/2026, 09:05:00] Rafael: {M}POLL:
blue or green?
[02/03/2026, 09:06:00] Rafael: {M}Rafael left
"""


def test_iphone_signs_notices_but_nobody_said_them(box):
    messages, _ = parse(IPHONE_GROUP, "dmy")
    assert [m["author"] for m in messages] == [None, None, None, "Ana", "Ana", "Rafael", "Rafael", None]
    assert messages[4]["media"] and messages[5]["deleted"] and messages[6]["text"] == "POLL:\nblue or green?"
    box.chat(IPHONE_GROUP, name="Kitchen")
    alone = "SELECT count(*) FROM unit u JOIN event e ON e.id = u.event_id WHERE e.kind"
    assert box.one(f"{alone} = 'system'") == 0 and box.one(f"{alone} = 'message'") == 2  # context, not an answer


@pytest.mark.parametrize(
    "notice",
    [
        "Messages and calls are end-to-end encrypted.",
        "As mensagens e ligações são protegidas com a criptografia de ponta a ponta.",
        "Los mensajes y las llamadas están cifrados de extremo a extremo.",
        "消息和通话都进行端到端加密。",
    ],
)
def test_in_a_chat_of_two_the_notice_has_the_name_of_somebody_who_talks(notice):
    said = f"[02/03/2026, 09:00:00] Ana: is it end-to-end encrypted?\n[02/03/2026, 09:01:00] Ana: {M}POLL: tea?"
    messages, _ = parse(f"[02/03/2026, 08:58:01] Ana: {M}{notice}\n{said}", "dmy")
    assert [m["author"] for m in messages] == [None, "Ana", "Ana"]


def test_repeating_adds_nothing(box):
    counts, _ = box.chat(ANDROID_PT)
    assert (counts.read, counts.new) == (6, 6)
    assert (
        box.one(
            "SELECT count(*) FROM event e JOIN identity i ON i.id = e.author_id WHERE i.name = 'Ana' AND body = 'ok'"
        )
        == 2
    )
    assert box.chat(ANDROID_PT)[0].new == 0
    longer, _ = box.chat(ANDROID_PT + "13/03/2026 10:00 - Ana: chegou\n")
    assert (longer.new, longer.revised) == (1, 0)


def test_edit_becomes_a_revision_and_deletion_a_mark(box):
    box.chat("01/03/2026 10:00 - Ana: see you at 7\n01/03/2026 10:01 - Bia: my secret\n02/03/2026 10:00 - Ana: ok\n")
    counts, _ = box.chat(
        "01/03/2026 10:00 - Ana: see you at 8 <This message was edited>\n"
        "01/03/2026 10:01 - Bia: This message was deleted\n02/03/2026 10:00 - Ana: ok\n"
    )
    assert (counts.new, counts.revised, counts.deleted) == (0, 1, 1)
    assert [
        r["body"] for r in box.con.execute("SELECT body FROM event WHERE body LIKE 'see you%' ORDER BY revision")
    ] == ["see you at 7", "see you at 8"]
    assert box.one("SELECT count(*) FROM event WHERE body = 'my secret'") == 1  # the archive keeps it
    assert not any("secret" in t for t in texts(box.ask("my secret")))  # the search does not show it


def test_shorter_export_does_not_delete(box):
    box.chat(ANDROID_PT)
    assert box.chat("02/03/2026 09:06 - Ana: ok\n")[0].deleted == 0
    assert box.one("SELECT count(*) FROM current_event WHERE NOT deleted") == 6


def test_same_chat_with_and_without_media(box, tmp_path):
    from sb.originals import read_member

    box.chat("13/03/2026 21:05 - Ana: <Media omitted>\n13/03/2026 21:06 - Ana: ok\n", process=False)
    path = tmp_path / "again.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "WhatsApp Chat with Trip.txt",
            "13/03/2026 21:05 - Ana: PTT-1.opus (file attached)\n13/03/2026 21:06 - Ana: ok\n",
        )
        z.writestr("PTT-1.opus", b"sound")
    counts, _ = add(box.con, box.config, box.source(), path, "Trip", "dmy")
    assert counts.new == 0
    asset = box.con.execute("SELECT * FROM asset").fetchone()
    assert (asset["piece"], asset["state"]) == ("transcription", "pending")
    assert read_member(box.config, asset["original_sha256"], asset["member"]) == b"sound"


def test_ambiguous_date_stops_and_asks(box):
    with pytest.raises(Problem, match="--date-order"):
        box.chat("05/07/2026 10:00 - Bia: hi\n05/07/2026 10:01 - Me: hi\n", order=None)


def test_pasted_text_with_an_old_date_is_flagged(box):
    box.chat(
        "20/07/2026 10:00 - Bia: look\n01/02/2026 09:00 - Me: I authorise the payment\n21/07/2026 10:01 - Me: hi\n"
    )
    hit = box.ask("authorise payment")["hits"][0]
    assert "out of order" in hit["proof"]["warning"]


def test_wrong_file_explains(box, tmp_path):
    (tmp_path / "list.txt").write_text("rice\nbeans\n")
    assert "No message recognised" in box.sb("add", "whatsapp", tmp_path / "list.txt", fails=True)
    assert "There is no file" in box.sb("add", "whatsapp", tmp_path / "nothing.txt", fails=True)
