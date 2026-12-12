"""Mô hình embedding (biểu diễn vector) cho tìm kiếm ngữ nghĩa.

Hai lựa chọn:
- ``sentence-transformers``: mô hình đa ngôn ngữ (mặc định ``intfloat/multilingual-e5-small``)
  hiểu tiếng Việt, cho chất lượng tốt. Cần ``pip install -e ".[embeddings]"`` và mạng để tải model.
- ``hashing``: vector băm n-gram ký tự, chạy offline không cần tải gì. Dùng cho demo/kiểm thử;
  nó bắt được trùng lặp từ vựng và lỗi chính tả nhẹ nhưng không hiểu đồng nghĩa.
"""

from __future__ import annotations

import hashlib
import math
from typing import Protocol

from .text import normalize, strip_accents


class Embedder(Protocol):
    dim: int
    name: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class HashingEmbedder:
    """Feature hashing trên n-gram ký tự (3-5) và từ, chuẩn hoá L2."""

    def __init__(self, dim: int = 1024):
        self.dim = dim
        self.name = f"hashing-{dim}"

    def _features(self, text: str) -> list[str]:
        t = strip_accents(normalize(text))
        words = t.split()
        feats = [f"w:{w}" for w in words]
        feats += [f"b:{a}_{b}" for a, b in zip(words, words[1:])]
        padded = f" {t} "
        for n in (3, 4, 5):
            feats += [padded[i : i + n] for i in range(len(padded) - n + 1)]
        return feats

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for f in self._features(text):
            h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
            sign = 1.0 if (h >> 63) & 1 else -1.0
            weight = 2.0 if f.startswith(("w:", "b:")) else 1.0
            vec[h % self.dim] += sign * weight
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class SentenceTransformerEmbedder:
    """Mô hình E5 cần tiền tố "query: " / "passage: " (instruction-tuned embedding)."""

    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # import chậm, chỉ khi cần

        self.model = SentenceTransformer(model_name)
        self.dim = self.model.get_sentence_embedding_dimension()
        self.name = model_name
        self._e5 = "e5" in model_name.lower()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self._e5:
            texts = [f"passage: {t}" for t in texts]
        return self.model.encode(texts, normalize_embeddings=True, batch_size=32).tolist()

    def embed_query(self, text: str) -> list[float]:
        if self._e5:
            text = f"query: {text}"
        return self.model.encode([text], normalize_embeddings=True)[0].tolist()


def build_embedder(backend: str, model_name: str) -> Embedder:
    if backend == "sentence-transformers":
        return SentenceTransformerEmbedder(model_name)
    if backend == "hashing":
        return HashingEmbedder()
    raise ValueError(f"EMBEDDING_BACKEND không hợp lệ: {backend}")
