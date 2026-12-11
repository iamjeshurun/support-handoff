# support-handoff

Answers bounded support cases with verified citations, escalates when it can't, and writes a handoff the next person can continue (SPEC.md). The knowledge base is a pinned snapshot of InsightPulse and Internship Discovery Tracker docs in `corpus/`.

```bash
python3 -m venv .venv && .venv/bin/pip install pytest
PATH=.venv/bin:$PATH make test   # case and span checks
PATH=.venv/bin:$PATH make m1     # retrieval baseline -> reports/baseline.json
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
