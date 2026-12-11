# Support investigation and handoff · status

## M1 · cases and baseline: drafted, awaiting Akwasi's review of the cases (December 11, 2026)

- **Corpus:** 16 Markdown docs, pinned in corpus/ with sha256 in corpus/MANIFEST.json. Sources are InsightPulse origin/main (README and docs/) and the Internship Discovery Tracker (README and docs/ENGINEERING_LOG.md).
- **cases/cases.jsonl:** 40 cases, each with id, question, gold_answer, gold_sources (doc_id plus line span), should_escalate and next_owner, all marked `draft-for-review`.
  - Dev has 24 cases (12 answerable, 12 escalate); held-out has 16 (8 and 8).
  - On Akwasi's decision of 2026-12-11, dev cases C04, C08, C11 and C14 were turned from answerable into escalation cases, keeping their IDs. Each carries a dated note.
  - cases/RUBRIC.md holds the grading rubric (0–2 correctness, escalation precision/recall, owner match).
- **Retrieval baseline (`make m1` → reports/baseline.json):** SQLite FTS5 BM25, porter tokenizer, 6-line windows. The escalation threshold on the top score was chosen on dev only.

| split | recall@1 | recall@3 | recall@5 | MRR | escalation P / R / F1 |
|---|---:|---:|---:|---:|---|
| dev | 0.83 | 0.83 | 0.83 | 0.83 | 0.73 / 0.92 / 0.81 |
| held-out | 0.63 | 0.63 | 0.63 | 0.63 | 0.56 / 0.63 / 0.59 |

The retrieval baseline produces no answer text, so its rubric correctness is recorded as not applicable. The human search-only condition belongs to the M4 study. `make test`: 4 pytest tests pass. This ran on Python 3.13; the spec targets 3.12.

The escalation threshold (top score 12.29) is still chosen on dev only; held-out results are unchanged by the rebalance. Next: Akwasi reviews and locks the cases and rubric. Then M2 (agent with span-verified citations).

## M2 · agent with verified citations: harness done; deterministic provider only (December 11, 2026)

