"""So sánh truy xuất với mô hình thật: embedding E5 và reranker (cross-encoder). Không gọi LLM.

Cài thêm:  pip install onnxruntime "tokenizers<1" huggingface_hub
Chạy:      python -m scripts.eval_models [--out ../docs/so_sanh_mo_hinh.md]
Lần đầu tự tải khoảng 1 GB từ Hugging Face; --models-dir DIR nếu đã có sẵn DIR/e5 và DIR/rr
(mỗi thư mục gồm model.onnx và tokenizer.json).

Rerank: lấy RERANK_POOL đoạn đầu của bước tìm kiếm, chấm lại từng cặp (câu hỏi, đoạn).
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

import numpy as np

from app.config import get_settings
from app.rag.embeddings import build_embedder
from app.rag.store import KnowledgeStore
from app.rag.text import strip_accents
from scripts.eval_ablation import ROOT
from scripts.eval_compare import KEYS, add_typos, table

E5 = "intfloat/multilingual-e5-small"
RERANKER = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
RERANK_POOL = 10
TYPO_SEEDS = range(2)  # ít hơn eval_compare vì reranker chạy CPU chậm
TIMED_QUESTIONS = 15


class OnnxModel:
    def __init__(self, repo: str, folder: Path | None):
        import onnxruntime
        from tokenizers import Tokenizer

        if folder:
            tok, model = folder / "tokenizer.json", folder / "model.onnx"
        else:
            from huggingface_hub import hf_hub_download

            tok, model = hf_hub_download(repo, "tokenizer.json"), hf_hub_download(repo, "onnx/model.onnx")
        self.tok = Tokenizer.from_file(str(tok))
        self.tok.enable_truncation(512)
        self.tok.enable_padding(pad_id=1, pad_token="<pad>")
        self.session = onnxruntime.InferenceSession(str(model), providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}

    def run(self, batch: list) -> tuple[np.ndarray, np.ndarray]:
        enc = self.tok.encode_batch(batch)
        mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
        feed = {"input_ids": np.array([e.ids for e in enc], dtype=np.int64), "attention_mask": mask,
                "token_type_ids": np.zeros_like(mask)}
        return self.session.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0], mask


class E5Embedder:
    """Giống SentenceTransformerEmbedder của ứng dụng: tiền tố query/passage, mean pooling, chuẩn hoá L2."""

    dim, name = 384, E5

    def __init__(self, model: OnnxModel):
        self.model = model

    def _embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for i in range(0, len(texts), 16):
            hidden, mask = self.model.run(texts[i : i + 16])
            v = (hidden * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
            out += (v / np.linalg.norm(v, axis=1, keepdims=True)).tolist()
        return out

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([f"passage: {t}" for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._embed([f"query: {text}"])[0]


class Reranker:
    def __init__(self, model: OnnxModel):
        self.model = model
        self.cache: dict[tuple[str, str], float] = {}

    def order(self, query: str, chunks: list, use_cache: bool = True) -> list:
        todo = [c for c in chunks if not use_cache or (query, c.id) not in self.cache]
        if todo:
            logits, _ = self.model.run([(query, c.embedding_text()) for c in todo])
            self.cache.update({(query, c.id): float(s) for c, s in zip(todo, logits[:, 0])})
        return sorted(chunks, key=lambda c: -self.cache[query, c.id])


def ranked_chunks(store: KnowledgeStore, query: str, mode: str, reranker: Reranker | None, use_cache: bool = True) -> list:
    chunks = [h.chunk for h in store.search(query, top_k=40, mode=mode)]
    if reranker:
        chunks = reranker.order(query, chunks[:RERANK_POOL], use_cache) + chunks[RERANK_POOL:]
    return chunks


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--models-dir", type=Path)
    args = ap.parse_args()
    s = get_settings()
    questions = json.loads((ROOT / "data/eval/retrieval_questions.json").read_text(encoding="utf-8"))
    local = args.models_dir
    embedders = {"hash": build_embedder("hashing", ""), "e5": E5Embedder(OnnxModel(E5, local and local / "e5"))}
    reranker = Reranker(OnnxModel(RERANKER, local and local / "rr"))
    stores = {}
    for key, emb in embedders.items():
        stores[key] = KnowledgeStore(emb, in_memory=True)
        stores[key].ingest_directory(s.knowledge_dir, s.chunk_size, s.chunk_overlap)

    base = [("BM25", "hash", "sparse"), ("Vector hashing", "hash", "dense"), ("Vector E5", "e5", "dense"),
            ("Hybrid BM25 + hashing (đang dùng)", "hash", "hybrid"), ("Hybrid BM25 + E5", "e5", "hybrid")]
    configs = [(n, k, m, None) for n, k, m in base]
    configs += [(f"{n.replace(' (đang dùng)', '')} + Rerank", k, m, reranker) for n, k, m in (base[0], base[3], base[4])]
    kinds = {
        "Có dấu": [lambda t: t],
        "Không dấu": [strip_accents],
        "Gõ sai chính tả": [lambda t, n=n: add_typos(t, n) for n in TYPO_SEEDS],
    }

    results: dict[str, dict[str, dict]] = {k: {} for k in kinds}
    for name, key, mode, rr in configs:
        for kind, variants in kinds.items():
            rows = []
            for change in variants:
                for q in questions:
                    chunks = ranked_chunks(stores[key], change(q["question"]), mode, rr)
                    docs, gold = list(dict.fromkeys(c.doc_id for c in chunks))[:10], set(q["relevant_docs"])
                    row = {f"R@{k}": len(gold & set(docs[:k])) / len(gold) for k in (1, 3, 5)}
                    row["Hit@1"] = float(bool(gold & set(docs[:1])))
                    row["MRR@10"] = next((1 / i for i, d in enumerate(docs, 1) if d in gold), 0.0)
                    rows.append(row)
            results[kind][name] = {k: statistics.mean(r[k] for r in rows) for k in KEYS}

    ms = {}
    for name, key, mode, rr in configs:
        times = []
        for q in questions[:TIMED_QUESTIONS]:
            start = time.perf_counter()
            ranked_chunks(stores[key], q["question"], mode, rr, use_cache=False)
            times.append((time.perf_counter() - start) * 1000)
        ms[name] = statistics.median(times)

    out = ["# So sánh mô hình embedding và rerank", "",
           f"{len(questions)} câu hỏi, {len(stores['e5'].documents())} tài liệu, {stores['e5'].size} đoạn. "
           f"Embedding `{E5}`, reranker `{RERANKER}` (chấm lại {RERANK_POOL} đoạn đầu), chạy bằng CPU. "
           f"Lỗi chính tả tạo {len(TYPO_SEEDS)} lần; thời gian đo trên {TIMED_QUESTIONS} câu.", "",
           "## Tổng hợp MRR@10", "", "| Cấu hình | " + " | ".join(kinds) + " | Trung bình | Trung vị (ms/câu) |",
           "|---|---|---|---|---|---|"]
    for name, *_ in configs:
        vals = [results[k][name]["MRR@10"] for k in kinds]
        out.append(f"| {name} | " + " | ".join(f"{v:.3f}" for v in [*vals, statistics.mean(vals)]) + f" | {ms[name]:.0f} |")
    out.append("")
    for kind in kinds:
        out += [f"## {kind}", ""] + table("Cấu hình", list(results[kind].items()))
    md = "\n".join(out).rstrip() + "\n"
    print(md)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")


if __name__ == "__main__":
    main()
