"""Search-only retrieval baseline (SPEC-06 M1): SQLite FTS5 BM25 over line windows of the corpus."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

WINDOW, STRIDE = 6, 3
WORD = re.compile(r"[A-Za-z0-9_]+")


def chunks(corpus: Path):
    for path in sorted(corpus.rglob("*.md")):
        doc_id = str(path.relative_to(corpus))
        lines = path.read_text(encoding="utf-8").splitlines()
        for start in range(0, max(len(lines), 1), STRIDE):
            end = min(start + WINDOW, len(lines))
            yield doc_id, start + 1, end, "\n".join(lines[start:end])
            if end == len(lines):
                break


def build(corpus: Path) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:", check_same_thread=False)  # MCP runs sync tools in worker threads
    db.execute("CREATE VIRTUAL TABLE chunks USING fts5(doc_id UNINDEXED, start UNINDEXED, end UNINDEXED, body, tokenize='porter')")
    db.executemany("INSERT INTO chunks VALUES (?,?,?,?)", chunks(corpus))
    return db


def search(db: sqlite3.Connection, query: str, k: int = 5) -> list[dict]:
    terms = sorted({w.lower() for w in WORD.findall(query) if len(w) > 2})
    if not terms:
        return []
    match = " OR ".join(f'"{t}"' for t in terms)
    rows = db.execute("SELECT doc_id, start, end, bm25(chunks) FROM chunks WHERE chunks MATCH ? ORDER BY bm25(chunks) LIMIT ?",
                      (match, k)).fetchall()
    # FTS5 bm25() is lower-is-better; report a positive relevance score.
    return [{"doc_id": d, "start": int(s), "end": int(e), "score": -float(b)} for d, s, e, b in rows]


def overlaps(hit: dict, gold: dict) -> bool:
    return hit["doc_id"] == gold["doc_id"] and hit["start"] <= gold["end"] and gold["start"] <= hit["end"]
