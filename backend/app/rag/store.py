"""Kho tri thức: Qdrant (vector) + BM25 (từ khoá), kết hợp bằng Reciprocal Rank Fusion.

- Tìm kiếm ngữ nghĩa (dense): vector embedding trong Qdrant, độ đo cosine.
- Tìm kiếm từ khoá (sparse): BM25 trên token tiếng Việt (âm tiết + bigram).
- Hybrid: RRF(d) = Σ 1 / (k + rank_i(d)), không cần chuẩn hoá điểm giữa hai hệ.
"""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from qdrant_client import QdrantClient, models
from rank_bm25 import BM25Okapi

from .embeddings import Embedder
from .ingest import load_directory
from .text import Chunk, tokenize

log = logging.getLogger(__name__)
RRF_K = 60


@dataclass
class SearchHit:
    chunk: Chunk
    score: float
    dense_rank: int | None = None
    sparse_rank: int | None = None

    def to_dict(self) -> dict:
        c = self.chunk
        return {
            "chunk_id": c.id,
            "doc_id": c.doc_id,
            "title": c.title,
            "section": c.section,
            "text": c.text,
            "score": round(self.score, 4),
            "category": c.metadata.get("category", ""),
            "source": c.metadata.get("source", ""),
        }


class KnowledgeStore:
    def __init__(
        self,
        embedder: Embedder,
        collection: str = "health_knowledge",
        qdrant_url: str = "",
        qdrant_path: Path | None = None,
        in_memory: bool = False,
    ):
        self.embedder = embedder
        # Tên collection gắn với embedder: đổi model thì không lẫn vector cũ
        self.collection = f"{collection}__{embedder.name.replace('/', '_')}"
        if qdrant_url:
            self.client = QdrantClient(url=qdrant_url)
        elif in_memory or qdrant_path is None:
            self.client = QdrantClient(location=":memory:")
        else:
            qdrant_path.mkdir(parents=True, exist_ok=True)
            self.client = QdrantClient(path=str(qdrant_path))
        self._lock = threading.Lock()
        self._chunks: list[Chunk] = []
        self._bm25: BM25Okapi | None = None

    def close(self) -> None:
        self.client.close()

    # ------------------------------------------------------------------ index
    def _ensure_collection(self, recreate: bool = False) -> None:
        exists = self.client.collection_exists(self.collection)
        if exists and recreate:
            self.client.delete_collection(self.collection)
            exists = False
        if not exists:
            self.client.create_collection(
                self.collection,
                vectors_config=models.VectorParams(size=self.embedder.dim, distance=models.Distance.COSINE),
            )

    def _rebuild_bm25(self) -> None:
        corpus = [tokenize(c.embedding_text()) for c in self._chunks]
        self._bm25 = BM25Okapi(corpus) if corpus else None

    def index_chunks(self, chunks: list[Chunk], recreate: bool = False) -> int:
        with self._lock:
            self._ensure_collection(recreate)
            if recreate:
                self._chunks = []
            vectors = self.embedder.embed_documents([c.embedding_text() for c in chunks])
            points = [
                models.PointStruct(
                    id=str(uuid.UUID(c.id)),
                    vector=v,
                    payload={
                        "chunk_id": c.id,
                        "doc_id": c.doc_id,
                        "title": c.title,
                        "section": c.section,
                        "text": c.text,
                        **c.metadata,
                    },
                )
                for c, v in zip(chunks, vectors)
            ]
            for i in range(0, len(points), 256):
                self.client.upsert(self.collection, points=points[i : i + 256])
            known = {c.id for c in self._chunks}
            self._chunks += [c for c in chunks if c.id not in known]
            self._rebuild_bm25()
            return len(points)

    def ingest_directory(self, directory: Path, size: int, overlap: int, recreate: bool = True) -> int:
        chunks = load_directory(directory, size, overlap)
        log.info("Nạp %d chunk từ %s", len(chunks), directory)
        return self.index_chunks(chunks, recreate=recreate)

    def delete_document(self, doc_id: str) -> int:
        with self._lock:
            before = len(self._chunks)
            self.client.delete(
                self.collection,
                points_selector=models.FilterSelector(
                    filter=models.Filter(must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id))])
                ),
            )
            self._chunks = [c for c in self._chunks if c.doc_id != doc_id]
            self._rebuild_bm25()
            return before - len(self._chunks)

    def load_from_qdrant(self) -> int:
        """Khôi phục danh sách chunk (cho BM25) từ Qdrant khi khởi động lại."""
        if not self.client.collection_exists(self.collection):
            return 0
        chunks: list[Chunk] = []
        offset = None
        while True:
            points, offset = self.client.scroll(self.collection, limit=512, offset=offset, with_payload=True)
            for p in points:
                pl = dict(p.payload or {})
                chunks.append(
                    Chunk(
                        id=pl.pop("chunk_id"),
                        doc_id=pl.pop("doc_id"),
                        title=pl.pop("title"),
                        section=pl.pop("section"),
                        text=pl.pop("text"),
                        metadata=pl,
                    )
                )
            if offset is None:
                break
        with self._lock:
            self._chunks = chunks
            self._rebuild_bm25()
        return len(chunks)

    @property
    def size(self) -> int:
        return len(self._chunks)

    def documents(self) -> list[dict]:
        docs: dict[str, dict] = {}
        for c in self._chunks:
            d = docs.setdefault(
                c.doc_id,
                {"doc_id": c.doc_id, "title": c.title, "category": c.metadata.get("category", ""),
                 "source": c.metadata.get("source", ""), "chunks": 0},
            )
            d["chunks"] += 1
        return sorted(docs.values(), key=lambda d: d["title"])

    # ----------------------------------------------------------------- search
    def dense_search(self, query: str, limit: int, category: str | None = None) -> list[tuple[Chunk, float]]:
        if not self._chunks:
            return []
        flt = None
        if category:
            flt = models.Filter(must=[models.FieldCondition(key="category", match=models.MatchValue(value=category))])
        res = self.client.query_points(
            self.collection, query=self.embedder.embed_query(query), limit=limit, query_filter=flt, with_payload=True
        )
        by_id = {c.id: c for c in self._chunks}
        return [(by_id[p.payload["chunk_id"]], p.score) for p in res.points if p.payload["chunk_id"] in by_id]

    def sparse_search(self, query: str, limit: int, category: str | None = None) -> list[tuple[Chunk, float]]:
        if self._bm25 is None:
            return []
        scores = self._bm25.get_scores(tokenize(query))
        ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        out = []
        for i in ranked:
            if scores[i] <= 0:
                break
            c = self._chunks[i]
            if category and c.metadata.get("category") != category:
                continue
            out.append((c, float(scores[i])))
            if len(out) >= limit:
                break
        return out

    def search(self, query: str, top_k: int = 5, mode: str = "hybrid", category: str | None = None) -> list[SearchHit]:
        """mode: 'hybrid' | 'dense' | 'sparse'."""
        pool = max(top_k * 4, 20)
        dense = self.dense_search(query, pool, category) if mode in ("hybrid", "dense") else []
        sparse = self.sparse_search(query, pool, category) if mode in ("hybrid", "sparse") else []

        hits: dict[str, SearchHit] = {}
        for rank, (c, _) in enumerate(dense, 1):
            h = hits.setdefault(c.id, SearchHit(c, 0.0))
            h.dense_rank = rank
            h.score += 1.0 / (RRF_K + rank)
        for rank, (c, _) in enumerate(sparse, 1):
            h = hits.setdefault(c.id, SearchHit(c, 0.0))
            h.sparse_rank = rank
            h.score += 1.0 / (RRF_K + rank)
        ranked = sorted(hits.values(), key=lambda h: h.score, reverse=True)
        return ranked[:top_k]
