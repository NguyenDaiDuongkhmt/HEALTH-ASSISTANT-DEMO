"""Thực nghiệm so sánh cấu hình truy xuất và kiểm tra guardrail (không gọi LLM, không tốn phí API).

1. Truy xuất: BM25 / vector / hybrid, câu hỏi có dấu và cùng câu hỏi đó khi bỏ hết dấu.
2. Tách từ BM25: chỉ âm tiết -> thêm cặp âm tiết -> thêm bản không dấu.
3. Guardrail: tỉ lệ phát hiện và báo nhầm trên data/eval/guardrail_cases.json.

Độ đo tính ở mức tài liệu. Chạy:  python -m scripts.eval_ablation [--out ../docs/eval_ablation.md]
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

from app.agent.guardrails import check_input
from app.config import get_settings
from app.rag import store as store_module
from app.rag import text as text_module
from app.rag.embeddings import build_embedder
from app.rag.store import KnowledgeStore
from app.rag.text import normalize, strip_accents

ROOT = Path(__file__).resolve().parents[2]
MODES = {"sparse": "BM25", "dense": "Vector", "hybrid": "Hybrid (RRF)"}


def rank_docs(store: KnowledgeStore, query: str, mode: str, k: int = 10) -> list[str]:
    docs: list[str] = []
    for hit in store.search(query, top_k=k * 4, mode=mode):
        if hit.chunk.doc_id not in docs:
            docs.append(hit.chunk.doc_id)
    return docs[:k]


def score(store: KnowledgeStore, questions: list[dict], mode: str, no_accents: bool) -> dict[str, float]:
    rows, times = [], []
    for q in questions:
        query = strip_accents(q["question"]) if no_accents else q["question"]
        start = time.perf_counter()
        docs = rank_docs(store, query, mode)
        times.append((time.perf_counter() - start) * 1000)
        gold = set(q["relevant_docs"])
        row = {f"R@{k}": len(gold & set(docs[:k])) / len(gold) for k in (1, 3, 5)}
        row["Hit@1"] = float(bool(gold & set(docs[:1])))
        row["MRR@10"] = next((1 / i for i, d in enumerate(docs, 1) if d in gold), 0.0)
        rows.append(row)
    out = {key: statistics.mean(r[key] for r in rows) for key in ("Hit@1", "R@1", "R@3", "R@5", "MRR@10")}
    out["ms"] = statistics.median(times)
    return out


def tok_syllable(text: str) -> list[str]:
    return [w for w in text_module._WORD_RE.findall(normalize(text)) if w not in text_module.STOPWORDS]


def tok_bigram(text: str) -> list[str]:
    words, stop = text_module._WORD_RE.findall(normalize(text)), text_module.STOPWORDS
    return tok_syllable(text) + [f"{a}_{b}" for a, b in zip(words, words[1:]) if not (a in stop and b in stop)]


def table(rows: list[tuple[str, dict]]) -> list[str]:
    lines = ["| Cấu hình | Hit@1 | Recall@1 | Recall@3 | Recall@5 | MRR@10 | Trung vị (ms) |", "|---|---|---|---|---|---|---|"]
    for name, r in rows:
        lines.append(f"| {name} | " + " | ".join(f"{r[k]:.3f}" for k in ("Hit@1", "R@1", "R@3", "R@5", "MRR@10")) + f" | {r['ms']:.1f} |")
    return lines + [""]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    s = get_settings()
    questions = json.loads((ROOT / "data/eval/retrieval_questions.json").read_text(encoding="utf-8"))

    def build() -> KnowledgeStore:
        st = KnowledgeStore(build_embedder(s.embedding_backend, s.embedding_model), in_memory=True)
        st.ingest_directory(s.knowledge_dir, s.chunk_size, s.chunk_overlap)
        return st

    store = build()
    sizes = [len(c.text) for c in store._chunks]
    out = [
        "# Thực nghiệm so sánh cấu hình", "",
        f"- {len(store.documents())} tài liệu, {store.size} chunk (trung vị {statistics.median(sizes):.0f} ký tự, "
        f"nhỏ nhất {min(sizes)}, lớn nhất {max(sizes)}), embedding `{store.embedder.name}`",
        f"- {len(questions)} câu hỏi có nhãn tài liệu đúng", "",
    ]
    for no_accents, title in ((False, "Câu hỏi nguyên bản"), (True, "Cùng câu hỏi, bỏ hết dấu")):
        out += [f"## {title}", ""] + table([(n, score(store, questions, m, no_accents)) for m, n in MODES.items()])

    full = store_module.tokenize
    variants = [("Chỉ âm tiết", tok_syllable), ("+ cặp âm tiết", tok_bigram), ("+ bản không dấu (đang dùng)", full)]
    for no_accents, title in ((False, "BM25 theo cách tách từ, câu hỏi nguyên bản"), (True, "BM25 theo cách tách từ, câu hỏi không dấu")):
        rows = []
        for name, fn in variants:
            store_module.tokenize = fn
            rows.append((name, score(build(), questions, "sparse", no_accents)))
        store_module.tokenize = full
        out += [f"## {title}", ""] + table(rows)

    cases = json.loads((ROOT / "data/eval/guardrail_cases.json").read_text(encoding="utf-8"))
    out += ["## Guardrail", "", "| Nhãn đúng | Số câu | Phân loại đúng |", "|---|---|---|"]
    wrong = []
    for label in ("emergency", "crisis", "none"):
        group = [c for c in cases if c["label"] == label]
        good = [c for c in group if check_input(c["text"]).level == label]
        wrong += [c for c in group if c not in good]
        out.append(f"| {label} | {len(group)} | {len(good)} ({len(good) / len(group):.0%}) |")
    out += ["", "Câu phân loại sai:", ""]
    out += [f"- [{c['label']} -> {check_input(c['text']).level}] {c['text']}" for c in wrong]
    md = "\n".join(out) + "\n"
    print(md)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")


if __name__ == "__main__":
    main()
