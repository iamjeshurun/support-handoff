import json
from pathlib import Path

from support_handoff.baseline import load_cases, prf, rank_of_first_hit
from support_handoff.retrieval import build, overlaps, search

ROOT = Path(__file__).resolve().parents[1]


def test_cases_shape_and_split():
    cases = load_cases()
    assert len(cases) == 40 and len({c["id"] for c in cases}) == 40
    assert sum(c["split"] == "dev" for c in cases) == 24
    for c in cases:
        assert set(c) >= {"id", "question", "gold_answer", "gold_sources", "should_escalate", "next_owner"}
        assert (c["next_owner"] is None) != c["should_escalate"]
        if not c["should_escalate"]:
            assert c["gold_sources"], c["id"]


def test_every_gold_span_exists_in_the_pinned_corpus():
    manifest = json.loads((ROOT / "corpus/MANIFEST.json").read_text())
    for c in load_cases():
        for s in c["gold_sources"]:
            assert s["doc_id"] in manifest["docs"], s
            lines = (ROOT / "corpus" / s["doc_id"]).read_text().splitlines()
            assert 1 <= s["start"] <= s["end"] <= len(lines), (c["id"], s)


def test_search_finds_the_runbook_for_a_runbook_question():
    db = build(ROOT / "corpus")
    hits = search(db, "shadow model promote offline gates disagreement")
    assert hits and hits[0]["doc_id"] == "insightpulse/docs/runbook.md"
    assert rank_of_first_hit(hits, [{"doc_id": "insightpulse/docs/runbook.md", "start": 29, "end": 30}]) == 1


def test_overlap_and_prf():
    assert overlaps({"doc_id": "a", "start": 4, "end": 9}, {"doc_id": "a", "start": 9, "end": 12})
    assert not overlaps({"doc_id": "a", "start": 4, "end": 8}, {"doc_id": "a", "start": 9, "end": 12})
    assert prf([True, True, False], [True, False, True]) == {"tp": 1, "fp": 1, "fn": 1, "precision": 0.5, "recall": 0.5, "f1": 0.5}
