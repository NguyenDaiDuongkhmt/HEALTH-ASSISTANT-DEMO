"""Đánh giá chất lượng truy xuất (không gọi LLM, không tốn chi phí API).

So sánh 3 chế độ: sparse (BM25), dense (vector), hybrid (RRF) trên bộ câu hỏi có nhãn
tài liệu liên quan (data/eval/retrieval_questions.json).

Độ đo (mức tài liệu - một tài liệu xuất hiện nhiều chunk chỉ tính lần đầu):
- Hit@k     : tỉ lệ câu hỏi có ít nhất một tài liệu đúng trong top-k
- Recall@k  : tỉ lệ tài liệu đúng được tìm thấy trong top-k
- MRR       : trung bình 1/vị trí của tài liệu đúng đầu tiên
- nDCG@k    : chất lượng xếp hạng, ưu tiên tài liệu đúng ở vị trí cao

Chạy:  python -m scripts.eval_retrieval [--k 5] [--out ../docs/eval_retrieval.md]
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from app.config import get_settings
from app.rag.embeddings import build_embedder
from app.rag.store import KnowledgeStore

ROOT = Path(__file__).resolve().parents[2]


def ranked_docs(store: KnowledgeStore, query: str, mode: str, k: int) -> list[str]:
    docs: list[str] = []
    for h in store.search(query, top_k=k * 4, mode=mode):
        if h.chunk.doc_id not in docs:
            docs.append(h.chunk.doc_id)
        if len(docs) == k:
            break
    return docs


def metrics(ranked: list[str], relevant: set[str], k: int) -> dict[str, float]:
    top = ranked[:k]
    hit = float(any(d in relevant for d in top))
    recall = sum(d in relevant for d in top) / len(relevant)
    rr = next((1 / (i + 1) for i, d in enumerate(ranked) if d in relevant), 0.0)
    dcg = sum(1 / math.log2(i + 2) for i, d in enumerate(top) if d in relevant)
    idcg = sum(1 / math.log2(i + 2) for i in range(min(len(relevant), k)))
    return {"hit": hit, "recall": recall, "mrr": rr, "ndcg": dcg / idcg}


def evaluate(store: KnowledgeStore, questions: list[dict], k: int) -> dict:
    results: dict[str, dict] = {}
    for mode in ("sparse", "dense", "hybrid"):
        rows = []
        for q in questions:
            ranked = ranked_docs(store, q["question"], mode, k)
            m = metrics(ranked, set(q["relevant_docs"]), k)
            rows.append({"id": q["id"], "ranked": ranked, **m})
        n = len(rows)
        results[mode] = {
            "summary": {key: round(sum(r[key] for r in rows) / n, 4) for key in ("hit", "recall", "mrr", "ndcg")},
            "rows": rows,
        }
    return results


def to_markdown(results: dict, k: int, embedder: str, n: int) -> str:
    names = {"sparse": "BM25 (từ khoá)", "dense": "Vector (ngữ nghĩa)", "hybrid": "Hybrid (RRF)"}
    lines = [
        "# Kết quả đánh giá truy xuất",
        "",
        f"- Số câu hỏi: {n}; k = {k}; embedding: `{embedder}`",
        "",
        f"| Chế độ | Hit@{k} | Recall@{k} | MRR | nDCG@{k} |",
        "|---|---|---|---|---|",
    ]
    for mode, r in results.items():
        s = r["summary"]
        lines.append(f"| {names[mode]} | {s['hit']:.3f} | {s['recall']:.3f} | {s['mrr']:.3f} | {s['ndcg']:.3f} |")
    misses = [row["id"] for row in results["hybrid"]["rows"] if row["hit"] == 0]
    lines += ["", f"Câu hỏi hybrid không tìm thấy tài liệu đúng trong top-{k}: {misses or 'không có'}"]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--questions", default=str(ROOT / "data" / "eval" / "retrieval_questions.json"))
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    s = get_settings()
    store = KnowledgeStore(build_embedder(s.embedding_backend, s.embedding_model), in_memory=True)
    store.ingest_directory(s.knowledge_dir, s.chunk_size, s.chunk_overlap)
    questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    results = evaluate(store, questions, args.k)
    md = to_markdown(results, args.k, store.embedder.name, len(questions))
    print(md)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")


if __name__ == "__main__":
    main()
