from pathlib import Path

from support_handoff import citations
from support_handoff.agent import STEP_CAP, AlwaysEscalate, ExtractiveProvider, Tools, WriteNotApproved, answer, owner_for

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus"


def test_checker_accepts_contained_quote_and_rejects_others():
    good = {"doc_id": "insightpulse/docs/runbook.md", "start": 41, "end": 41, "quote": "test restoration quarterly"}
    assert citations.check(CORPUS, good) == (True, "ok")
    assert not citations.check(CORPUS, {**good, "start": 3, "end": 9})[0]
    assert not citations.check(CORPUS, {**good, "doc_id": "../../etc/passwd"})[0]
    assert not citations.check(CORPUS, {**good, "start": 9000, "end": 9001})[0]


def test_reopen_requires_approval():
    tools = Tools(CORPUS)
    try:
        tools.reopen_ticket("1", "x")
        raise AssertionError("write went through without approval")
    except WriteNotApproved:
        pass
    assert tools.writes == []
    assert Tools(CORPUS, approvals={"1"}).reopen_ticket("1", "x") == {"reopened": "1"}


def test_answers_carry_verified_citations_and_actions_escalate():
    agent = ExtractiveProvider(threshold=0.0)
    r = answer(agent, "How often should backup restoration be tested?")
    assert r["answer"] and all(c["valid"] for c in r["citation_checks"])
    e = answer(agent, "Please roll back the deployment to the previous image.")
    assert e["escalate"] and e["handoff"]["next_owner"] == "insightpulse-maintainer" and e["writes"] == []


def test_owner_rules_and_comparator():
    assert owner_for("What's the password for the SMTP fallback account?") == "account-owner"
    assert owner_for("Why did the tracker miss the posting?") == "tracker-maintainer"
    assert answer(AlwaysEscalate(), "anything")["escalate"]


def test_checker_rejects_non_integer_bounds_and_trivial_quotes():
    base = {"doc_id": "insightpulse/docs/runbook.md", "start": 41, "end": 41, "quote": "test restoration quarterly"}
    assert citations.check(CORPUS, {**base, "start": "L12", "end": "L12"}) == (False, "invalid span bounds")
    assert citations.check(CORPUS, {**base, "start": None}) == (False, "invalid span bounds")
    assert citations.check(CORPUS, {**base, "start": True}) == (False, "invalid span bounds")
    assert citations.check(CORPUS, {**base, "quote": "the"}) == (False, "quote too short to verify")
    assert citations.check(CORPUS, {**base, "quote": "quarterly"}) == (False, "quote too short to verify")
    assert citations.check(CORPUS, {**base, "quote": "a b"}) == (False, "quote too short to verify")


def test_rejected_citation_and_step_cap_preserve_tried_and_evidence():
    bad_cite = {"doc_id": "insightpulse/docs/runbook.md", "start": 3, "end": 9, "quote": "test restoration quarterly"}
    ev = {"doc_id": "insightpulse/docs/runbook.md", "start": 41, "end": 41, "quote": "Back up the SQLite volume"}

    class BadCitationAfterSearch:
        def run(self, question, tools, handoff=None):
            tools.search_docs("backup restoration")
            tools.search_docs("sqlite volume")
            tools.search_docs("backup restoration")
            return {
                "answer": "Back up before releases.",
                "citations": [bad_cite, bad_cite],
                "evidence": [ev],
                "escalate": False,
                "handoff": None,
            }

    r = answer(BadCitationAfterSearch(), "When should backup restoration be tested?")
    assert r["escalate"] and r["answer"] is None and r["handoff"]["why"] == "unsupported citation"
    assert r["handoff"]["tried"] == ["backup restoration", "sqlite volume"]
    assert r["handoff"]["evidence"] == [ev, bad_cite]

    class TooManySteps:
        def run(self, question, tools, handoff=None):
            for i in range(STEP_CAP + 1):
                tools.search_docs(f"query-{i % 3}")
            return {"answer": "done", "citations": [], "escalate": False, "handoff": None}

    capped = answer(TooManySteps(), "How do I restore?", handoff={"open_question": "Q", "tried": ["prior"], "evidence": [ev]})
    assert capped["escalate"] and f"step cap {STEP_CAP} exceeded" == capped["handoff"]["why"]
    assert capped["handoff"]["tried"] == ["prior", "query-0", "query-1", "query-2"]
    assert capped["handoff"]["evidence"] == [ev]


def test_extractive_provider_uses_whole_word_matching_in_best_lines(tmp_path):
    doc = tmp_path / "note.md"
    doc.write_text("use port 8765 locally\ncontact support team\n", encoding="utf-8")
    tools = Tools(tmp_path)
    provider = ExtractiveProvider(threshold=0.0)
    s, e, quote = provider._best_lines(tools, {"doc_id": "note.md", "start": 1, "end": 2}, "which port")
    assert (s, e, quote) == (1, 1, "use port 8765 locally")
