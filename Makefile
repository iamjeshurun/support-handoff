.PHONY: test m1 m2 m3 rag-retrieval rag rag-report mcp
BACKEND ?= mock
RETRIEVER ?= hybrid
EMBEDDER ?= minilm
JUDGE ?=
test:
	python -m pytest -q
m1:
	PYTHONPATH=src python -m support_handoff.baseline
m2:
	PYTHONPATH=src python -m support_handoff.eval_m2
m3:
	PYTHONPATH=src python -m support_handoff.eval_m3
# RAG (needs: pip install -e '.[rag]'). BACKEND=mock|openai|ollama, RETRIEVER=bm25|vector|hybrid
rag-retrieval:
	PYTHONPATH=src python -m support_handoff.eval_rag retrieval --embedder $(EMBEDDER)
rag:
	PYTHONPATH=src python -m support_handoff.eval_rag answers --backend $(BACKEND) --retriever $(RETRIEVER) --embedder $(EMBEDDER) $(if $(JUDGE),--judge $(JUDGE))
rag-report:
	PYTHONPATH=src python -m support_handoff.eval_rag report
mcp:
	PYTHONPATH=src python -m support_handoff.mcp_server
