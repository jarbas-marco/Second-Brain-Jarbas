import pytest
from conftest import as_json, texts

from sb.config import Problem

CHAT = """01/03/2026 09:00 - Ana: The delivery is on March 20
01/03/2026 15:00 - Rui: Orçamento do piso chegou, R$ 4.380
02/03/2026 09:00 - 小林: 我们把开业时间改到四月二十五日
03/03/2026 09:00 - Rui: we booked the lodging near the river
09/03/2026 09:00 - Ana: The delivery is on March 24
"""


def test_three_states(box):
    box.chat(CHAT)
    assert box.ask("when is the delivery")["state"] == "found"
    assert box.ask("is there a delivery of the wardrobe with the invoice")["state"] == "maybe"
    nothing = box.ask("passport renewal")
    assert (nothing["state"], nothing["hits"]) == ("not_found", [])


def test_newest_first_in_a_tie(box):
    box.chat(CHAT)
    first, second = texts(box.ask("when is the delivery"))[:2]
    assert "24" in first and "20" in second


def test_every_hit_carries_proof(box):
    box.chat(CHAT)
    hit = box.ask("when is the delivery")["hits"][0]
    p = hit["proof"]
    assert (p["source"], p["conversation"], p["author"], p["revision"]) == ("whatsapp", "Trip", "Ana", 1)
    assert p["occurred_at"] == "2026-03-09T09:00:00+00:00" and p["captured_at"] > p["occurred_at"]
    assert p["position"] == {"line": 5} and len(p["original"]["sha256"]) == 64
    opened = __import__("sb.search", fromlist=["x"]).open_event(
        box.con, box.config, __import__("sb.search", fromlist=["x"]).owner(box.con), hit["event_id"]
    )
    assert opened["original_intact"] and [b["text"] for b in opened["before"]][-1].startswith("we booked")


def test_accents_plural_and_chinese(box):
    box.chat(CHAT)
    assert "Orçamento" in texts(box.ask("ORCAMENTOS"))[0]
    assert "开业" in texts(box.ask("开业时间是哪天？"))[0]


def test_meaning_finds_what_words_do_not(box):
    box.chat(CHAT)
    box.calibrate(0.6, 0.15)
    assert "lodging" in texts(box.ask("hotel"))[0]


def test_uncalibrated_model_never_says_found_by_meaning_alone(box):
    box.chat(CHAT)
    box.con.execute("DELETE FROM calibration")
    box.con.commit()
    r = box.ask("hotel")
    assert r["state"] == "maybe" and "not calibrated" in r["notes"][0]


def test_words_alone_when_ollama_is_away(box):
    box.chat(CHAT)
    box.fake.server.shutdown()
    box.fake.server.server_close()
    r = box.ask("when is the delivery")
    assert r["state"] == "found" and "words only" in r["notes"][0]


def test_period_and_place(box):
    box.chat(CHAT)
    box.chat("01/03/2026 09:00 - Leo: The delivery is cancelled\n", name="Work")
    assert all("24" in t or "river" in t for t in texts(box.ask("when is the delivery", since="2026-03-03")))
    assert texts(box.ask("when is the delivery", chat="work")) == ["The delivery is cancelled"]
    with pytest.raises(Problem, match="YYYY-MM-DD"):
        box.ask("delivery", since="10/03/2026")


def test_one_word_of_several_is_not_strong(box):
    box.chat("01/03/2026 09:00 - Ana: the oven arrives in April\n01/03/2026 09:01 - Rui: the permit costs 210\n")
    assert box.ask("how much did the oven cost")["state"] != "found"


def test_name_of_the_author_is_searchable(box):
    box.chat(
        "".join(
            f"01/03/2026 09:{n:02} - {'Lucia' if n == 7 else 'Rui'}: message number {n} about lunch\n"
            for n in range(20)
        )
    )
    hits = box.ask("what did Lucia say about lunch")["hits"]
    assert hits[0]["proof"]["author"] == "Lucia"


def test_index_can_be_rebuilt_and_vectors_survive(box):
    box.chat(CHAT)
    before, calls = as_json(texts(box.ask("when is the delivery"))), len(box.fake.requests)
    out = box.sb("process", "--rebuild")
    assert " 0 vectors made" in out and calls < len(box.fake.requests) + 1
    assert as_json(texts(box.ask("when is the delivery"))) == before


def test_new_messages_rebuild_only_their_stretch(box):
    box.chat(CHAT)
    old = box.one("SELECT min(id) FROM passage")
    box.chat(CHAT + "09/03/2026 09:10 - Rui: noted, thanks for telling me\n")
    assert box.one("SELECT min(id) FROM passage") == old
    assert box.one("SELECT count(*) FROM passage WHERE body LIKE '%March 24%noted%'") == 1


def test_timeline_subject_and_synthesis(box):
    from sb import search as s

    box.chat(CHAT)
    owner = s.owner(box.con)
    t = s.timeline(box.con, box.config, owner, "2026-03-01", "2026-03-02")
    assert [e["text"][:12] for e in t["events"]] == ["The delivery", "Orçamento do", "我们把开业时间改到四月二"]
    sub = s.subject(box.con, box.config, owner, "delivery")
    assert (sub["mentions"], [e["text"][-2:] for e in sub["timeline"]]) == (2, ["20", "24"])
    syn = s.synthesize(box.con, box.config, owner, ["when is the delivery", "delivery date"])
    assert [t[-2:] for t in texts(syn)] == ["20", "24"] and syn["state"] == "found"
