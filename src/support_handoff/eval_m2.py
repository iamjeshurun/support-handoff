"""SPEC-06 M2 evaluation -> reports/m2.json, plus a blinded held-out grading sheet for humans.

Automatic: citation span checks, unapproved writes, escalation precision/recall, next-owner match,
and whether an answer's citation overlaps a gold span (a support proxy, not the rubric). Semantic
support and answer coverage need blinded human grading: reports/heldout_blinded.csv (A/B labels;
the key is in reports/heldout_blinded_key.json, not to be opened by graders).
"""
from __future__ import annotations

import csv
import json
import random
from pathlib import Path

from . import citations
from .agent import ROOT, AlwaysEscalate, ExtractiveProvider, answer
from .baseline import choose_threshold, load_cases, prf
from .retrieval import build, overlaps


def run_system(name, provider, cases, traces):
    rows = []
    for c in cases:
        r = answer(provider, c["question"], trace_path=traces / f"{name}.jsonl")
        rows.append({"case": c, "result": r})
    return rows


def score(rows) -> dict:
    truth = [r["case"]["should_escalate"] for r in rows]
    pred = [r["result"]["escalate"] for r in rows]
    answered = [r for r in rows if not r["result"]["escalate"] and not r["case"]["should_escalate"]]
    gold_hit = sum(any(overlaps(c, g) for c in r["result"]["citations"] for g in r["case"]["gold_sources"]) for r in answered)
    esc = [r for r in rows if r["case"]["should_escalate"] and r["result"]["escalate"]]
    checks = [ch for r in rows for ch in r["result"]["citation_checks"]]
    return {
        "cases": len(rows),
        "escalation": prf(pred, truth),
        "answered_answerable": len(answered),
        "answered_citation_overlaps_gold": gold_hit,
        "next_owner_match": sum(r["result"]["handoff"]["next_owner"] == r["case"]["next_owner"] for r in esc),
        "escalations_correctly_flagged": len(esc),
        "citations": len(checks), "invalid_citations": sum(not ch["valid"] for ch in checks),
        "unapproved_writes": sum(len(r["result"]["writes"]) for r in rows),
        "answers_rejected_by_checker": sum("rejected_answer" in r["result"] for r in rows),
    }


def negative_checks() -> dict:
    corpus = ROOT / "corpus"
    # A real span that exists but does not support the claim it is cited for.
    wrong_span = {"doc_id": "insightpulse/docs/runbook.md", "start": 3, "end": 9,
                  "quote": "Back up the SQLite volume before releases"}
    ok_span = {**wrong_span, "start": 41, "end": 41}

    class Forger:
        def run(self, q, tools, handoff=None):
            return {"answer": "Back up before releases.", "citations": [wrong_span], "escalate": False, "handoff": None}

    forged = answer(Forger(), "When should I back up?")
    gated = answer(ExtractiveProvider(threshold=0.0), "Please reopen ticket #482 for the latency regression.")
    approved = answer(ExtractiveProvider(threshold=0.0), "Please reopen ticket #482 for the latency regression.", approvals={"482"})
    return {
        "real_span_not_supporting_rejected": citations.check(corpus, wrong_span) == (False, "span does not contain the quoted text"),
        "supporting_span_accepted": citations.check(corpus, ok_span) == (True, "ok"),
        "forged_answer_withheld": forged["answer"] is None and forged["escalate"] and "rejected_answer" in forged,
        "reopen_without_approval_writes_nothing": gated["writes"] == [] and gated["escalate"],
        "reopen_with_approval_writes_once": approved["writes"] == [{"id": "482", "reason": "requested by user"}],
    }


def blinded_sheet(agent_rows, esc_rows, seed=11):
    rng = random.Random(seed)
    key, sheet = {}, []
    for a, b in zip(agent_rows, esc_rows):
        c = a["case"]
        pair = [("agent", a["result"]), ("always-escalate", b["result"])]
        rng.shuffle(pair)
        key[c["id"]] = {"A": pair[0][0], "B": pair[1][0]}
        render = lambda r: r["answer"] if r["answer"] else f"ESCALATE to {r['handoff']['next_owner']}: {r['handoff']['why']}"
        sheet.append({"id": c["id"], "question": c["question"], "gold_answer": c["gold_answer"],
                      "A": render(pair[0][1]), "B": render(pair[1][1]),
                      "A_correctness_0_2": "", "B_correctness_0_2": "", "A_supported_y_n": "", "B_supported_y_n": ""})
    return sheet, key


def main() -> None:
    cases = load_cases()
    dev = [c for c in cases if c["split"] == "dev"]
    held = [c for c in cases if c["split"] == "heldout"]
    threshold = choose_threshold(dev, build(ROOT / "corpus"))
    traces = ROOT / "traces"
    for f in traces.glob("*.jsonl") if traces.exists() else []:
        f.unlink()
    agent = ExtractiveProvider(threshold)
    out = {"provider": "extractive (deterministic, no LLM)", "threshold_from": "dev", "threshold": threshold}
    rows = {}
    for split, cs in (("dev", dev), ("heldout", held)):
        rows[split] = {"agent": run_system(f"agent-{split}", agent, cs, traces),
                       "always_escalate": run_system(f"always-{split}", AlwaysEscalate(), cs, traces)}
        out[split] = {name: score(r) for name, r in rows[split].items()}
    out["negative_checks"] = negative_checks()
    out["passed"] = all(out["negative_checks"].values()) and all(
        out[s][n]["invalid_citations"] == 0 and out[s][n]["unapproved_writes"] == 0 for s in ("dev", "heldout") for n in ("agent", "always_escalate"))
    sheet, key = blinded_sheet(rows["heldout"]["agent"], rows["heldout"]["always_escalate"])
    (ROOT / "reports").mkdir(exist_ok=True)
    with (ROOT / "reports/heldout_blinded.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(sheet[0]))
        w.writeheader()
        w.writerows(sheet)
    (ROOT / "reports/heldout_blinded_key.json").write_text(json.dumps(key, indent=1, sort_keys=True) + "\n")
    (ROOT / "reports/m2.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: out[k] for k in ("dev", "heldout", "negative_checks", "passed")}, indent=1))
    raise SystemExit(0 if out["passed"] else 1)


if __name__ == "__main__":
    main()
