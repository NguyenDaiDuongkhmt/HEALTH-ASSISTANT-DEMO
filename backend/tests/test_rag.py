from app.rag.ingest import parse_front_matter
from app.rag.text import split_markdown_sections, split_text, strip_accents, tokenize


def test_strip_accents_and_tokenize():
    assert strip_accents("Sốt xuất huyết Đà Nẵng") == "Sot xuat huyet Da Nang"
    toks = tokenize("Bệnh tăng huyết áp")
    assert "huyết" in toks and "huyết_áp" in toks and "huyet_ap" in toks
    assert "và" not in tokenize("ăn và uống")


def test_front_matter_and_sections():
    meta, body = parse_front_matter("---\ntitle: A\ncategory: b\n---\n# A\n## Mục 1\nnội dung 1\n## Mục 2\nnội dung 2\n")
    assert meta == {"title": "A", "category": "b"}
    secs = split_markdown_sections(body)
    assert [s for s, _ in secs] == ["Mục 1", "Mục 2"]


def test_split_text_respects_size():
    text = "\n\n".join(f"Đoạn {i}. " + "chữ " * 60 for i in range(10))
    chunks = split_text(text, 400, 50)
    assert len(chunks) > 3
    assert all(len(c) <= 600 for c in chunks)


def test_hybrid_search_finds_relevant_doc(knowledge):
    hits = knowledge.search("dấu hiệu cảnh báo sốt xuất huyết", top_k=3)
    assert hits[0].chunk.doc_id == "sot-xuat-huyet"
    assert hits[0].dense_rank is not None or hits[0].sparse_rank is not None


def test_search_without_accents(knowledge):
    hits = knowledge.search("cach pha oresol cho tre tieu chay", top_k=3)
    assert "tieu-chay-va-mat-nuoc" in [h.chunk.doc_id for h in hits]


def test_category_filter(knowledge):
    hits = knowledge.search("sốt", top_k=5, category="nhi-khoa")
    assert hits and all(h.chunk.metadata["category"] == "nhi-khoa" for h in hits)


def test_documents_listing(knowledge):
    docs = knowledge.documents()
    assert len(docs) == 20
    assert all(d["chunks"] > 0 for d in docs)
