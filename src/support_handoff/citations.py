"""Citation checker (SPEC-06 M2): a citation counts only if its line span contains the quoted
supporting text (whitespace- and case-normalized). Paraphrases are rejected; report those as false
rejections rather than loosening the check silently."""
from __future__ import annotations

import re
from pathlib import Path


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def span_text(corpus: Path, doc_id: str, start: int, end: int) -> str | None:
    path = corpus / doc_id
    if not path.resolve().is_relative_to(corpus.resolve()) or not path.is_file():
        return None
    lines = path.read_text(encoding="utf-8").splitlines()
    if not 1 <= start <= end <= len(lines):
        return None
    return "\n".join(lines[start - 1:end])


def check(corpus: Path, citation: dict) -> tuple[bool, str]:
    text = span_text(corpus, citation.get("doc_id", ""), int(citation.get("start", 0)), int(citation.get("end", 0)))
    if text is None:
        return False, "span does not exist"
    quote = citation.get("quote", "")
    if not quote.strip():
        return False, "no supporting quote"
    if _norm(quote) not in _norm(text):
        return False, "span does not contain the quoted text"
    return True, "ok"
