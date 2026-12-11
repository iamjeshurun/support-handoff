# Support investigation and handoff · status

## M1 · cases and baseline: drafted, awaiting Akwasi's review of the cases (December 11, 2026)

- **Corpus:** 16 Markdown docs, pinned in corpus/ with sha256 in corpus/MANIFEST.json. Sources are InsightPulse origin/main (README and docs/) and the Internship Discovery Tracker (README and docs/ENGINEERING_LOG.md).
- **cases/cases.jsonl:** 40 cases, each with id, question, gold_answer, gold_sources (doc_id plus line span), should_escalate and next_owner, all marked `draft-for-review`.
  - Dev has 24 cases (16 answerable, 8 escalate); held-out has 16 (8 and 8).
  - **Review point:** dev is 2:1 answerable, not balanced. Either swap 4 dev answerable cases for escalations, or accept it.
  - cases/RUBRIC.md holds the grading rubric (0–2 correctness, escalation precision/recall, owner match).
- **Retrieval baseline (`make m1` → reports/baseline.json):** SQLite FTS5 BM25, porter tokenizer, 6-line windows. The escalation threshold on the top score was chosen on dev only.

| split | recall@1 | recall@3 | recall@5 | MRR | escalation P / R / F1 |
|---|---:|---:|---:|---:|---|
| dev | 0.75 | 0.81 | 0.81 | 0.77 | 0.58 / 0.88 / 0.70 |
| held-out | 0.63 | 0.63 | 0.63 | 0.63 | 0.56 / 0.63 / 0.59 |

The retrieval baseline produces no answer text, so its rubric correctness is recorded as not applicable. The human search-only condition belongs to the M4 study. `make test`: 4 pytest tests pass. This ran on Python 3.13; the spec targets 3.12.

Next: Akwasi reviews and locks the cases and rubric. Then M2 (agent with span-verified citations).
