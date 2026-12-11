import asyncio
import json

import pytest

pytest.importorskip("mcp")
from support_handoff.mcp_server import build_server  # noqa: E402


def _call(server, name, args):
    """Normalize call_tool output across mcp 1.x (content, structured) and 2.x (CallToolResult)."""
    out = asyncio.run(server.call_tool(name, args))
    structured = out[1] if isinstance(out, tuple) else getattr(out, "structured_content", None)
    if isinstance(structured, dict):
        return structured.get("result", structured) if set(structured) == {"result"} else structured
    blocks = out[0] if isinstance(out, tuple) else out.content
    text = "".join(getattr(b, "text", "") for b in blocks)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def test_tools_listed_with_read_only_hints():
    server = build_server(approved=set())
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert set(tools) == {"search_docs", "read_doc", "search_logs", "get_ticket", "reopen_ticket", "answer_case"}
    ro = lambda t: getattr(t.annotations, "read_only_hint", None) or getattr(t.annotations, "readOnlyHint", None)
    assert ro(tools["search_docs"]) and not ro(tools["reopen_ticket"])


def test_search_and_read_through_mcp():
    server = build_server(approved=set())
    hits = _call(server, "search_docs", {"query": "back up the SQLite volume restoration quarterly", "k": 3})
    assert hits and hits[0]["doc_id"] == "insightpulse/docs/runbook.md"
    assert "restoration quarterly" in _call(server, "read_doc", {"doc_id": "insightpulse/docs/runbook.md", "start": 40, "end": 41})


def test_reopen_is_refused_without_preapproval_and_allowed_with_it():
    server = build_server(approved=set())
    r = _call(server, "reopen_ticket", {"ticket_id": "482", "reason": "x"})
    assert r["refused"] == "482" and server.support_tools.writes == []
    ok = build_server(approved={"482"})
    assert _call(ok, "reopen_ticket", {"ticket_id": "482", "reason": "x"}) == {"reopened": "482"}


def test_answer_case_returns_checked_result(monkeypatch):
    monkeypatch.setenv("SH_BACKEND", "mock")
    r = _call(build_server(approved=set()), "answer_case",
              {"question": "When should the SQLite volume be backed up and its restoration tested?"})
    assert r["answer"] and all(c["valid"] for c in r["citation_checks"])
    e = _call(build_server(approved=set()), "answer_case", {"question": "Promote the shadow model to production."})
    assert e["escalate"] and e["answer"] is None
