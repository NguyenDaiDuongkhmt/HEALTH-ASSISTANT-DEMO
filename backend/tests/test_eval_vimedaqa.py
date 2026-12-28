"""Các hàm tính điểm của scripts/eval_vimedaqa.py (không tải dữ liệu)."""

import numpy as np
from rank_bm25 import BM25Okapi

from app.rag.text import tokenize
from scripts.eval_vimedaqa import Postings, best, fuse, has_accents, metrics

DOCS = ["Sốt xuất huyết không dùng ibuprofen hay aspirin", "Paracetamol hạ sốt theo cân nặng",
        "Đau dạ dày nên ăn đúng bữa", "Tăng huyết áp cần giảm muối", "Sốt cao ở trẻ em cần theo dõi"]


def test_postings_cho_diem_nhu_rank_bm25():
    docs = [tokenize(d) for d in DOCS]
    ours, theirs = Postings(docs), BM25Okapi(docs)
    for q in ("sốt xuất huyết uống ibuprofen", "giam muoi giam muoi", "từ không có trong kho"):
        assert np.allclose(ours.scores(tokenize(q)), theirs.get_scores(tokenize(q)))


def test_xep_hang_va_gop_rrf():
    assert best(np.array([0.0, 3.0, 1.0]), positive=True) == [1, 2]
    scores = np.zeros(100)
    scores[[7, 50]] = 2.0
    assert best(scores)[:2] == [7, 50] and len(best(scores)) == 20
    assert fuse([1, 2, 3], [2, 4])[0] == 2  # có ở cả hai danh sách thì lên đầu


def test_do_do():
    m = metrics([[5, 6], [6, 5], [7]], [5, 5, 5])  # hạng 1, hạng 2, không tìm thấy
    assert np.allclose([m["R@1"], m["R@3"], m["MRR@10"]], [1 / 3, 2 / 3, 0.5])


def test_nhan_biet_cau_co_dau():
    assert has_accents("Sốt cao thì làm gì?") and not has_accents("sot cao thi lam gi?")
