"""Đo truy xuất trên bộ dữ liệu công khai ViMedAQA (không gọi LLM, không tốn phí API).

ViMedAQA (Tran và cộng sự, ACL 2024 Student Research Workshop) có hơn 44 nghìn câu hỏi y tế
tiếng Việt, mỗi câu kèm đoạn văn làm căn cứ và đáp án. Kho tìm kiếm ở đây là mọi đoạn văn duy
nhất của bộ dữ liệu; câu hỏi lấy từ tập test. Kho này chỉ dùng để đo, không nạp vào ứng dụng.

Cài thêm:  pip install pyarrow onnxruntime "tokenizers<1" huggingface_hub
Chạy:      python -m scripts.eval_vimedaqa [--out ../docs/so_sanh_vimedaqa.md]
           --no-models   bỏ E5 và rerank, chỉ cần pyarrow, xong trong khoảng 2 phút (chạy đủ thì lâu hơn nhiều vì rerank chậm trên CPU)
           --limit 200   chạy thử trên 200 câu
Dữ liệu và kết quả trung gian nằm ở storage/vimedaqa (không đưa lên git: trang tải không ghi giấy phép).
"""

from __future__ import annotations

import argparse
import os
import random
import statistics
import time
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from app.config import BACKEND_DIR
from app.rag.embeddings import HashingEmbedder
from app.rag.store import RRF_K
from app.rag.text import Chunk, strip_accents, tokenize
from scripts.eval_ablation import tok_bigram, tok_syllable
from scripts.eval_compare import add_typos
from scripts.eval_models import E5, RERANK_POOL, RERANKER, E5Embedder, OnnxModel

REPO, REVISION = "tmnam20/ViMedAQA", "1b36d77118a7eb5a64d94be33d3b672dea45b989"
FOLDER = BACKEND_DIR / "storage" / "vimedaqa"
TOPICS = {0: "Bộ phận cơ thể", 1: "Bệnh", 2: "Thuốc", 3: "Dược liệu"}
POOL = 20  # giống ứng dụng: mỗi bên lấy 20 đoạn rồi gộp bằng RRF
KEYS = ("R@1", "R@3", "R@5", "MRR@10")
TIMED_QUESTIONS = 15
RERANK_QUESTIONS = 1000  # rerank chậm nên chỉ đo trên một phần câu hỏi, chọn ngẫu nhiên
C8 = "C8. Hybrid = C3 + C7"
C9 = "C9. Tự chọn: có dấu dùng C8, không dấu dùng C3"


def load_rows() -> list[dict]:
    import httpx
    import pyarrow.parquet as pq

    FOLDER.mkdir(parents=True, exist_ok=True)
    rows = []
    for split in ("train", "validation", "test"):
        f = FOLDER / f"{split}-{REVISION[:7]}.parquet"
        if not f.exists():
            url = f"https://huggingface.co/datasets/{REPO}/resolve/{REVISION}/all/{split}-00000-of-00001.parquet"
            r = httpx.get(url, follow_redirects=True, timeout=120)
            r.raise_for_status()
            f.write_bytes(r.content)
        rows += [{**r, "split": split} for r in pq.read_table(f).to_pylist() if r["context"].strip()]
    return rows


def passage_text(row: dict) -> str:
    # Cùng cách ghép tiêu đề với ứng dụng: tên bài — đề mục, rồi tới nội dung
    return Chunk("", "", row["keyword"], row["title"], row["context"]).embedding_text()


class Postings:
    """BM25 cho kho lớn: cùng công thức với rank_bm25.BM25Okapi, chỉ cộng điểm ở đoạn có chứa từ."""

    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75, epsilon: float = 0.25):
        self.size = len(docs)
        length = np.array([len(d) for d in docs], dtype=float)
        norm = k1 * (1 - b + b * length / length.mean())
        found: dict[str, list[tuple[int, int]]] = {}
        for i, doc in enumerate(docs):
            for word, n in Counter(doc).items():
                found.setdefault(word, []).append((i, n))
        idf = {w: np.log(self.size - len(p) + 0.5) - np.log(len(p) + 0.5) for w, p in found.items()}
        floor = epsilon * sum(idf.values()) / len(idf)
        self.words = {}
        for word, posting in found.items():
            ids, tf = np.array(posting).T
            self.words[word] = (ids, (idf[word] if idf[word] >= 0 else floor) * tf * (k1 + 1) / (tf + norm[ids]))

    def scores(self, query: list[str]) -> np.ndarray:
        out = np.zeros(self.size)
        for word in query:
            if word in self.words:
                ids, weight = self.words[word]
                out[ids] += weight
        return out


