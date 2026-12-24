"""Bảng so sánh các cấu hình tìm kiếm (không gọi LLM, không tốn phí API).

1. Sáu cấu hình C1-C6 trên ba kiểu gõ: có dấu, không dấu, gõ sai chính tả.
2. Cách cắt đoạn: độ dài đoạn, có hoặc không ghép tiêu đề vào đoạn.
3. Đối chiếu từng câu giữa BM25 và Hybrid.

Lỗi chính tả được tạo tự động (mỗi từ từ 3 chữ cái trở lên có xác suất bị mất một chữ
hoặc đảo hai chữ liền nhau), lấy trung bình nhiều lần tạo với seed cố định.
Chạy:  python -m scripts.eval_compare [--out ../docs/so_sanh_cau_hinh.md]
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from contextlib import contextmanager
from pathlib import Path

from app.config import get_settings
from app.rag import store as store_module
from app.rag.embeddings import build_embedder
from app.rag.store import KnowledgeStore
from app.rag.text import Chunk, strip_accents, tokenize
from scripts.eval_ablation import ROOT, rank_docs, tok_bigram, tok_syllable

TYPO_RATE = 0.3
TYPO_SEEDS = range(5)
KEYS = ("Hit@1", "R@1", "R@3", "R@5", "MRR@10")
CONFIGS = [
    ("C1", "BM25, chỉ âm tiết", tok_syllable, "sparse"),
    ("C2", "BM25, thêm cặp âm tiết", tok_bigram, "sparse"),
    ("C3", "BM25, thêm bản không dấu", tokenize, "sparse"),
    ("C4", "Vector (hashing)", tokenize, "dense"),
    ("C5", "Hybrid = C2 + C4", tok_bigram, "hybrid"),
    ("C6", "Hybrid = C3 + C4 (đang dùng)", tokenize, "hybrid"),
]


def add_typos(text: str, seed: int) -> str:
    rng = random.Random(f"{seed}|{text}")
    words = text.split()
    for i, w in enumerate(words):
        if sum(c.isalpha() for c in w) < 3 or rng.random() >= TYPO_RATE:
            continue
        p = rng.randrange(len(w) - 1)
        words[i] = w[:p] + w[p + 1 :] if rng.random() < 0.5 else w[:p] + w[p + 1] + w[p] + w[p + 2 :]
    return " ".join(words)


@contextmanager
def tokenizer(fn):
    old, store_module.tokenize = store_module.tokenize, fn
    try:
        yield
    finally:
        store_module.tokenize = old


@contextmanager
def without_title():
    old, Chunk.embedding_text = Chunk.embedding_text, lambda self: self.text
    try:
        yield
    finally:
        Chunk.embedding_text = old


def score(store: KnowledgeStore, questions: list[dict], mode: str, variants: list) -> dict[str, float]:
    """variants: các hàm biến đổi câu hỏi; điểm là trung bình trên mọi biến thể."""
    rows = []
    for change in variants:
        for q in questions:
            docs, gold = rank_docs(store, change(q["question"]), mode), set(q["relevant_docs"])
            row = {f"R@{k}": len(gold & set(docs[:k])) / len(gold) for k in (1, 3, 5)}
            row["Hit@1"] = float(bool(gold & set(docs[:1])))
            row["MRR@10"] = next((1 / i for i, d in enumerate(docs, 1) if d in gold), 0.0)
            rows.append(row)
    return {k: statistics.mean(r[k] for r in rows) for k in KEYS}


def table(first: str, rows: list[tuple[str, dict]]) -> list[str]:
    out = [f"| {first} | Hit@1 | Recall@1 | Recall@3 | Recall@5 | MRR@10 |", "|---|---|---|---|---|---|"]
    return out + [f"| {n} | " + " | ".join(f"{r[k]:.3f}" for k in KEYS) + " |" for n, r in rows] + [""]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    s = get_settings()
    questions = json.loads((ROOT / "data/eval/retrieval_questions.json").read_text(encoding="utf-8"))

    def build(size: int = s.chunk_size, overlap: int = s.chunk_overlap) -> KnowledgeStore:
        # Luôn dùng vector hashing để ai chạy lại cũng ra cùng kết quả
        st = KnowledgeStore(build_embedder("hashing", ""), in_memory=True)
        st.ingest_directory(s.knowledge_dir, size, overlap)
        return st

    kinds = {
        "Có dấu": [lambda t: t],
        "Không dấu": [strip_accents],
        "Gõ sai chính tả": [lambda t, n=n: add_typos(t, n) for n in TYPO_SEEDS],
    }
    results: dict[str, dict[str, dict]] = {k: {} for k in kinds}
    for code, _, fn, mode in CONFIGS:
        with tokenizer(fn):
            store = build()
            for kind, variants in kinds.items():
                results[kind][code] = score(store, questions, mode, variants)

    names = {code: f"{code}. {name}" for code, name, _, _ in CONFIGS}
    out = ["# So sánh các cấu hình tìm kiếm", "",
           f"{len(questions)} câu hỏi có nhãn tài liệu đúng, kho {len(store.documents())} tài liệu, {store.size} đoạn. "
           "Tạo bằng `python -m scripts.eval_compare`, không gọi LLM.", "",
           "## Tổng hợp MRR@10", "", "| Cấu hình | " + " | ".join(kinds) + " | Trung bình |", "|---|---|---|---|---|"]
    for code, name in names.items():
        vals = [results[k][code]["MRR@10"] for k in kinds]
        out.append(f"| {name} | " + " | ".join(f"{v:.3f}" for v in [*vals, statistics.mean(vals)]) + " |")
    out.append("")
    for kind in kinds:
        out += [f"## {kind}", ""] + table("Cấu hình", [(names[c], r) for c, r in results[kind].items()])
    out += [f"Ví dụ câu gõ sai: “{add_typos(questions[0]['question'], 0)}” (gốc: “{questions[0]['question']}”)", ""]

    rows = []
    for size, overlap in ((300, 50), (600, 100), (900, 150), (1500, 200)):
        st = build(size, overlap)
        rows.append((f"{size} / {overlap} ({st.size} đoạn)", score(st, questions, "hybrid", kinds["Có dấu"])))
    out += ["## Độ dài đoạn / chồng lấn (C6, có dấu)", ""] + table("Ký tự", rows)

    with without_title():
        bare = build()
        no_title = {k: score(bare, questions, "hybrid", v) for k, v in kinds.items()}
    out += ["## Ghép tiêu đề vào đoạn (C6)", ""] + table("Cách làm", [
        row for k in kinds for row in ((f"{k}, không ghép", no_title[k]), (f"{k}, có ghép (đang dùng)", results[k]["C6"]))])

    out += ["## Từng câu: C3 (BM25) và C6 (Hybrid), Hit@1", "",
            "| Kiểu gõ | Cả hai đúng | Chỉ C3 đúng | Chỉ C6 đúng | Cả hai sai |", "|---|---|---|---|---|"]
    store = build()
    for kind in ("Có dấu", "Không dấu"):
        n = {(a, b): 0 for a in (True, False) for b in (True, False)}
        for q in questions:
            text, gold = kinds[kind][0](q["question"]), set(q["relevant_docs"])
            n[tuple(bool(gold & set(rank_docs(store, text, m)[:1])) for m in ("sparse", "hybrid"))] += 1
        out.append(f"| {kind} | {n[True, True]} | {n[True, False]} | {n[False, True]} | {n[False, False]} |")

    md = "\n".join(out) + "\n"
    print(md)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")


if __name__ == "__main__":
    main()