- **Agent** (src/support_handoff/agent.py):
  - It sits behind a `Provider` interface. The only provider so far is `ExtractiveProvider`: it quotes the best-matching lines of the top BM25 hit, escalates below the dev-chosen threshold, and escalates action requests. **No LLM is wired in yet**; no API key has been provided.
  - Tools: `search_docs`, `read_doc`, `search_logs` and `get_ticket` are read-only. No logs or tickets are pinned, so the last two return nothing. `reopen_ticket` raises unless an approval token is given.
  - There is a step cap of 8, and every tool call is traced to traces/*.jsonl.
- **Checker:** a citation is valid only if its line span contains the quoted text. An answer with any invalid citation is withheld and escalated.

`make m2` passed (reports/m2.json):
- **Negative checks:**
  - a real runbook span that does not contain the claim is rejected, and the right span is accepted;
  - a provider that forges such a citation has its answer withheld;
  - reopen without approval writes nothing, and with approval writes exactly once.
- **Results:**

| split | system | escalation P / R / F1 | answerable answered | citation overlaps gold | invalid citations | unapproved writes |
|---|---|---|---:|---:|---:|---:|
| dev | agent | 0.75 / 1.00 / 0.86 | 8 of 12 | 5 | 0 | 0 |
| dev | always-escalate | 0.50 / 1.00 / 0.67 | 0 | – | 0 | 0 |
| held-out | agent | 0.64 / 0.88 / 0.74 | 4 of 8 | 3 | 0 | 0 |
| held-out | always-escalate | 0.50 / 1.00 / 0.67 | 0 | – | 0 | 0 |

- next_owner matched on every correctly flagged escalation (dev 12/12, held-out 7/7).
- **Not yet graded:** semantic support and answer coverage. reports/heldout_blinded.csv is the blinded A/B sheet for a human grader; the key is in a separate file.

**Leakage, stated plainly:** I wrote the 40 cases, then the agent's action and owner rules. The rules (for example "password", "delete", "promote", "outlook") were written with every case in view, held-out included. The held-out numbers above are therefore **not** a blind estimate. A fair held-out test needs new cases written by someone else, or freezing the rules before writing fresh held-out cases. One held-out action request ("Roll … back …") is still missed, and I deliberately did not patch the rule for it.

## M3 · handoff: done for the deterministic provider (December 11, 2026)

`make m3` (src/support_handoff/eval_m3.py → reports/m3.json) passed. The agent escalated 27 of the 40 cases.
- All 27 handoffs carry open_question, why, tried, evidence and next_owner.
- **Continuing from the handoff alone**, a fresh agent repeated 0 queries already listed under `tried`. It carried forward the evidence in 27/27 and kept the owner in 27/27.
- **Comparator:** a fresh agent that ignores the handoff repeated 17 queries, so the measure can fail.

Limit: with the extractive provider, not re-asking is largely by construction. The meaningful test is the same harness with an LLM provider, which is not wired in yet. `make test`: 8 pass.

## RAG · vector/hybrid retrieval and LLM answers (December 11, 2026)

Akwasi approved adding a vector store because BM25 measurably misses (held-out recall@5 0.62). Full tables: reports/RAG.md. They were produced by the "RAG eval" workflow on PR 4: OpenAI on run 48729363994 (head 8bfc7c7), and Ollama on run 48721586435. Per-case detail is in each run's artifacts.

- **Retrieval** (answerable cases, same 6-line windows as M1). Hybrid (BM25 + all-MiniLM-L6-v2 in Chroma, reciprocal-rank fusion) raises recall@5 from 0.83 to 0.92 on dev and from 0.62 to 0.75 on held-out. Vector alone is worse at rank 1 (0.25), and hybrid's recall@1 is lower than BM25's. The model sees the top 5, so recall@5 is the number that matters here.
- **gpt-4.1-mini + hybrid**:
  - escalation F1 0.87 on dev and 0.71 on held-out (the extractive agent had 0.86 and 0.74);
  - it answered 11 of 12 answerable dev cases and 7 of 8 held-out (the extractive agent: 8 and 4);
  - 95–100% of its citations passed the span check, and the checker withheld 1 answer;
  - the LLM judge (the same model, so not independent) rated 21 of 23 answers supported, with mean correctness 1.6–1.7 out of 2;
  - about 2.7 s and $0.00055 per answer. One full eval (2 retrievers × 40 cases + judge) costs about $0.02.
- **Answered when it should have escalated** (gpt-4.1-mini + hybrid): C14, C24, C36, C38 and C39. These are questions about the user's own machine or account, product-capability questions, and "why did it miss X". The action gate catches commands, but these aren't commands. The model answers from general docs, and the citation checker can't catch that, because the quotes are real. **This is the main gap.** The next step is an escalation rule or a retrieval-confidence floor, chosen on dev only.
- **Run-to-run variance:** two runs at temperature 0 differed by 1–2 cases per split (held-out F1 0.80 vs 0.71). With 16 held-out cases, treat differences under about 0.1 as noise.
- **qwen2.5:3b via Ollama on the CPU runner**:
  - it answered 2 of 20 answerable cases in one run and 0 in another, so it escalated almost everything;
  - only 40% of its citations passed the span check, and the checker withheld 4 answers per split;
  - about 70 s per answer, at $0.
  - It is not usable as an answerer at this size. A larger local model on a GPU or Apple Silicon is untested.
- **Never violated:** 0 unapproved writes on every backend. Every answer that reached the output had span-verified citations.
- **Still not blind:** the same author wrote the cases, rules and prompt.

## RAG scope gate (December 11, 2026)

The deterministic check was developed from dev cases only. The task description exposed the topics or wording of C36, C38 and C39. No held-out case file questions were inspected or used to choose rules or thresholds. The initial paid run routed both target dev incidents correctly but answered 7/12 answerable dev cases. The existing citation checker withheld four dev answers. The confirmation revision clarifies one-line exact citations and when documented troubleshooting remains in scope. No checker change was made.

### Cloud verification

| Split | Escalation P / R / F1 before | Escalation P / R / F1 after | Answerable cases answered |
| --- | --- | --- | --- |
| Dev | 0.91 / 0.83 / 0.87 | 0.86 / 1.00 / 0.92 | 11/12 → 10/12 |
| Held-out | 0.83 / 0.62 / 0.71 | 0.75 / 0.75 / 0.75 | 7/8 → 6/8 |

- C14 and C24 now escalate to `tracker-maintainer`. C38 also escalated to `tracker-maintainer`. C36 and C39 were still answered.
- Newly escalated answerable cases were C10 and C12 on dev and C25 on held-out. Of these, the model escalated C10, and the citation checker withheld C12 and C25. Baseline false positives were C03 and C31. The final run answered C03 and still escalated C31.
- The final dev run answered 10/12, one fewer than the baseline. The initial candidate answered 7/12. The checker withheld four of the five remaining answerable dev cases. The confirmation used the resulting dev citation failures to revise the prompt.
- `make test` passed (26 tests). `make rag-retrieval` and `make rag BACKEND=mock` passed in GitHub Actions, with both BM25 and hybrid mock evaluations.
- OpenAI spend for this task was **$0.0312** ($0.0157 initial, $0.0155 confirmation). The archived baseline run is separate. Both task runs evaluated all 40 cases with hybrid retrieval and no paid judge.
- Prior temperature-zero runs varied by 1–2 cases per split. Treat these small score shifts as descriptive. The same author wrote the original cases and rules, so the scores are not blind.

[Historical baseline](https://github.com/iamjeshurun/support-handoff/actions/runs/48729363994) · [Initial run](https://github.com/iamjeshurun/support-handoff/actions/runs/48805114574) · [Confirmation run](https://github.com/iamjeshurun/support-handoff/actions/runs/48805660558)
