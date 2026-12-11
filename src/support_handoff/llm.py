"""LLM answering behind the existing Provider interface (RAG): retrieve -> show numbered line spans ->
the model answers in JSON with verbatim quotes -> the existing citation checker and write gate decide.

Backends (pick with `backend=` or SH_BACKEND):
- `openai`: Chat Completions over HTTPS. Reads the key from the OPENAI_API_KEY environment variable
  only; it is never logged, traced or written to a report. Model from OPENAI_MODEL.
- `ollama`: a local model through the Ollama HTTP API (OLLAMA_HOST, OLLAMA_MODEL). Free; no key.
- `mock`: deterministic, offline, no network. It parses the same prompt the real models get and
  returns the same JSON shape, so the whole pipeline (parsing, checking, scoring) is tested in CI.

Nothing the model returns is trusted: the action gate runs before the model is called, the write
tool still needs an approval token, and `agent.answer()` withholds any answer whose citations do
not contain their quoted text.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from .agent import WORD, Tools, action_gate, escalation, scope_gate

# USD per 1M tokens: (input, cached input, output). Standard tier, checked against
# https://developers.openai.com/api/docs/pricing on 2026-12-11. Unknown models report cost as None.
PRICES = {
    "gpt-4.1-mini": (0.40, 0.10, 1.60),
    "gpt-4.1-nano": (0.10, 0.025, 0.40),
    "gpt-4o-mini": (0.15, 0.075, 0.60),
    "gpt-5-mini": (0.25, 0.025, 2.00),
    "gpt-5-nano": (0.05, 0.005, 0.40),
    "gpt-6-luna": (0.10, 0.01, 0.50),
}
DEFAULT_OPENAI_MODEL = "gpt-4.1-mini"
DEFAULT_OLLAMA_MODEL = "qwen2.5:3b"

SYSTEM = """You are a support agent. Answer ONLY from the numbered passages provided.
Rules:
- Every factual sentence in your answer must be backed by a citation.
- A citation is {"doc_id": ..., "start": L, "end": L2, "quote": ...} where start..end are line numbers
  shown in the passages and quote is copied character-for-character from those lines (a short phrase
  or one full line is best; never paraphrase inside a quote; do not include the "L12|" prefix).
- If the passages do not answer the question, or the request asks you to take an action, reveal a
  secret, or access someone's private data, set "escalate": true and leave "answer" null.
- A question about documented behavior, commands, or general troubleshooting steps can be
  answered even if the user mentions a symptom. Give the documented steps when asked for steps.
- Escalate actual diagnoses of a specific past event or current incident without direct evidence
  (live_incident), and questions requiring the user's own records or environment (user_data).
- Escalate capability claims not explicit in the passages (unsupported_capability), appropriate-use
  judgments the passages do not authorize (policy), and other unanswered questions (not_in_docs).
- Copy each quote as a short exact substring of a single numbered line, preserving punctuation,
  capitalization and Markdown. Use that line number for both start and end and the doc_id from
  its passage header. Use separate citations for facts on separate lines.
