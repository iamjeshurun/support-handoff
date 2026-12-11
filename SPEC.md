# Support investigation and handoff (new) — target résumés: AI/FDE (lead), Health-tech

## One-line pitch
An agent that answers bounded support cases with verified citations, escalates explicitly when it can't, and writes a handoff the next person can continue without starting over.

## Stack (fixed, no substitutions)
Python 3.12, FastAPI, SQLite FTS5 (BM25) retrieval, Anthropic SDK behind a provider interface (Ollama for development runs), pytest.

## Corpus and cases
- Knowledge base: your own systems' docs, logs and issue history — InsightPulse and the Internship Discovery Tracker. Real, bounded, and you can grade it.
- `cases/cases.jsonl`: 40 cases `{id, question, gold_answer, gold_sources[], should_escalate, next_owner}`. Before development freeze 24 development and 16 held-out cases, balancing answerable and escalated cases in each split. Lock the rubric and preserve case IDs.

## Interfaces
- Tools (read-only): `search_docs(query)`, `read_doc(id, start, end)`, `search_logs(query, since, until)`, `get_ticket(id)`.
- One write tool, `reopen_ticket(id, reason)`, which requires human approval.
- Output: `{answer, citations: [{doc_id, start, end}], escalate, handoff: {open_question, tried[], evidence[], next_owner}}`
- Harness: step cap 8, token budget per case, every model and tool call logged to `traces/*.jsonl`.

## Milestones
- **M1: cases and baseline.** 40 graded cases plus a search-only baseline; record the retrieval baseline separately from the human search-only condition; the eval scores answer correctness by rubric and escalation precision/recall.
  Done when: `make m1` writes `reports/baseline.json`.
- **M2: agent with verified citations.** The citation checker rejects any citation whose span doesn't contain the supporting text. The agent cannot call `reopen_ticket` without approval.
  Done when: `make m2` passes, with valid span checks, 0 unapproved writes, and a blinded rubric report for semantic support and answer coverage on the held-out set. Include a real span that fails to support the claim and an always-escalate comparator.
- **M3: handoff.** For escalated cases, a fresh agent given only the handoff continues without re-asking facts the handoff already contains.
  Done when: `make m3` passes.
- **M4 (L3, needs people): reviewer study.** ColorStack reviewers, search vs assistant counterbalanced across matched cases so no one solves a case twice, blinded correctness grading, a second reviewer continues each handoff. Report accuracy, time and handoff completion with intervals.
  Done when: `make m4-analysis` computes results from `study/results.csv`.

## Schedule note
This week ships M1–M3, the study protocol (`study/PROTOCOL.md`) and, subject to availability, a pilot with 2 reviewers. Treat M1–M3 as stretch if the cross-service demo consumes the week. Recruit now; the full study runs when reviewers are available. Don't put study results on the résumé until they exist.

## Out of scope
Vector databases (add only if BM25 measurably misses), fine-tuning, a chat UI.

**Decision, 2026-12-11 (Akwasi):** BM25 measurably misses (held-out recall@5 0.63; 3 of 8 answerable held-out cases never retrieved), so a local vector store (Chroma, all-MiniLM-L6-v2) and BM25+vector hybrid retrieval are added and compared against BM25 in `reports/RAG.md`. The answering model is OpenAI or a local Ollama model behind the same Provider interface (an Anthropic provider can be added the same way). The citation checker and write gate are unchanged and apply to every backend.

## Interview story
- **Decision:** explicit escalation plus citation verification, instead of always answering.
- **Alternative rejected:** always answer with best-effort citations.
- **Failure that changed my mind:** count the unsupported citations before the checker existed.
- **Where it breaks:** span checking misses correct paraphrases; report its false rejections.
