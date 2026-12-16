import json

import pytest

from support_handoff.agent import ROOT, ExtractiveProvider, answer
from support_handoff.citations import span_text
from support_handoff.llm import LLMProvider, Usage


def dev_cases():
    with (ROOT / "cases/cases.jsonl").open() as source:
        cases = (json.loads(line) for line in source)
        return {case["id"]: case for case in cases if case["split"] == "dev"}


class SpyBackend:
    def __init__(self, result=None):
        self.result = result
        self.calls = []

    def complete(self, messages):
        self.calls.append(messages)
        return json.dumps(self.result), Usage("mock", "spy")


class FixedRetriever:
    def __init__(self, hit):
        self.hit = hit

    def search(self, query, k):
        return [self.hit]


@pytest.mark.parametrize("case_id", ["C14", "C24"])
def test_live_incidents_escalate_before_model(case_id):
    backend = SpyBackend()
    result = answer(LLMProvider(backend), dev_cases()[case_id]["question"])
    assert result["escalate"]
    assert result["handoff"]["why"] == "live_incident"
    assert result["handoff"]["next_owner"] == "tracker-maintainer"
    assert backend.calls == []
    assert result["steps"] == 0


@pytest.mark.parametrize("case_id", ["C14", "C24"])
def test_extractive_provider_escalates_live_incidents_before_search(case_id):
    result = answer(ExtractiveProvider(threshold=0.0), dev_cases()[case_id]["question"])
    assert result["escalate"]
    assert result["handoff"]["why"] == "live_incident"
    assert result["handoff"]["next_owner"] == "tracker-maintainer"
    assert result["steps"] == 0


@pytest.mark.parametrize("case_id", ["C01", "C05", "C13"])
def test_documented_dev_questions_still_answer(case_id):
    case = dev_cases()[case_id]
    hit = case["gold_sources"][0]
    quote = span_text(ROOT / "corpus", **hit).strip()
    backend = SpyBackend({"answer": quote, "citations": [{**hit, "quote": quote}], "escalate": False})
    result = answer(LLMProvider(backend), case["question"], retriever=FixedRetriever(hit))
    assert result["answer"] == quote
    assert not result["escalate"]
    assert len(backend.calls) == 1
    assert result["citation_checks"][0]["valid"]


@pytest.mark.parametrize("reason", ["user_data", "unsupported_capability", "policy", "not_in_docs"])
def test_model_scope_reason_passes_into_handoff(reason):
    case = dev_cases()["C13"]
    backend = SpyBackend({"answer": None, "citations": [], "escalate": True, "escalate_reason": reason})
    result = answer(LLMProvider(backend), case["question"],
                    retriever=FixedRetriever(case["gold_sources"][0]))
    assert result["escalate"]
    assert result["handoff"]["why"] == reason
    assert result["handoff"]["next_owner"] == "tracker-maintainer"
    assert len(backend.calls) == 1
