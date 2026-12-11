"""SPEC-06 M1: retrieval-only baseline over the 40 cases -> reports/baseline.json.

Answerable cases: recall@1/3/5 and MRR, where a hit counts if its line window overlaps any gold span.
Escalation: escalate when the top BM25 score is below a threshold chosen on the dev split only
(maximizing escalation F1), then applied unchanged to held-out. Answer correctness by rubric needs
an answering system (M2) or human graders; the retrieval baseline produces no answer text, so its
rubric scores are recorded as not applicable rather than guessed. This is the retrieval baseline,
not the human search-only condition, which belongs to the M4 study.
"""
from __future__ import annotations

import json
from pathlib import Path

from .retrieval import build, overlaps, search

ROOT = Path(__file__).resolve().parents[2]


def load_cases(path: Path = ROOT / "cases/cases.jsonl") -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def rank_of_first_hit(hits: list[dict], gold: list[dict]) -> int | None:
    for i, h in enumerate(hits, 1):
        if any(overlaps(h, g) for g in gold):
            return i
    return None


def prf(pred: list[bool], truth: list[bool]) -> dict:
    tp = sum(p and t for p, t in zip(pred, truth))
    fp = sum(p and not t for p, t in zip(pred, truth))
    fn = sum(t and not p for p, t in zip(pred, truth))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def evaluate(cases: list[dict], db, threshold: float) -> dict:
    out = {"cases": len(cases), "answerable": 0, "escalate": 0}
    ranks, top_scores, truth = [], [], []
    for c in cases:
        hits = search(db, c["question"], k=5)
        top_scores.append(hits[0]["score"] if hits else 0.0)
        truth.append(c["should_escalate"])
        if not c["should_escalate"]:
            ranks.append(rank_of_first_hit(hits, c["gold_sources"]))
    out["answerable"], out["escalate"] = len(ranks), sum(truth)
    for k in (1, 3, 5):
        out[f"recall@{k}"] = sum(1 for r in ranks if r and r <= k) / len(ranks) if ranks else None
    out["mrr"] = sum(1 / r for r in ranks if r) / len(ranks) if ranks else None
    out["escalation"] = {"threshold": threshold, **prf([s < threshold for s in top_scores], truth)}
    out["answer_correctness_rubric"] = "not applicable: retrieval-only baseline produces no answer"
    return out


def choose_threshold(cases: list[dict], db) -> float:
    scores = [(search(db, c["question"], k=1) or [{"score": 0.0}])[0]["score"] for c in cases]
    truth = [c["should_escalate"] for c in cases]
    candidates = sorted(set(scores)) + [max(scores) + 1]
    return max(candidates, key=lambda t: (prf([s < t for s in scores], truth)["f1"], -t))


def main() -> None:
    db = build(ROOT / "corpus")
    cases = load_cases()
    dev = [c for c in cases if c["split"] == "dev"]
    held = [c for c in cases if c["split"] == "heldout"]
    threshold = choose_threshold(dev, db)
    report = {"retrieval": "SQLite FTS5 BM25, porter tokenizer, 6-line windows, stride 3, OR of terms longer than 2 chars",
              "corpus_manifest": json.loads((ROOT / "corpus/MANIFEST.json").read_text()),
              "threshold_chosen_on": "dev", "dev": evaluate(dev, db, threshold), "heldout": evaluate(held, db, threshold),
              "cases_status": "draft-for-review"}
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports/baseline.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: report[k] for k in ("dev", "heldout")}, indent=2))


if __name__ == "__main__":
    main()
