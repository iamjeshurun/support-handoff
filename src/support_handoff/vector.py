"""Dense and hybrid retrieval over the same 6-line windows the BM25 baseline uses, so the three
retrievers are compared on identical units (a hit is a line span, scored by gold-span overlap).

- `BM25Index`: the M1 baseline (SQLite FTS5), wrapped in the common `search(query, k)` interface.
- `VectorIndex`: local embeddings in a local Chroma collection (cosine). No API calls.
  Embedders: `minilm` (default; all-MiniLM-L6-v2 as ONNX via Chroma, the same open-source model
  sentence-transformers ships), `st:<model>` (any sentence-transformers model, if installed), and
  `hash` (deterministic feature hashing, for offline tests only; it is not a semantic model).
- `HybridIndex`: reciprocal-rank fusion of BM25 and vector rankings.

chromadb is an optional dependency (`pip install -e .[rag]`); the BM25 path never imports it.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from pathlib import Path

from .retrieval import WORD, build, chunks, search

_CACHE: dict = {}


class BM25Index:
    name = "bm25"

    def __init__(self, corpus: Path):
        self.db = build(corpus)

    def search(self, query: str, k: int = 5) -> list[dict]:
        return search(self.db, query, k)


class HashEmbedder:
    """Signed feature hashing of lowercase word unigrams and bigrams. Offline tests only."""
    name = "hash"

    def __init__(self, dim: int = 384):
        self.dim = dim

    def __call__(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            words = [w.lower() for w in WORD.findall(t)]
            v = [0.0] * self.dim
            for f in words + [a + " " + b for a, b in zip(words, words[1:])]:
                h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "big")
                v[h % self.dim] += 1.0 if (h >> 32) & 1 else -1.0
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out


def make_embedder(spec: str = "minilm"):
    if spec == "hash":
        return HashEmbedder()
    if spec == "minilm":
        from chromadb.utils import embedding_functions as ef
        f = ef.DefaultEmbeddingFunction()  # all-MiniLM-L6-v2, ONNX, runs on CPU
        f.name = "minilm"
        return lambda texts, _f=f: [list(map(float, v)) for v in _f(texts)]
    if spec.startswith("st:"):
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer(spec[3:])
        return lambda texts: model.encode(texts, normalize_embeddings=True).tolist()
    raise ValueError(f"unknown embedder {spec!r}; use minilm, st:<model> or hash")


def _corpus_key(corpus: Path) -> str:
    manifest = corpus / "MANIFEST.json"
    blob = manifest.read_bytes() if manifest.exists() else b"".join(p.read_bytes() for p in sorted(corpus.rglob("*.md")))
    return hashlib.sha256(blob).hexdigest()[:12]


class VectorIndex:
    def __init__(self, corpus: Path, embedder: str = "minilm", persist_dir: Path | None = None):
        import chromadb

        self.name = f"vector:{embedder}"
        self.embed = make_embedder(embedder)
        client = chromadb.PersistentClient(path=str(persist_dir)) if persist_dir else chromadb.EphemeralClient()
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", embedder).strip("-")
        self.collection = client.get_or_create_collection(f"chunks-{slug}-{_corpus_key(corpus)}",
                                                          metadata={"hnsw:space": "cosine"}, embedding_function=None)
        t = time.perf_counter()
        if self.collection.count() == 0:
            rows = list(chunks(corpus))
            docs = [body for _, _, _, body in rows]
            embs = []
            for i in range(0, len(docs), 64):
                embs.extend(self.embed(docs[i:i + 64]))
            self.collection.add(ids=[f"{d}:{s}-{e}" for d, s, e, _ in rows], embeddings=embs, documents=docs,
                                metadatas=[{"doc_id": d, "start": s, "end": e} for d, s, e, _ in rows])
        self.build_seconds = time.perf_counter() - t

    def search(self, query: str, k: int = 5) -> list[dict]:
        if not query.strip():
            return []
        res = self.collection.query(query_embeddings=self.embed([query]), n_results=k, include=["metadatas", "distances"])
        return [{"doc_id": m["doc_id"], "start": int(m["start"]), "end": int(m["end"]), "score": 1.0 - float(d)}
                for m, d in zip(res["metadatas"][0], res["distances"][0])]


class HybridIndex:
    """Reciprocal-rank fusion (k0=60) of BM25 and vector rankings over the same windows."""

    def __init__(self, bm25: BM25Index, vector: VectorIndex, depth: int = 20, k0: int = 60):
        self.name = f"hybrid:bm25+{vector.name}"
        self.bm25, self.vector, self.depth, self.k0 = bm25, vector, depth, k0

    def search(self, query: str, k: int = 5) -> list[dict]:
        fused: dict = {}
        for ranking in (self.bm25.search(query, self.depth), self.vector.search(query, self.depth)):
            for rank, h in enumerate(ranking, 1):
                key = (h["doc_id"], h["start"], h["end"])
                fused[key] = fused.get(key, 0.0) + 1.0 / (self.k0 + rank)
        top = sorted(fused.items(), key=lambda kv: -kv[1])[:k]
        return [{"doc_id": d, "start": s, "end": e, "score": score} for (d, s, e), score in top]


def get_retriever(kind: str, corpus: Path, embedder: str = "minilm"):
    """Cached by (kind, corpus, embedder): building the vector index embeds the whole corpus once."""
    key = (kind, str(corpus), embedder)
    if key not in _CACHE:
        if kind == "bm25":
            _CACHE[key] = BM25Index(corpus)
        elif kind == "vector":
            _CACHE[key] = VectorIndex(corpus, embedder)
        elif kind == "hybrid":
            _CACHE[key] = HybridIndex(get_retriever("bm25", corpus), get_retriever("vector", corpus, embedder))
        else:
            raise ValueError(f"unknown retriever {kind!r}; use bm25, vector or hybrid")
    return _CACHE[key]


if __name__ == "__main__":  # quick manual probe: python -m support_handoff.vector "question" [kind]
    import sys
    r = get_retriever(sys.argv[2] if len(sys.argv) > 2 else "hybrid", Path(__file__).resolve().parents[2] / "corpus")
    print(json.dumps(r.search(sys.argv[1]), indent=1))
