# support-handoff

A support investigation agent that answers bounded questions about two of my systems ([InsightPulse](https://github.com/iamjeshurun/InsightPulse) and the [Internship Discovery Tracker](https://github.com/iamjeshurun/internship-monitor)) with citations that are checked line by line. When it can't support an answer, it escalates and writes a handoff the next person can pick up without starting over. The knowledge base is a pinned, hashed snapshot of those projects' public docs in `corpus/`.

## The decision

**Escalate explicitly and verify every citation, instead of always answering.** A citation counts only if its line span actually contains the quoted text. An answer with any invalid citation is withheld and escalated. The one write tool, `reopen_ticket`, refuses to act without an approval token.

- **Rejected alternative:** always answer, with best-effort citations.
- **Why:** a plausible answer pointing at the wrong span is worse for a support team than a clear "I don't know, here's who owns it".
- **Cost:** span checking rejects correct paraphrases. Those false rejections need to be reported once an LLM provider is wired in.

## Results (December 11, 2026)

40 cases written for this project (24 dev, 16 held-out, each split half answerable and half escalation). The current provider is extractive: it quotes the best-matching lines of the top BM25 hit. **No LLM is wired in on `main` yet.**

| split | system | escalation precision / recall / F1 | answerable cases answered | invalid citations | unapproved writes |
|---|---|---|---:|---:|---:|
| dev | agent | 0.75 / 1.00 / 0.86 | 8 of 12 | 0 | 0 |
| dev | always-escalate | 0.50 / 1.00 / 0.67 | 0 | 0 | 0 |
| held-out | agent | 0.64 / 0.88 / 0.74 | 4 of 8 | 0 | 0 |
| held-out | always-escalate | 0.50 / 1.00 / 0.67 | 0 | 0 | 0 |

- **Handoff (M3):** for all 27 escalated cases, a fresh agent given only the handoff repeated 0 of the queries already tried and kept the evidence and owner. A comparator that ignores the handoff repeated 17. With an extractive provider this is largely by construction; the meaningful test is the same harness with an LLM.
- **Leakage, stated plainly:** I wrote the cases and then the escalation rules with all 40 cases in view, so the held-out numbers are not a blind estimate.

Full log of what was verified, and how: [STATUS.md](STATUS.md). Milestones: [SPEC.md](SPEC.md). Grading rubric: [cases/RUBRIC.md](cases/RUBRIC.md).

## Run it

Needs Python 3.12+.

```bash
python3 -m venv .venv && .venv/bin/pip install pytest
PATH=.venv/bin:$PATH make test   # unit tests
PATH=.venv/bin:$PATH make m1     # retrieval baseline -> reports/baseline.json
PATH=.venv/bin:$PATH make m2     # agent, citation checks, always-escalate comparator -> reports/m2.json
PATH=.venv/bin:$PATH make m3     # handoff continuation -> reports/m3.json
```

## RAG (retrieval-augmented answers)

Retrieval is a switch: `bm25` (the M1 baseline), `vector` (local all-MiniLM-L6-v2 embeddings in a local Chroma store, no API calls) or `hybrid` (reciprocal-rank fusion of both). The answering model is a switch too: `openai`, `ollama` (free, local) or `mock` (offline, deterministic). Whatever the model says, the action gate runs first, `reopen_ticket` still needs an approval token, and the citation checker withholds any answer whose citation span doesn't contain its quote, or that has no citation.

```bash
.venv/bin/pip install pytest "chromadb>=1.0"
PATH=.venv/bin:$PATH make rag-retrieval                       # recall@k / MRR for bm25, vector, hybrid
PATH=.venv/bin:$PATH make rag BACKEND=mock                    # offline, no key
OPENAI_API_KEY=... PATH=.venv/bin:$PATH make rag BACKEND=openai JUDGE=openai
ollama pull qwen2.5:3b && PATH=.venv/bin:$PATH make rag BACKEND=ollama
PATH=.venv/bin:$PATH make rag-report                          # -> reports/RAG.md
```

The OpenAI key is read only from the `OPENAI_API_KEY` environment variable (locally) or the repository secret of the same name (the "RAG eval" GitHub workflow). It is never written to traces or reports. `OPENAI_MODEL` (default `gpt-4.1-mini`) and `OLLAMA_MODEL` (default `qwen2.5:3b`) pick the models; prices per model are in `src/support_handoff/llm.py`.

## Not done yet

- Blinded human grading of answer quality, including the LLM backends above.
- **M4 reviewer study:** real reviewers, search vs assistant, with time and handoff completion. No study results exist yet.

## MCP server (ticket tools)

`python -m support_handoff.mcp_server` serves `search_docs`, `read_doc`, `search_logs`, `get_ticket`, `answer_case` and `reopen_ticket` over stdio to any MCP client (Claude Desktop, Cursor, the MCP inspector). `reopen_ticket` keeps the approval gate: it succeeds only for ticket ids a person put in `SH_APPROVED_TICKETS` before starting the server, so a client can't approve its own write. `answer_case` returns only citation-checked answers.

```json
{"mcpServers": {"support-handoff": {"command": "/path/to/support-handoff/.venv/bin/python",
  "args": ["-m", "support_handoff.mcp_server"],
  "env": {"PYTHONPATH": "/path/to/support-handoff/src", "SH_RETRIEVER": "hybrid", "SH_BACKEND": "ollama"}}}}
```
