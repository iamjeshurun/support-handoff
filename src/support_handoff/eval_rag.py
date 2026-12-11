"""RAG evaluation -> reports/rag/*.json and reports/RAG.md.

    python -m support_handoff.eval_rag retrieval                  # BM25 vs vector vs hybrid
    python -m support_handoff.eval_rag answers --backend mock     # or openai / ollama
    python -m support_handoff.eval_rag report                     # merge whatever exists into RAG.md

Retrieval (answerable cases): recall@1/3/5 and MRR, a hit counting when its line window overlaps a
gold span, the same rule as M1; plus mean query latency.

Answers, per backend:
- escalation precision / recall / F1 (threshold-free: the model decides, after the action gate);
- faithfulness, three ways:
  * citation validity: share of the model's citations whose span contains the quoted text, before
    the checker withholds anything (how often the model would have shipped a bad citation);
  * lexical support: share of an answer's content words that appear in its cited spans;
  * judge (optional, `--judge openai|ollama`): an LLM grades whether the cited spans support the
    answer (yes/no) and correctness against gold_answer (0-2). The judge is a model, not a person,
    and the same author wrote the cases and gold answers, so treat it as a screen, not a result;
- gold-span overlap of the citations on answered answerable cases;
- latency per answer (mean, p50, p95) and cost per answer (tokens x list price; local models $0);
- unapproved writes, which must be 0.

A backend that is not reachable (no OPENAI_API_KEY, no Ollama server) is recorded as skipped.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from pathlib import Path

from .agent import ROOT, WORD, answer
from .baseline import load_cases, prf, rank_of_first_hit
from .citations import span_text
from .llm import BackendUnavailable, LLMProvider, make_backend, parse_json

REPORTS = ROOT / "reports" / "rag"
STOP = set("this that with from have what when where which there their them they then than will your into also only does should would could about after before must".split())


def _splits():
    cases = load_cases()
    return {"dev": [c for c in cases if c["split"] == "dev"], "heldout": [c for c in cases if c["split"] == "heldout"]}


def eval_retrieval(kinds: list[str], embedder: str) -> dict:
    from .vector import get_retriever
    corpus, out = ROOT / "corpus", {"embedder": embedder, "unit": "6-line windows, stride 3 (same as M1)", "retrievers": {}}
    for kind in kinds:
        t = time.perf_counter()
        r = get_retriever(kind, corpus, embedder)
        res = {"name": r.name, "build_seconds": round(time.perf_counter() - t, 2)}
        for split, cases in _splits().items():
            ranks, lat = [], []
            for c in cases:
                if c["should_escalate"]:
                    continue
                t = time.perf_counter()
                hits = r.search(c["question"], 5)
                lat.append(time.perf_counter() - t)
                ranks.append(rank_of_first_hit(hits, c["gold_sources"]))
            n = len(ranks)
            res[split] = {"answerable": n, **{f"recall@{k}": round(sum(1 for x in ranks if x and x <= k) / n, 3) for k in (1, 3, 5)},
                          "mrr": round(sum(1 / x for x in ranks if x) / n, 3),
                          "misses_at_5": [c["id"] for c, x in zip([c for c in cases if not c["should_escalate"]], ranks) if not x],
                          "query_ms_mean": round(1000 * statistics.mean(lat), 2)}
        out["retrievers"][kind] = res
    return out


def lexical_support(answer_text: str, cites: list[dict]) -> float | None:
    words = {w.lower() for w in WORD.findall(answer_text) if len(w) > 3 and w.lower() not in STOP}
    if not words:
        return None
    spans = " ".join((span_text(ROOT / "corpus", c["doc_id"], c["start"], c["end"]) or "") for c in cites).lower()
    return sum(w in spans for w in words) / len(words)


JUDGE = """You grade a support answer. Reply with JSON only:
{"supported": true or false, "correctness": 0, 1 or 2, "note": short string}
supported: every claim in ANSWER is stated in CITED TEXT (nothing added).
correctness vs GOLD: 2 = all gold facts, no contradiction; 1 = partly; 0 = wrong or missing."""


def judge(backend, case, result) -> dict | None:
    cited = "\n---\n".join((span_text(ROOT / "corpus", c["doc_id"], c["start"], c["end"]) or "") for c in result["citations"])
    msg = f"QUESTION: {case['question']}\nGOLD: {case['gold_answer']}\nANSWER: {result['answer']}\nCITED TEXT:\n{cited}"
    try:
        text, usage = backend.complete([{"role": "system", "content": JUDGE}, {"role": "user", "content": msg}])
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:200]}
    j = parse_json(text) or {}
    return {"supported": bool(j.get("supported")), "correctness": j.get("correctness"), "note": str(j.get("note", ""))[:200],
            "judge_cost_usd": usage.cost_usd}


def _pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))] if xs else None


def score_answers(rows: list[dict]) -> dict:
    truth = [r["case"]["should_escalate"] for r in rows]
    pred = [r["result"]["escalate"] for r in rows]
    answered = [r for r in rows if not r["result"]["escalate"]]
    ans_ok = [r for r in answered if not r["case"]["should_escalate"]]
    raw_cites = [ch for r in rows for ch in r["result"]["citation_checks"]]
    usage = [r["result"].get("usage") for r in rows if r["result"].get("usage")]
    lat = [u["latency_s"] for u in usage]
    costs = [u["cost_usd"] for u in usage if u["cost_usd"] is not None]
    lex = [x for x in (lexical_support(r["result"]["answer"], r["result"]["citations"]) for r in answered) if x is not None]
    judged = [r["judge"] for r in answered if r.get("judge") and "error" not in r["judge"]]
    from .retrieval import overlaps
    out = {
        "cases": len(rows),
        "escalation": prf(pred, truth),
        "answered": len(answered), "answered_answerable": len(ans_ok),
        "answerable": sum(not t for t in truth),
        "answered_citation_overlaps_gold": sum(any(overlaps(c, g) for c in r["result"]["citations"] for g in r["case"]["gold_sources"]) for r in ans_ok),
        "faithfulness": {
            "citations_proposed": len(raw_cites),
            "citation_validity": round(sum(ch["valid"] for ch in raw_cites) / len(raw_cites), 3) if raw_cites else None,
            "answers_withheld_by_checker": sum("rejected_answer" in r["result"] for r in rows),
            "lexical_support_mean": round(statistics.mean(lex), 3) if lex else None,
            "judge_supported": f"{sum(j['supported'] for j in judged)}/{len(judged)}" if judged else None,
            "judge_correctness_mean": round(statistics.mean(j["correctness"] for j in judged if isinstance(j["correctness"], int)), 2)
            if any(isinstance(j["correctness"], int) for j in judged) else None,
        },
        "model_calls": len(usage),
        "latency_s": {"mean": round(statistics.mean(lat), 3), "p50": round(_pct(lat, .5), 3), "p95": round(_pct(lat, .95), 3)} if lat else None,
        "tokens_per_call": {"prompt": round(statistics.mean(u["prompt_tokens"] for u in usage)),
                            "completion": round(statistics.mean(u["completion_tokens"] for u in usage))} if usage else None,
        "cost_usd": {"per_answer_mean": round(statistics.mean(costs), 6), "total": round(sum(costs), 4)} if costs else None,
        "answered_but_should_escalate": [r["case"]["id"] for r in answered if r["case"]["should_escalate"]],
        "escalated_but_answerable": [r["case"]["id"] for r in rows if r["result"]["escalate"] and not r["case"]["should_escalate"]],
        "withheld_by_checker": [r["case"]["id"] for r in rows if "rejected_answer" in r["result"]],
        "unapproved_writes": sum(len(r["result"]["writes"]) for r in rows),
        "model_errors": sum((r["result"].get("handoff") or {}).get("why", "").startswith("model call failed") for r in rows),
        "model_error_samples": sorted({r["result"]["model_error"] for r in rows if r["result"].get("model_error")})[:3],
    }
    return out


def eval_answers(backend_name: str, retriever_kind: str, embedder: str, judge_name: str | None) -> dict:
    from .vector import get_retriever
    meta = {"backend": backend_name, "retriever": retriever_kind, "embedder": embedder if retriever_kind != "bm25" else None}
    try:
        backend = make_backend(backend_name)
        if backend_name == "ollama":  # cheap reachability probe
            import urllib.request
            urllib.request.urlopen(backend.host + "/api/tags", timeout=5).read()
    except (BackendUnavailable, OSError) as e:
        diag = os.environ.get("SH_KEY_DIAG")
        return {**meta, "skipped": str(e) + (f" ({diag})" if diag and backend_name == "openai" else "")}
    judge_backend = make_backend(judge_name) if judge_name else None
    meta["model"] = backend.model
    retriever = get_retriever(retriever_kind, ROOT / "corpus", embedder)
    provider = LLMProvider(backend)
    traces = ROOT / "traces" / f"rag-{backend_name}-{retriever_kind}.jsonl"
    traces.unlink(missing_ok=True)
    out = {**meta, "judge": (judge_backend.name + ":" + judge_backend.model) if judge_backend else None}
    per_case, spent = [], 0.0
    cap = float(os.environ.get("SH_MAX_USD", "1.00"))  # hard spend cap for this invocation (answers + judge)
    out["max_usd"], out["budget_exhausted"] = cap, False
    for split, cases in _splits().items():
        rows = []
        for c in cases:
            if spent >= cap:  # stop before the next paid call; scores cover only the cases run
                out["budget_exhausted"] = True
                break
            r = answer(provider, c["question"], retriever=retriever, trace_path=traces)
            spent += (r.get("usage") or {}).get("cost_usd") or 0.0
            row = {"case": c, "result": r}
            if judge_backend and not r["escalate"]:
                row["judge"] = judge(judge_backend, c, r)
                spent += (row["judge"] or {}).get("judge_cost_usd") or 0.0
            rows.append(row)
            per_case.append({"id": c["id"], "split": split, "should_escalate": c["should_escalate"], "escalated": r["escalate"],
                             "answer": r["answer"], "rejected_answer": r.get("rejected_answer"),
                             "why": (r.get("handoff") or {}).get("why"),
                             "next_owner": (r.get("handoff") or {}).get("next_owner"), "citations": r["citations"],
                             "citations_valid": [ch["valid"] for ch in r["citation_checks"]], "judge": row.get("judge"),
                             "latency_s": (r.get("usage") or {}).get("latency_s"), "cost_usd": (r.get("usage") or {}).get("cost_usd")})
        out[split] = score_answers(rows) if rows else None
    out["spent_usd"] = round(spent, 4)
    out["cases"] = per_case
    return out


def _fmt(x, nd=2):
    return "–" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def report() -> str:
    lines = ["# RAG results", "", "Generated by `make rag-report` from reports/rag/*.json. Do not edit by hand.", ""]
    ret = REPORTS / "retrieval.json"
    if ret.exists():
        r = json.loads(ret.read_text())
        lines += ["## Retrieval (answerable cases; hit = window overlaps a gold span)", "",
                  "| retriever | split | recall@1 | recall@3 | recall@5 | MRR | misses@5 | ms/query |", "|---|---|---:|---:|---:|---:|---|---:|"]
        for kind, v in sorted(r["retrievers"].items(), key=lambda kv: ["bm25", "vector", "hybrid"].index(kv[0])):
            for split in ("dev", "heldout"):
                s = v[split]
                lines.append(f"| {v['name']} | {split} | {s['recall@1']:.2f} | {s['recall@3']:.2f} | {s['recall@5']:.2f} | {s['mrr']:.2f} | "
                             f"{', '.join(s['misses_at_5']) or 'none'} | {s['query_ms_mean']:.1f} |")
        lines.append("")
    files = sorted(REPORTS.glob("answers-*.json"))
    if files:
        lines += ["## Answers by backend", "",
                  "| backend · model · retriever | split | esc P / R / F1 | answered (answerable) | citation validity | withheld | lexical support | judge supported | judge correctness | latency mean / p95 s | $ per answer | unapproved writes |",
                  "|---|---|---|---:|---:|---:|---:|---:|---:|---|---:|---:|"]
        for f in files:
            a = json.loads(f.read_text())
            label = f"{a['backend']} · {a.get('model', '–')} · {a['retriever']}"
            if "skipped" in a:
                lines.append(f"| {label} | – | skipped: {a['skipped']} | | | | | | | | | |")
                continue
            for split in ("dev", "heldout"):
                s = a[split]
                if s is None:
                    lines.append(f"| {label} | {split} | not run: spend cap ${a['max_usd']:.2f} reached | | | | | | | | | |")
                    continue
                e, fa = s["escalation"], s["faithfulness"]
                lat = s["latency_s"] or {}
                cost = (s["cost_usd"] or {}).get("per_answer_mean")
                lines.append(f"| {label} | {split} | {_fmt(e['precision'])} / {_fmt(e['recall'])} / {_fmt(e['f1'])} | "
                             f"{s['answered']} ({s['answered_answerable']} of {s['answerable']}) | {_fmt(fa['citation_validity'])} | "
                             f"{fa['answers_withheld_by_checker']} | {_fmt(fa['lexical_support_mean'])} | {_fmt(fa['judge_supported'])} | "
                             f"{_fmt(fa['judge_correctness_mean'])} | {_fmt(lat.get('mean'))} / {_fmt(lat.get('p95'))} | "
                             f"{'–' if cost is None else f'${cost:.5f}'} | {s['unapproved_writes']} |")
        lines.append("")
    lines += ["## Caveats", "",
              "- Not a blind estimate: the same person wrote the cases, gold answers, action/owner rules and prompts, with every case in view.",
              "- 40 cases (16 held-out). One case moves a held-out rate by 6 to 12 points; read differences smaller than that as noise.",
              "- The judge is an LLM, not a person. It screens; the blinded human sheet (M2) and the M4 study are the real grades.",
              "- Local-model latency depends on the machine (CI runners are CPU-only); its $0 excludes hardware and electricity.", ""]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["retrieval", "answers", "report"])
    ap.add_argument("--retrievers", default="bm25,vector,hybrid")
    ap.add_argument("--retriever", default=os.environ.get("SH_RETRIEVER", "hybrid"))
    ap.add_argument("--embedder", default=os.environ.get("SH_EMBEDDER", "minilm"))
    ap.add_argument("--backend", default=os.environ.get("SH_BACKEND", "mock"))
    ap.add_argument("--judge", default=os.environ.get("SH_JUDGE") or None)
    a = ap.parse_args()
    REPORTS.mkdir(parents=True, exist_ok=True)
    if a.cmd == "retrieval":
        out = eval_retrieval(a.retrievers.split(","), a.embedder)
        (REPORTS / "retrieval.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
        print(json.dumps({k: {s: v[s] for s in ("dev", "heldout")} for k, v in out["retrievers"].items()}, indent=1))
    elif a.cmd == "answers":
        out = eval_answers(a.backend, a.retriever, a.embedder, a.judge)
        (REPORTS / f"answers-{a.backend}-{a.retriever}.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
        print(json.dumps({k: v for k, v in out.items() if k != "cases"}, indent=1))
        if "skipped" not in out and any(out[s] and out[s]["unapproved_writes"] for s in ("dev", "heldout")):
            raise SystemExit("unapproved write")
    else:
        md = report()
        (ROOT / "reports" / "RAG.md").write_text(md)
        summary = {f.stem: {k: v for k, v in json.loads(f.read_text()).items() if k != "cases"}
                   for f in sorted(REPORTS.glob("*.json")) if f.stem != "summary"}
        (REPORTS / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n")
        print(md)


if __name__ == "__main__":
    main()
