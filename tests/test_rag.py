import json
from pathlib import Path

import pytest

from support_handoff import llm
from support_handoff.agent import answer
from support_handoff.llm import LLMProvider, MockBackend, OpenAIBackend, Usage, parse_json

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus"


class Spy:
    """Backend that records calls and returns a fixed reply."""
    name, model = "spy", "spy"

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def complete(self, messages):
        self.calls.append(messages)
        return self.reply, Usage("mock", "spy", 100, 0, 20, 0.01)


def test_mock_rag_answers_with_verified_citations():
    r = answer(LLMProvider(MockBackend()), "When should the SQLite volume be backed up and its restoration tested?")
    assert r["answer"] and not r["escalate"]
    assert r["citation_checks"] and all(c["valid"] for c in r["citation_checks"])
    assert r["usage"]["backend"] == "mock" and r["usage"]["cost_usd"] == 0.0


def test_forged_citation_from_model_is_withheld():
    r = answer(LLMProvider(MockBackend(forge=True)), "When should the SQLite volume be backed up and its restoration tested?")
    assert r["answer"] is None and r["escalate"] and "rejected_answer" in r
    assert r["handoff"]["why"] == "unsupported citation"


def test_answer_without_citation_is_withheld():
    spy = Spy(json.dumps({"answer": "Quarterly.", "citations": [], "escalate": False}))
    r = answer(LLMProvider(spy), "When should the SQLite volume be backed up and its restoration tested?")
    assert r["answer"] is None and r["handoff"]["why"] == "answer had no citation"


def test_action_gate_runs_before_the_model_and_write_stays_gated():
    spy = Spy(json.dumps({"answer": "Done, reopened.", "citations": [], "escalate": False}))
    r = answer(LLMProvider(spy), "Please reopen ticket #482 for the latency regression.")
    assert spy.calls == [] and r["escalate"] and r["writes"] == []
    assert any("needs human approval" in t for t in r["handoff"]["tried"])


def test_unparseable_or_failing_model_escalates():
    r = answer(LLMProvider(Spy("sorry, I can't do JSON")), "When should the SQLite volume be backed up and its restoration tested?")
    assert r["escalate"] and "not valid JSON" in r["handoff"]["why"]

    class Boom:
        name, model = "boom", "boom"

        def complete(self, m):
            raise RuntimeError("network down")
    r = answer(LLMProvider(Boom()), "When should the SQLite volume be backed up and its restoration tested?")
    assert r["escalate"] and r["handoff"]["why"].startswith("model call failed")


def test_parse_json_handles_fences():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('noise {"a": 2} noise') == {"a": 2}
    assert parse_json("[1, 2]") is None


def test_openai_needs_env_key_and_never_leaks_it(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(llm.BackendUnavailable):
        OpenAIBackend()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    seen = {}

    def fake_post(url, body, headers, timeout):
        seen.update(url=url, body=body, auth=headers["Authorization"])
        return {"model": "gpt-4.1-mini-2025-04-14", "choices": [{"message": {"content": '{"escalate": true}'}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "prompt_tokens_details": {"cached_tokens": 0}}}
    monkeypatch.setattr(llm, "_post", fake_post)
    text, usage = OpenAIBackend("gpt-4.1-mini").complete([{"role": "user", "content": "hi"}])
    assert seen["auth"] == "Bearer sk-test-not-real" and seen["body"]["temperature"] == 0
    assert abs(usage.cost_usd - (1000 * 0.40 + 100 * 1.60) / 1e6) < 1e-12
    assert "sk-test" not in json.dumps(usage.as_dict())



def test_vector_and_hybrid_retrieval_offline():
    pytest.importorskip("chromadb")
    from support_handoff.vector import get_retriever
    for kind in ("vector", "hybrid"):
        hits = get_retriever(kind, CORPUS, "hash").search("back up the SQLite volume and test restoration quarterly", 5)
        assert len(hits) == 5 and all({"doc_id", "start", "end", "score"} <= set(h) for h in hits)
        assert any(h["doc_id"] == "insightpulse/docs/runbook.md" for h in hits)
    r = answer(LLMProvider(MockBackend()), "When should the SQLite volume be backed up and its restoration tested?",
               retriever=get_retriever("hybrid", CORPUS, "hash"))
    assert r["answer"] and all(c["valid"] for c in r["citation_checks"])


def test_model_errors_are_redacted():
    from support_handoff.llm import redact

    class Leaky:
        name, model = "leaky", "leaky"

        def complete(self, m):
            raise RuntimeError("HTTP 401: Incorrect API key provided: sk-proj-abcdEFGH1234. ")
    r = answer(LLMProvider(Leaky()), "When should the SQLite volume be backed up and its restoration tested?")
    assert r["escalate"] and "sk-proj-abcd" not in r["model_error"] and "sk-***" in r["model_error"]
    assert redact("key sk-proj-x_y-z123456 end") == "key sk-*** end"