def best(scores: np.ndarray, positive: bool = False) -> list[int]:
    top = np.arange(len(scores)) if len(scores) <= POOL else np.argpartition(-scores, POOL)[:POOL]
    top = top[np.lexsort((top, -scores[top]))]
    return [int(i) for i in top if not positive or scores[i] > 0]


def has_accents(text: str) -> bool:
    return strip_accents(text) != text


def fuse(dense: list[int], sparse: list[int]) -> list[int]:
    points: dict[int, float] = {}
    for ranked in (dense, sparse):
        for rank, i in enumerate(ranked, 1):
            points[i] = points.get(i, 0.0) + 1.0 / (RRF_K + rank)
    return sorted(points, key=points.get, reverse=True)


def metrics(ranked: list[list[int]], gold: list[int]) -> dict[str, float]:
    ranks = np.array([r.index(g) + 1 if g in r else 10**6 for r, g in zip(ranked, gold)])
    out = {f"R@{k}": float((ranks <= k).mean()) for k in (1, 3, 5)}
    return {**out, "MRR@10": float(np.where(ranks <= 10, 1 / ranks, 0).mean())}


def _hash(text: str) -> np.ndarray:
    return np.array(HashingEmbedder()._embed(text), dtype=np.float32)


def e5_matrix(e5: E5Embedder, texts: list[str], name: str, embed) -> np.ndarray:
    """Vector E5, tính một lần rồi lưu lại. Xếp theo độ dài để mỗi lô ít phải đệm."""
    f = FOLDER / f"e5-{name}-{REVISION[:7]}-{len(texts)}.npy"
    if not f.exists():
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        out = np.zeros((len(texts), e5.dim), dtype=np.float32)
        out[order] = np.array(embed([texts[i] for i in order]), dtype=np.float32)
        np.save(f, out)
    return np.load(f)


class PairScorer:
    """Điểm rerank của từng cặp (câu hỏi, đoạn); lưu lại để chạy tiếp được khi bị ngắt."""

    def __init__(self, model: OnnxModel, questions: list[str], passages: list[str], name: str):
        self.model, self.questions, self.passages = model, questions, passages
        self.file = FOLDER / f"rerank-{name}-{REVISION[:7]}-{len(questions)}.npz"
        self.known: dict[tuple[int, int], float] = {}
        if self.file.exists():
            z = np.load(self.file)
            self.known = {(int(q), int(p)): float(s) for q, p, s in zip(z["q"], z["p"], z["s"])}

    def add(self, pairs: set[tuple[int, int]]) -> None:
        todo = sorted(pairs - self.known.keys(), key=lambda x: len(self.passages[x[1]]))
        for start in range(0, len(todo), 8):
            batch = todo[start : start + 8]
            logits, _ = self.model.run([(self.questions[q], self.passages[p]) for q, p in batch])
            self.known.update(zip(batch, map(float, logits[:, 0])))
            if start % 4000 == 0 and start:
                self.save()
                print(f"  rerank {start}/{len(todo)}", flush=True)
        self.save()

    def save(self) -> None:
        q, p = np.array(list(self.known)).T
        np.savez(self.file, q=q, p=p, s=np.array(list(self.known.values())))

    def order(self, q: int, ranked: list[int]) -> list[int]:
        return sorted(ranked[:RERANK_POOL], key=lambda p: -self.known[q, p]) + ranked[RERANK_POOL:]