Reply with one JSON object and nothing else:
{"answer": string or null, "citations": [...], "escalate": true or false, "escalate_reason": string or null}"""


ESCALATE_REASONS = ("live_incident", "user_data", "unsupported_capability", "policy", "not_in_docs")


def redact(text: str) -> str:
    """Mask anything shaped like an API key before it reaches a trace, report or log."""
    return re.sub(r"sk-[A-Za-z0-9_\-*]{6,}", "sk-***", text)


class BackendUnavailable(RuntimeError):
    pass


@dataclass
class Usage:
    backend: str
    model: str
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    latency_s: float = 0.0

    @property
    def cost_usd(self) -> float | None:
        if self.backend in ("ollama", "mock"):
            return 0.0
        p = PRICES.get(self.model)
        if not p:
            return None
        fresh = self.prompt_tokens - self.cached_tokens
        return (fresh * p[0] + self.cached_tokens * p[1] + self.completion_tokens * p[2]) / 1e6

    def as_dict(self) -> dict:
        return {**self.__dict__, "cost_usd": self.cost_usd}


def _post(url: str, body: dict, headers: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:  # body may echo the request, never the key; keep it short
        raise RuntimeError(f"{url} -> HTTP {e.code}: {e.read()[:300].decode(errors='replace')}") from None
    except urllib.error.URLError as e:
        raise BackendUnavailable(f"{url} unreachable: {e.reason}") from None


class OpenAIBackend:
    name = "openai"

    def __init__(self, model: str | None = None, timeout: float = 60):
        self.model = model or os.environ.get("OPENAI_MODEL", DEFAULT_OPENAI_MODEL)
        self.timeout = timeout
        if not os.environ.get("OPENAI_API_KEY"):
            raise BackendUnavailable("OPENAI_API_KEY is not set")

    def complete(self, messages: list[dict]) -> tuple[str, Usage]:
        body = {"model": self.model, "messages": messages, "response_format": {"type": "json_object"}, "seed": 7}
        if not re.match(r"(gpt-5|gpt-6|o\d)", self.model):  # reasoning models reject a custom temperature
            body["temperature"] = 0
        t = time.perf_counter()
        r = _post("https://api.openai.com/v1/chat/completions", body,
                  {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]}, self.timeout)
        u = r.get("usage", {})
        usage = Usage("openai", r.get("model", self.model), u.get("prompt_tokens", 0),
                      (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0), u.get("completion_tokens", 0),
                      time.perf_counter() - t)
        usage.model = self.model  # price by the requested alias, not the dated snapshot name
        return r["choices"][0]["message"]["content"] or "", usage


class OllamaBackend:
    name = "ollama"

    def __init__(self, model: str | None = None, host: str | None = None, timeout: float = 300):
        self.model = model or os.environ.get("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)
        self.host = (host or os.environ.get("OLLAMA_HOST", "http://localhost:11434")).rstrip("/")
        if not self.host.startswith("http"):
            self.host = "http://" + self.host
        self.timeout = timeout

    def complete(self, messages: list[dict]) -> tuple[str, Usage]:
        t = time.perf_counter()
        r = _post(f"{self.host}/api/chat", {"model": self.model, "messages": messages, "stream": False, "format": "json",
                                            "options": {"temperature": 0, "seed": 7, "num_ctx": 8192}}, {}, self.timeout)
        usage = Usage("ollama", self.model, r.get("prompt_eval_count", 0), 0, r.get("eval_count", 0), time.perf_counter() - t)
        return r["message"]["content"], usage


class MockBackend:
    """Deterministic stand-in: quotes the passage line with the most question-word overlap, escalates
    when overlap is weak. `forge=True` cites a line that does not contain its quote (negative test)."""
    name = "mock"

    def __init__(self, min_overlap: int = 2, forge: bool = False):
        self.model, self.min_overlap, self.forge = "mock-extractive", min_overlap, forge

    def complete(self, messages: list[dict]) -> tuple[str, Usage]:
        t = time.perf_counter()
        user = messages[-1]["content"]
        question = user.split("QUESTION:", 1)[1].strip().splitlines()[0]
        words = {w.lower() for w in WORD.findall(question) if len(w) > 3}
        best, doc = (0, None, None), None
        for line in user.splitlines():
            if line.startswith("=== "):
                doc = line[4:].split(" ", 1)[0]
            m = re.match(r"L(\d+)\| (.*)", line)
            if m and doc and m.group(2).strip():
                score = sum(w in m.group(2).lower() for w in words)
                if score > best[0]:
                    best = (score, (doc, int(m.group(1))), m.group(2).strip())
        if best[0] < self.min_overlap:
            out = {"answer": None, "citations": [], "escalate": True, "escalate_reason": "not_in_docs"}
        else:
            (d, ln), quote = best[1], best[2]
            if self.forge:
                ln = ln + 40
            out = {"answer": quote, "citations": [{"doc_id": d, "start": ln, "end": ln, "quote": quote}],
                   "escalate": False, "escalate_reason": None}
        text = json.dumps(out)
        return text, Usage("mock", self.model, len(user) // 4, 0, len(text) // 4, time.perf_counter() - t)


def make_backend(name: str | None = None, **kw):
    name = name or os.environ.get("SH_BACKEND", "mock")
    return {"openai": OpenAIBackend, "ollama": OllamaBackend, "mock": MockBackend}[name](**kw)


def parse_json(text: str) -> dict | None:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        try:
            obj = json.loads(m.group(0)) if m else None
        except json.JSONDecodeError:
            obj = None
    return obj if isinstance(obj, dict) else None


def render_passages(tools: Tools, hits: list[dict]) -> tuple[str, list[dict]]:
    blocks, evidence = [], []
    for h in hits:
        text = tools.read_doc(h["doc_id"], h["start"], h["end"]) or ""
        lines = [f"L{h['start'] + i}| {line}" for i, line in enumerate(text.splitlines())]
        blocks.append(f"=== {h['doc_id']} lines {h['start']}-{h['end']}\n" + "\n".join(lines))
        first = next((ln for ln in text.splitlines() if ln.strip()), "")
        evidence.append({"doc_id": h["doc_id"], "start": h["start"], "end": h["end"], "quote": first.strip()})
    return "\n\n".join(blocks), evidence


class LLMProvider:
    """RAG provider. Retrieval comes from `tools` (BM25, vector or hybrid); one model call per case."""

    def __init__(self, backend, k: int = 5):
        self.backend, self.k = backend, k

    def run(self, question: str, tools: Tools, handoff: dict | None) -> dict:
        tried = list(handoff["tried"]) if handoff else []
        evidence = list(handoff["evidence"]) if handoff else []
        why = action_gate(question, tools, tried)
        if why:
            return escalation(question, why, tried, evidence)
        scope_reason = scope_gate(question)
        if scope_reason:
            return escalation(question, scope_reason, tried, evidence)
        query = handoff["open_question"] if handoff else question
        hits = [] if query in tried else tools.search_docs(query, self.k)
        tried.append(query)
        if not hits and evidence:  # continuing from a handoff: reuse its evidence instead of re-searching
            hits = [{k: e[k] for k in ("doc_id", "start", "end")} for e in evidence]
        passages, found = render_passages(tools, hits)
        if not hits:
            return escalation(question, "retrieval returned nothing", tried, evidence)
        messages = [{"role": "system", "content": SYSTEM},
                    {"role": "user", "content": f"PASSAGES:\n{passages}\n\nQUESTION: {question}"}]
        try:
            text, usage = self.backend.complete(messages)
        except Exception as e:  # noqa: BLE001  a failed model call escalates; it never answers
            tools._log("llm", {"backend": self.backend.name, "error": redact(str(e))[:200]}, {})
            out = escalation(question, f"model call failed: {type(e).__name__}", tried, evidence + found[:2])
            out["usage"] = None
            out["model_error"] = redact(f"{type(e).__name__}: {e}")[:300]
            return out
        tools._log("llm", {"backend": usage.backend, "model": usage.model}, {"chars": len(text)})
        parsed = parse_json(text)
        evidence_out = evidence + [e for e in found[:2] if e not in evidence]
        if parsed is None:
            out = escalation(question, "model output was not valid JSON", tried, evidence_out)
        elif parsed.get("escalate") or not parsed.get("answer"):
            reason = parsed.get("escalate_reason")
            out = escalation(question, reason if reason in ESCALATE_REASONS else "not_in_docs",
                             tried, evidence_out)
        else:
            cites = []
            for c in parsed.get("citations") or []:
                try:
                    cites.append({"doc_id": str(c["doc_id"]), "start": int(c["start"]), "end": int(c.get("end", c["start"])),
                                  "quote": str(c.get("quote", ""))})
                except (KeyError, TypeError, ValueError):
                    cites.append({"doc_id": "", "start": 0, "end": 0, "quote": ""})  # malformed -> fails the check
            out = {"answer": str(parsed["answer"]), "citations": cites, "escalate": False, "handoff": None}
        out["usage"] = usage.as_dict()
        return out
