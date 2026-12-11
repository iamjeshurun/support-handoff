from pathlib import Path

from support_handoff import citations
from support_handoff.agent import AlwaysEscalate, ExtractiveProvider, Tools, WriteNotApproved, answer, owner_for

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
