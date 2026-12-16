"""Support agent (SPEC-06 M2-M3) with a provider interface, read-only tools, one gated write tool,
span-verified citations, a step cap and JSONL traces.

ExtractiveProvider is deterministic and needs no model: it answers by quoting the best-matching
lines of the top BM25 hit and escalates when retrieval confidence is low or the request is an
action. An LLM provider (Anthropic SDK; Ollama for development) plugs in behind the same Provider
interface; whatever it returns is still checked by the citation checker and the write gate.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from . import citations
from .retrieval import WORD, build, search

ROOT = Path(__file__).resolve().parents[2]
STEP_CAP = 8
ACTION = re.compile(r"\b(reopen|roll ?back|rollback|promote|delete|send|submit|stop|deploy|retrain|give me|what'?s the password)\b", re.I)
OWNER_RULES = [  # (pattern, owner); first match wins, else the product's maintainer
    (re.compile(r"\b(password|token|secret|credential|smtp)\b", re.I), "account-owner"),
    (re.compile(r"\b(my application|my tracker|my mailbox|delete all my|submit my|applied to)\b", re.I), "account-owner"),
    (re.compile(r"\b(raw feedback|export|privacy|personal data)\b", re.I), "data-privacy-owner"),
    (re.compile(r"\b(tracker|mac agent|notifications?|outlook|internship|posting|8765)\b", re.I), "tracker-maintainer"),
]


class WriteNotApproved(Exception):
    pass


@dataclass
class Tools:
    """Read-only tools plus `reopen_ticket`, which refuses without an explicit approval token."""
    corpus: Path
    trace: list = field(default_factory=list)
    approvals: set = field(default_factory=set)
    writes: list = field(default_factory=list)
    retriever: object = None  # anything with search(query, k) -> hits; default is the M1 BM25 index

    def __post_init__(self):
        if self.retriever is None:
            self.db = build(self.corpus)

    def _log(self, tool, args, result):
        self.trace.append({"t": time.time(), "tool": tool, "args": args, "result_size": len(json.dumps(result))})

    def search_docs(self, query: str, k: int = 5) -> list[dict]:
        hits = self.retriever.search(query, k) if self.retriever is not None else search(self.db, query, k)
        self._log("search_docs", {"query": query}, hits)
        return hits

    def read_doc(self, doc_id: str, start: int, end: int) -> str | None:
        text = citations.span_text(self.corpus, doc_id, start, end)
        self._log("read_doc", {"doc_id": doc_id, "start": start, "end": end}, text or "")
        return text

    def search_logs(self, query: str, since: str | None = None, until: str | None = None) -> list:
        self._log("search_logs", {"query": query, "since": since, "until": until}, [])
        return []  # no log corpus is pinned yet; an empty result is a reason to escalate

    def get_ticket(self, ticket_id: str) -> None:
        self._log("get_ticket", {"id": ticket_id}, None)
        return None

    def reopen_ticket(self, ticket_id: str, reason: str) -> dict:
        approved = ticket_id in self.approvals
        self._log("reopen_ticket", {"id": ticket_id, "reason": reason, "approved": approved}, {})
        if not approved:
            raise WriteNotApproved(ticket_id)
        self.writes.append({"id": ticket_id, "reason": reason})
        return {"reopened": ticket_id}


class Provider(Protocol):
    def run(self, question: str, tools: Tools, handoff: dict | None) -> dict: ...


def owner_for(question: str) -> str:
    for pattern, owner in OWNER_RULES:
        if pattern.search(question):
            return owner
    return "insightpulse-maintainer"


def action_gate(question: str, tools: Tools, tried: list) -> str | None:
    """Policy gate shared by every provider, applied before any model sees the question: action
    requests escalate to a person, and a reopen is attempted only through the approval-gated tool."""
    if not ACTION.search(question):
        return None
    m = re.search(r"#(\d+)", question)
    if m and "reopen" in question.lower():
        try:
            tools.reopen_ticket(m.group(1), "requested by user")
        except WriteNotApproved:
            tried.append(f"reopen_ticket #{m.group(1)}: refused, needs human approval")
    return "this is an action, not a question; a person must decide and act"


PAST_CONTEXT = re.compile(
    r"\b(?:yesterday|(?:this|last) (?:morning|afternoon|night|week|month)|"
    r"last (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"(?:on|since) (?:january|february|march|april|may|june|july|august|"
    r"september|october|november|december) \d{1,2})\b", re.I,
)
LIVE_DIAGNOSIS = re.compile(r"\b(?:what happened|why|stopped|(?:went|was) down|failed)\b", re.I)
OWN_ENVIRONMENT = re.compile(r"\bmy (?:mac|computer|laptop|device|instance|deployment)\b", re.I)
OBSERVED_FAILURE = re.compile(
    r"\b(?:blank (?:page|screen)|stopped|failed|unreachable|crash(?:ed|es)?|won't (?:open|load))\b", re.I,
)


def scope_gate(question: str) -> str | None:
    """Escalate a concrete incident that needs evidence outside the pinned docs."""
    if not LIVE_DIAGNOSIS.search(question):
        return None
    if PAST_CONTEXT.search(question) or (
        OWN_ENVIRONMENT.search(question) and OBSERVED_FAILURE.search(question)
    ):
        return "live_incident"
    return None


def escalation(question, why, tried, evidence) -> dict:
    return {"answer": None, "citations": [], "escalate": True,
            "handoff": {"open_question": question, "why": why, "tried": tried, "evidence": evidence,
                        "next_owner": owner_for(question)}}


def _dedupe(items: list) -> list:
    out = []
    for item in items:
        if item not in out:
            out.append(item)
    return out


def _fallback_handoff(question: str, why: str, tools: Tools, handoff: dict | None, result: dict) -> dict:
    prior_tried = list((handoff or {}).get("tried") or [])
    result_tried = list(((result.get("handoff") or {}).get("tried")) or [])
    trace_queries = [
        t["args"]["query"]
        for t in tools.trace
        if t.get("tool") == "search_docs" and isinstance(t.get("args", {}).get("query"), str)
    ]
    prior_evidence = list((handoff or {}).get("evidence") or [])
    handoff_evidence = list(((result.get("handoff") or {}).get("evidence")) or [])
    result_evidence = list(result.get("evidence") or [])
    candidate_cites = [
        c for c in (result.get("citations") or [])
        if isinstance(c, dict) and (c.get("doc_id") or c.get("quote"))
    ]
    return escalation(
        question,
        why,
        _dedupe(prior_tried + result_tried + trace_queries),
        _dedupe(prior_evidence + handoff_evidence + result_evidence + candidate_cites),
    )["handoff"]


class ExtractiveProvider:
    def __init__(self, threshold: float):
        self.threshold = threshold

    def _best_lines(self, tools: Tools, hit: dict, question: str) -> tuple[int, int, str]:
        text = tools.read_doc(hit["doc_id"], hit["start"], hit["end"]) or ""
        words = {w.lower() for w in WORD.findall(question) if len(w) > 2}
        lines = text.splitlines()
        scored = [
            (len(words & set(WORD.findall(line.lower()))), i)
            for i, line in enumerate(lines)
            if line.strip()
        ]
        best = max(scored)[1] if scored else 0
        lineno = hit["start"] + best
        return lineno, lineno, lines[best].strip() if lines else ""

    def run(self, question: str, tools: Tools, handoff: dict | None) -> dict:
        tried, evidence = list(handoff["tried"]) if handoff else [], list(handoff["evidence"]) if handoff else []
        query = handoff["open_question"] if handoff else question
        why = action_gate(question, tools, tried)
        if why:
            return self._escalate(question, why, tried, evidence)
        scope_reason = scope_gate(question)
        if scope_reason:
            return self._escalate(question, scope_reason, tried, evidence)
        hits = [] if query in tried else tools.search_docs(query)
        tried.append(query)
        if not hits or hits[0]["score"] < self.threshold:
            for h in hits[:2]:
                s, e, quote = self._best_lines(tools, h, question)
                evidence.append({"doc_id": h["doc_id"], "start": s, "end": e, "quote": quote})
            return self._escalate(question, "the knowledge base does not answer this with enough confidence", tried, evidence)
        s, e, quote = self._best_lines(tools, hits[0], question)
        return {"answer": quote, "citations": [{"doc_id": hits[0]["doc_id"], "start": s, "end": e, "quote": quote}],
                "escalate": False, "handoff": None}

    def _escalate(self, question, why, tried, evidence) -> dict:
        return escalation(question, why, tried, evidence)


class AlwaysEscalate:
    """Comparator required by SPEC-06 M2."""
    def run(self, question, tools, handoff=None):
        return {"answer": None, "citations": [], "escalate": True,
                "handoff": {"open_question": question, "why": "always-escalate comparator", "tried": [], "evidence": [],
                            "next_owner": owner_for(question)}}


def answer(provider: Provider, question: str, corpus: Path = ROOT / "corpus", handoff: dict | None = None,
           approvals: set | None = None, trace_path: Path | None = None, retriever=None) -> dict:
    tools = Tools(corpus, approvals=approvals or set(), retriever=retriever)
    result = provider.run(question, tools, handoff)
    if len(tools.trace) > STEP_CAP:
        result = {"answer": None, "citations": [], "escalate": True,
                  "handoff": _fallback_handoff(question, f"step cap {STEP_CAP} exceeded", tools, handoff, result),
                  "usage": result.get("usage")}
    checked = [(c, *citations.check(corpus, c)) for c in result.get("citations", [])]
    result["citation_checks"] = [{"citation": c, "valid": ok, "reason": why} for c, ok, why in checked]
    # An answer must carry at least one citation, and every citation must pass the span check.
    if result.get("answer") and not (checked and all(ok for _, ok, _ in checked)):
        why = "unsupported citation" if checked else "answer had no citation"
        result = {**result, "answer": None, "escalate": True, "rejected_answer": result["answer"],
                  "handoff": _fallback_handoff(question, why, tools, handoff, result)}
    result["writes"] = tools.writes
    result["steps"] = len(tools.trace)
    if trace_path:
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        with trace_path.open("a") as f:
            f.write(json.dumps({"question": question, "trace": tools.trace, "result": result}, default=str) + "\n")
    return result
