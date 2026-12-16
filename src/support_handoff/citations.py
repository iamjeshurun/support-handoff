"""Citation checker (SPEC-06 M2): a citation counts only if its line span contains the quoted
supporting text (whitespace- and case-normalized). Paraphrases are rejected; report those as false
rejections rather than loosening the check silently."""
from __future__ import annotations

import re
from pathlib import Path


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _is_trivial_quote(quote: str) -> bool:
    return len(re.sub(r"\s+", "", quote)) < 4 or len(re.findall(r"[A-Za-z0-9]+", quote)) < 2


def span_text(corpus: Path, doc_id: str, start: int, end: int) -> str | None:
    if not isinstance(doc_id, str):
        return None
    path = corpus / doc_id
    if not path.resolve().is_relative_to(corpus.resolve()) or not path.is_file():
        return None
    lines = path.read_text(encoding="utf-8").splitlines()
    if not 1 <= start <= end <= len(lines):
        return None
    return "\n".join(lines[start - 1:end])


def check(corpus: Path, citation: dict) -> tuple[bool, str]:
    raw_start, raw_end = citation.get("start", 0), citation.get("end", 0)
    if isinstance(raw_start, bool) or isinstance(raw_end, bool):
        return False, "invalid span bounds"
    try:
        start = int(raw_start)
        end = int(raw_end)
    except (TypeError, ValueError):
        return False, "invalid span bounds"
    text = span_text(corpus, citation.get("doc_id", ""), start, end)
    if text is None:
        return False, "span does not exist"
    quote = citation.get("quote", "")
    if not isinstance(quote, str) or not quote.strip():
        return False, "no supporting quote"
    if _is_trivial_quote(quote):
        return False, "quote too short to verify"
    if _norm(quote) not in _norm(text):
        return False, "span does not contain the quoted text"
    return True, "ok"
