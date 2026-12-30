"""Offline Semantic Knowledge & RAG Engine for ARU & ZENSTRO.

Uses local FastEmbed (ONNX, zero cloud APIs) when a cached/local model is
available, with automatic deterministic BM25/token-overlap fallback so offline
search always succeeds even before model weights are downloaded.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

from aru.config import COMPANY_DOCS_DIR, EMBED_MODELS_DIR
from aru.db import AruDatabase


_WORD_RE = re.compile(r"[a-zA-Z0-9_]+")


def chunk_text(text: str, max_chars: int = 700, overlap: int = 100) -> list[str]:
    clean = text.strip()
    if not clean:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + max_chars)
        chunks.append(clean[start:end].strip())
        if end >= len(clean):
            break
        start = max(end - overlap, start + 1)
    return chunks


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _lexical_score(query: str, text: str) -> float:
    q_tokens = set(_WORD_RE.findall(query.lower()))
    if not q_tokens:
        return 0.0
    t_tokens = _WORD_RE.findall(text.lower())
    if not t_tokens:
        return 0.0
    t_set = set(t_tokens)
    overlap = len(q_tokens & t_set)
    return overlap / math.sqrt(len(q_tokens) * len(t_set))


class LocalRAGEngine:
    """Indexes company_docs/ and performs offline semantic + lexical retrieval."""

    def __init__(self, db: AruDatabase, docs_dir: Path = COMPANY_DOCS_DIR, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
        self.db = db
        self.docs_dir = Path(docs_dir)
        self.model_name = model_name
        self._embedder: Any = None
        self._embedder_checked = False

    def _get_embedder(self, allow_download: bool = False) -> Any:
        if self._embedder_checked:
            return self._embedder
        self._embedder_checked = True
        try:
            from fastembed import TextEmbedding

            # Only load if already cached locally unless download is explicitly requested
            has_cache = any(EMBED_MODELS_DIR.iterdir()) if EMBED_MODELS_DIR.exists() else False
            if has_cache or allow_download:
                self._embedder = TextEmbedding(
                    model_name=self.model_name,
                    cache_dir=str(EMBED_MODELS_DIR),
                )
        except Exception:
            self._embedder = None
        return self._embedder

    def warmup_embeddings(self) -> dict[str, Any]:
        """Download/initialize the local FastEmbed ONNX model into models/embeddings."""
        self._embedder_checked = False
        emb = self._get_embedder(allow_download=True)
        if emb is None:
            return {"ok": False, "backend": "lexical_fallback"}
        vec = list(emb.embed(["ZENSTRO local embedding warmup"]))[0]
        return {"ok": True, "backend": "fastembed", "dims": len(vec), "model": self.model_name}

    def _embed_texts(self, texts: list[str]) -> list[list[float]]:
        emb = self._get_embedder(allow_download=False)
        if emb is None or not texts:
            return [[] for _ in texts]
        return [list(map(float, v)) for v in emb.embed(texts)]

    def index_documents(self) -> dict[str, Any]:
        """Index .md, .txt, .json, .yaml files in company_docs/."""
        self.docs_dir.mkdir(parents=True, exist_ok=True)
        existing = {
            (row["doc_path"], row["chunk_index"]): (row["content_hash"], row["embedding_json"])
            for row in self.db.list_knowledge_chunks()
        }
        has_embedder = self._get_embedder(False) is not None
        indexed_files = 0
        updated_chunks = 0
        supported = {".md", ".txt", ".json", ".yaml", ".yml", ".csv"}

        for path in sorted(self.docs_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in supported:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            chunks = chunk_text(text)
            if not chunks:
                continue
            indexed_files += 1
            rel = str(path.relative_to(self.docs_dir))
            pending: list[tuple[int, str, str]] = []
            for idx, chunk in enumerate(chunks):
                digest = hashlib.sha256(chunk.encode("utf-8")).hexdigest()[:16]
                prev = existing.get((rel, idx))
                needs_vec = has_embedder and (prev is None or prev[1] == "[]")
                if prev is None or prev[0] != digest or needs_vec:
                    pending.append((idx, chunk, digest))
            if pending:
                vectors = self._embed_texts([c for _, c, _ in pending])
                for (idx, chunk, digest), vec in zip(pending, vectors):
                    self.db.upsert_knowledge_chunk(rel, idx, chunk, vec, digest)
                    updated_chunks += 1

        return {
            "files_scanned": indexed_files,
            "chunks_updated": updated_chunks,
            "total_chunks": len(self.db.list_knowledge_chunks()),
            "vector_backend": "fastembed" if self._get_embedder(False) is not None else "lexical",
        }

    def query(self, query_text: str, top_k: int = 5) -> list[dict[str, Any]]:
        chunks = self.db.list_knowledge_chunks()
        if not chunks:
            return []
        q_vecs = self._embed_texts([query_text])
        q_vec = q_vecs[0] if q_vecs else []

        scored: list[dict[str, Any]] = []
        for row in chunks:
            lex = _lexical_score(query_text, row["content"])
            sem = 0.0
            if q_vec:
                try:
                    c_vec = json.loads(row["embedding_json"])
                    sem = _cosine(q_vec, c_vec)
                except (ValueError, TypeError):
                    sem = 0.0
            score = (0.65 * sem + 0.35 * lex) if (q_vec and sem > 0) else lex
            if score > 0:
                scored.append({
                    "doc_path": row["doc_path"],
                    "chunk_index": row["chunk_index"],
                    "score": round(score, 4),
                    "content": row["content"],
                })
        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[:top_k]
