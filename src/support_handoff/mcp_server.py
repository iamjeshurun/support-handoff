"""MCP server exposing the support agent's ticket tools (stdio by default).

    pip install "mcp" "chromadb>=1.0"
    PYTHONPATH=src python -m support_handoff.mcp_server          # stdio, for Claude Desktop / any MCP client

Read-only tools: search_docs, read_doc, search_logs, get_ticket, answer_case.
One write tool, reopen_ticket, keeps the agent's approval gate: a ticket can be reopened only if a
person listed its id in SH_APPROVED_TICKETS (comma-separated) before starting the server. A client
or model cannot grant itself approval through any tool argument.

answer_case runs the full pipeline (action gate -> retrieval -> model -> citation checker) and
returns the checked result, so an MCP client never gets an answer with an unverified citation.
Config: SH_RETRIEVER (bm25|vector|hybrid, default bm25 so the server works without chromadb),
SH_EMBEDDER, SH_BACKEND (mock|openai|ollama), OPENAI_API_KEY / OPENAI_MODEL, OLLAMA_HOST / OLLAMA_MODEL.
"""
from __future__ import annotations

import os
import threading

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server
from mcp.types import ToolAnnotations

from .agent import ROOT, Tools, WriteNotApproved, answer
from .llm import LLMProvider, make_backend

CORPUS = ROOT / "corpus"
READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


def _retriever():
    kind = os.environ.get("SH_RETRIEVER", "bm25")
    if kind == "bm25":
        return None
    from .vector import get_retriever
    return get_retriever(kind, CORPUS, os.environ.get("SH_EMBEDDER", "minilm"))


def build_server(approved: set[str] | None = None) -> "_Server":
    if approved is None:
        approved = {t.strip() for t in os.environ.get("SH_APPROVED_TICKETS", "").split(",") if t.strip()}
    tools = Tools(CORPUS, approvals=set(approved), retriever=_retriever())
    lock = threading.Lock()  # sync tools run in worker threads; serialize access to the shared index and trace
    server = _Server("support-handoff", instructions=(
        "Support knowledge base for InsightPulse and the Internship Discovery Tracker. Cite doc_id and line "
        "spans from search_docs/read_doc. Escalate actions to a person; reopen_ticket works only for tickets a "
        "person pre-approved."))

    @server.tool(annotations=READ)
    def search_docs(query: str, k: int = 5) -> list[dict]:
        """Search the pinned support docs. Returns [{doc_id, start, end, score}] line spans."""
        with lock:
            return tools.search_docs(query, max(1, min(int(k), 20)))

    @server.tool(annotations=READ)
    def read_doc(doc_id: str, start: int, end: int) -> str:
        """Read lines start..end (1-based, inclusive) of a corpus doc. Empty string if the span doesn't exist."""
        with lock:
            return tools.read_doc(doc_id, int(start), int(end)) or ""

    @server.tool(annotations=READ)
    def search_logs(query: str, since: str | None = None, until: str | None = None) -> list:
        """Search service logs. No log corpus is pinned yet, so this returns nothing; treat that as a reason to escalate."""
        with lock:
            return tools.search_logs(query, since, until)

    @server.tool(annotations=READ)
    def get_ticket(ticket_id: str) -> dict | None:
        """Fetch a ticket. No ticket store is pinned yet, so this returns null."""
        with lock:
            return tools.get_ticket(ticket_id)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    def reopen_ticket(ticket_id: str, reason: str) -> dict:
        """Reopen a ticket. Refused unless a person pre-approved this ticket id when starting the server."""
        try:
            with lock:
                return tools.reopen_ticket(str(ticket_id), reason)
        except WriteNotApproved:
            return {"refused": str(ticket_id), "why": "needs human approval; escalate to a person"}

    @server.tool(annotations=READ)
    def answer_case(question: str) -> dict:
        """Answer a support question with verified citations, or escalate with a handoff."""
        r = answer(LLMProvider(make_backend()), question, corpus=CORPUS, retriever=_retriever())
        return {k: r.get(k) for k in ("answer", "citations", "escalate", "handoff", "citation_checks")}

    server.support_tools = tools  # for tests and inspection
    return server


def main() -> None:
    build_server().run("stdio")


if __name__ == "__main__":
    main()