def vn(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def table(first: str, rows: list[tuple[str, dict]]) -> list[str]:
    out = [f"| {first} | Recall@1 | Recall@3 | Recall@5 | MRR@10 |", "|---|---|---|---|---|"]
    cells = [[*(f"{r[k]:.1%}" for k in KEYS[:3]), f"{r['MRR@10']:.3f}"] for _, r in rows]
    return out + [f"| {n} | " + " | ".join(c) + " |" for (n, _), c in zip(rows, cells)] + [""]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-models", action="store_true")
    ap.add_argument("--models-dir", type=Path)
    args = ap.parse_args()

    rows = load_rows()
    first_row: dict[str, dict] = {}
    for r in rows:
        first_row.setdefault(r["context"], r)
    passages, where = list(first_row.values()), {c: i for i, c in enumerate(first_row)}
    tests = [r for r in rows if r["split"] == "test"][: args.limit or None]
    gold = [where[r["context"]] for r in tests]
    texts, bare = [passage_text(r) for r in passages], [r["context"] for r in passages]
    asked = [r["question"] for r in tests]
    kinds = {"Có dấu": asked, "Không dấu": [strip_accents(q) for q in asked],
             "Gõ sai chính tả": [add_typos(q, 0) for q in asked]}
    print(f"{len(rows)} câu hỏi, {len(passages)} đoạn, {len(tests)} câu thử", flush=True)

    # ranked[kiểu gõ][cấu hình] = danh sách đoạn xếp hạng của từng câu
    ranked: dict[str, dict[str, list[list[int]]]] = {k: {} for k in kinds}
    no_title: dict[str, dict[str, list[list[int]]]] = {k: {} for k in kinds}
    with Pool(os.cpu_count()) as pool:
        def bm25(tok, docs: list[str]) -> dict[str, list[list[int]]]:
            index = Postings(pool.map(tok, docs, 200))
            return {k: [best(index.scores(q), positive=True) for q in pool.map(tok, qs, 100)] for k, qs in kinds.items()}

        def hashing(docs: list[str]) -> dict[str, list[list[int]]]:
            matrix = np.stack(pool.map(_hash, docs, 200))
            return {k: [best(matrix @ v) for v in pool.map(_hash, qs, 100)] for k, qs in kinds.items()}

        c1, c2, c3 = (bm25(tok, texts) for tok in (tok_syllable, tok_bigram, tokenize))
        c4, bare3, bare4 = hashing(texts), bm25(tokenize, bare), hashing(bare)
    names = ["C1. BM25, chỉ âm tiết", "C2. BM25, thêm cặp âm tiết", "C3. BM25, thêm bản không dấu",
             "C4. Vector hashing", "C5. Hybrid = C2 + C4", "C6. Hybrid = C3 + C4 (đang dùng)"]
    for k in kinds:
        c5, c6 = ([fuse(d, s) for d, s in zip(c4[k], sparse[k])] for sparse in (c2, c3))
        ranked[k] = dict(zip(names, (c1[k], c2[k], c3[k], c4[k], c5, c6)))
        no_title[k] = {names[2]: bare3[k], names[5]: [fuse(d, s) for d, s in zip(bare4[k], bare3[k])]}
    print("xong C1-C6", flush=True)

    ms: list[tuple[str, float]] = []
    reranked = []
    if not args.no_models:
        local = args.models_dir
        e5 = E5Embedder(OnnxModel(E5, local and local / "e5"))
        cross = OnnxModel(RERANKER, local and local / "rr")
        matrix = e5_matrix(e5, texts, "doan", e5.embed_documents)
        print("xong vector E5", flush=True)
        for n, (k, qs) in enumerate(kinds.items()):
            vectors = e5_matrix(e5, qs, f"hoi{n}", lambda ts: e5._embed([f"query: {t}" for t in ts]))
            dense = [best(matrix @ v) for v in vectors]
            ranked[k]["C7. Vector E5"] = dense
            sparse = ranked[k][names[2]]
            ranked[k][C8] = [fuse(d, s) for d, s in zip(dense, sparse)]
            ranked[k][C9] = [h if has_accents(q) else s for q, h, s in zip(qs, ranked[k][C8], sparse)]
        for n, k in enumerate(("Có dấu", "Không dấu")):  # rerank chậm nên bỏ kiểu gõ sai
            scorer = PairScorer(cross, kinds[k], texts, f"hoi{n}")
            picked = random.Random(0).sample(range(len(tests)), min(RERANK_QUESTIONS, len(tests)))
            scorer.add({(q, p) for q in picked for p in ranked[k][C8][q][:RERANK_POOL]})
            target = [gold[q] for q in picked]
            for name in (names[2], C8):
                reranked.append((f"{k}, {name}", metrics([ranked[k][name][q] for q in picked], target)))
            reranked.append((f"{k}, C10. C8 + Rerank", metrics([scorer.order(q, ranked[k][C8][q]) for q in picked], target)))
            print(f"xong rerank: {k}", flush=True)
        for label, run in (
            ("Vector E5 cho câu hỏi", lambda q, r: e5.embed_query(q)),
            (f"Rerank {RERANK_POOL} đoạn", lambda q, r: cross.run([(q, texts[p]) for p in r[:RERANK_POOL]])),
        ):
            times = []
            for q, r in list(zip(asked, ranked["Có dấu"][names[5]]))[:TIMED_QUESTIONS]:
                start = time.perf_counter()
                run(q, r)
                times.append((time.perf_counter() - start) * 1000)
            ms.append((label, statistics.median(times)))

    words = [len(r["context"].split()) for r in passages]
    nameless = statistics.mean(r["keyword"].lower() not in r["context"].lower() for r in passages)
    margin = 1.96 * 0.5 / len(tests) ** 0.5
    out = ["# Truy xuất trên bộ dữ liệu ViMedAQA", "",
           f"Nguồn: [{REPO}](https://huggingface.co/datasets/{REPO}), bản `{REVISION[:7]}`; Tran và cộng sự, "
           "[ViMedAQA](https://aclanthology.org/2024.acl-srw.31/), ACL 2024 SRW. Nội dung gốc từ youmed.vn. "
           "Tạo bằng `python -m scripts.eval_vimedaqa`, không gọi LLM.", "",
           f"- {vn(len(rows))} câu hỏi (đã bỏ câu có đoạn văn trống), {vn(len(passages))} đoạn văn duy nhất, "
           f"{vn(len({r['article_url'] for r in rows}))} bài viết.",
           f"- Kho gồm mọi đoạn văn; đo trên {vn(len(tests))} câu của tập test. Mỗi câu có đúng 1 đoạn chuẩn.",
           f"- Đoạn dài trung vị {statistics.median(words):.0f} từ, có {sum(w > 512 for w in words)} đoạn dài hơn 512 từ. "
           f"{nameless:.0%} số đoạn không nhắc tới tên bài (tên bệnh, thuốc, bộ phận cơ thể hoặc dược liệu).",
           f"- Sai số do chọn mẫu tối đa khoảng ±{margin * 100:.1f} điểm phần trăm (khoảng tin cậy 95%).",
           "- Đoạn khác cũng trả lời được câu hỏi vẫn bị tính là sai, nên điểm có thể thấp hơn thực tế.",
           f"- E5 là `{E5}`; rerank là `{RERANKER}`, chấm lại {RERANK_POOL} đoạn đầu.", ""]
    n_topic, n_test = Counter(r["topic"] for r in passages), Counter(r["topic"] for r in tests)
    out += ["## Chủ đề", "", "| Chủ đề | Số đoạn | Số câu thử |", "|---|---|---|"]
    out += [f"| {name} | {vn(n_topic[t])} | {vn(n_test[t])} |" for t, name in TOPICS.items()] + [""]
    scores = {k: {n: metrics(r, gold) for n, r in by.items()} for k, by in ranked.items()}
    out += ["## Tổng hợp MRR@10", "", "| Cấu hình | " + " | ".join(kinds) + " | Trung bình |", "|---|---|---|---|---|"]
    for name in ranked["Gõ sai chính tả"]:
        vals = [scores[k][name]["MRR@10"] for k in kinds]
        out.append(f"| {name} | " + " | ".join(f"{v:.3f}" for v in [*vals, statistics.mean(vals)]) + " |")
    out.append("")
    for k in kinds:
        out += [f"## {k}", ""] + table("Cấu hình", list(scores[k].items()))
    out += ["## Ghép tiêu đề vào đoạn", ""] + table("Cách làm", [
        row for k in kinds for n in no_title[k]
        for row in ((f"{k}, {n[:2]}, không ghép", metrics(no_title[k][n], gold)), (f"{k}, {n[:2]}, có ghép", scores[k][n]))])
    out += ["## Theo chủ đề (câu có dấu), Recall@1", "",
            "| Cấu hình | " + " | ".join(TOPICS.values()) + " |", "|---|" + "---|" * len(TOPICS)]
    for name, r in ranked["Có dấu"].items():
        part = [[i for i, t in enumerate(tests) if t["topic"] == topic] for topic in TOPICS]
        out.append(f"| {name} | " + " | ".join(
            f"{metrics([r[i] for i in p], [gold[i] for i in p])['R@1']:.1%}" if p else "-" for p in part) + " |")
    if reranked:
        out += ["", f"## Rerank (cùng {vn(min(RERANK_QUESTIONS, len(tests)))} câu chọn ngẫu nhiên)", ""] + table("Cấu hình", reranked)
    if ms:
        out += ["", "## Thời gian thêm mỗi câu (CPU, trung vị)", ""] + [f"- {n}: {t:.0f} ms" for n, t in ms]
    md = "\n".join(out).rstrip() + "\n"
    print(md)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")


if __name__ == "__main__":
    main()
