# Kết quả đánh giá truy xuất

- Số câu hỏi: 51; k = 5; embedding: `hashing-1024`

| Chế độ | Hit@5 | Recall@5 | MRR | nDCG@5 |
|---|---|---|---|---|
| BM25 (từ khoá) | 1.000 | 1.000 | 0.948 | 0.961 |
| Vector (ngữ nghĩa) | 0.961 | 0.951 | 0.850 | 0.873 |
| Hybrid (RRF) | 1.000 | 1.000 | 0.933 | 0.950 |

Câu hỏi hybrid không tìm thấy tài liệu đúng trong top-5: không có
