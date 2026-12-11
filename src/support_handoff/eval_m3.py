"""SPEC-06 M3: for every case the agent escalates, a fresh agent receives only the handoff and
continues. Measured per case: searches that repeat a query already listed in handoff.tried
(re-asked facts), whether the handoff's evidence and owner are carried forward, and whether the
handoff has every required field. A continuation that ignores the handoff is the comparator, to
show the measure can fail. -> reports/m3.json
"""
from __future__ import annotations

import json

from .agent import ROOT, ExtractiveProvider, Tools
from .baseline import choose_threshold, load_cases
from .retrieval import build

REQUIRED = {"open_question", "why", "tried", "evidence", "next_owner"}


def continue_from(provider, handoff, use_handoff=True):
    tools = Tools(ROOT / "corpus")
    result = provider.run(handoff["open_question"], tools, handoff if use_handoff else None)
    queries = [t["args"]["query"] for t in tools.trace if t["tool"] == "search_docs"]
    repeated = sum(q in handoff["tried"] for q in queries)
    carried = result.get("handoff") or {}
    return {"repeated_queries": repeated, "searches": len(queries),
            "evidence_carried": all(e in carried.get("evidence", []) for e in handoff["evidence"]) if carried else None,
            "owner_kept": carried.get("next_owner") == handoff["next_owner"] if carried else None}


def main() -> None:
    cases = load_cases()
    dev = [c for c in cases if c["split"] == "dev"]
    provider = ExtractiveProvider(choose_threshold(dev, build(ROOT / "corpus")))
    rows = []
    for c in cases:
        first = provider.run(c["question"], Tools(ROOT / "corpus"), None)
        if not first["escalate"]:
            continue
        h = first["handoff"]
        rows.append({"id": c["id"], "split": c["split"], "complete_handoff": REQUIRED <= set(h),
                     "with_handoff": continue_from(provider, h), "ignoring_handoff": continue_from(provider, h, False)})
    agg = lambda key, f: sum(f(r[key]) for r in rows)
    out = {"escalated_cases": len(rows),
           "complete_handoffs": sum(r["complete_handoff"] for r in rows),
           "with_handoff": {"repeated_queries": agg("with_handoff", lambda x: x["repeated_queries"]),
                            "evidence_carried": agg("with_handoff", lambda x: bool(x["evidence_carried"])),
                            "owner_kept": agg("with_handoff", lambda x: bool(x["owner_kept"]))},
           "ignoring_handoff": {"repeated_queries": agg("ignoring_handoff", lambda x: x["repeated_queries"])},
           "rows": rows}
    out["passed"] = (out["complete_handoffs"] == len(rows) and out["with_handoff"]["repeated_queries"] == 0
                     and out["with_handoff"]["evidence_carried"] == len(rows) and out["with_handoff"]["owner_kept"] == len(rows)
                     and out["ignoring_handoff"]["repeated_queries"] > 0)
    (ROOT / "reports/m3.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))
    raise SystemExit(0 if out["passed"] else 1)


if __name__ == "__main__":
    main()
