# So sánh mô hình embedding và rerank

51 câu hỏi, 20 tài liệu, 120 đoạn. Embedding `intfloat/multilingual-e5-small`, reranker `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (chấm lại 10 đoạn đầu), chạy bằng CPU. Lỗi chính tả tạo 2 lần; thời gian đo trên 15 câu.

## Tổng hợp MRR@10

| Cấu hình | Có dấu | Không dấu | Gõ sai chính tả | Trung bình | Trung vị (ms/câu) |
|---|---|---|---|---|---|
| BM25 | 0.948 | 0.909 | 0.843 | 0.900 | 1 |
| Vector hashing | 0.854 | 0.854 | 0.759 | 0.822 | 3 |
| Vector E5 | 0.975 | 0.434 | 0.892 | 0.767 | 10 |
| Hybrid BM25 + hashing (đang dùng) | 0.933 | 0.897 | 0.828 | 0.886 | 3 |
| Hybrid BM25 + E5 | 0.985 | 0.777 | 0.939 | 0.900 | 10 |
| BM25 + Rerank | 0.977 | 0.795 | 0.906 | 0.893 | 509 |
| Hybrid BM25 + hashing + Rerank | 0.990 | 0.821 | 0.933 | 0.915 | 545 |
| Hybrid BM25 + E5 + Rerank | 0.990 | 0.673 | 0.959 | 0.874 | 643 |

## Có dấu

| Cấu hình | Hit@1 | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|---|
| BM25 | 0.902 | 0.853 | 1.000 | 1.000 | 0.948 |
| Vector hashing | 0.765 | 0.725 | 0.941 | 0.951 | 0.854 |
| Vector E5 | 0.961 | 0.902 | 0.961 | 1.000 | 0.975 |
| Hybrid BM25 + hashing (đang dùng) | 0.882 | 0.833 | 0.980 | 1.000 | 0.933 |
| Hybrid BM25 + E5 | 0.980 | 0.922 | 0.980 | 1.000 | 0.985 |
| BM25 + Rerank | 0.961 | 0.902 | 1.000 | 1.000 | 0.977 |
| Hybrid BM25 + hashing + Rerank | 0.980 | 0.922 | 0.990 | 1.000 | 0.990 |
| Hybrid BM25 + E5 + Rerank | 0.980 | 0.922 | 0.990 | 1.000 | 0.990 |

## Không dấu

| Cấu hình | Hit@1 | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|---|
| BM25 | 0.843 | 0.794 | 0.971 | 1.000 | 0.909 |
| Vector hashing | 0.765 | 0.725 | 0.941 | 0.951 | 0.854 |
| Vector E5 | 0.294 | 0.275 | 0.422 | 0.608 | 0.434 |
| Hybrid BM25 + hashing (đang dùng) | 0.804 | 0.755 | 0.971 | 1.000 | 0.897 |
| Hybrid BM25 + E5 | 0.647 | 0.598 | 0.892 | 0.922 | 0.777 |
| BM25 + Rerank | 0.667 | 0.608 | 0.912 | 1.000 | 0.795 |
| Hybrid BM25 + hashing + Rerank | 0.706 | 0.647 | 0.902 | 0.980 | 0.821 |
| Hybrid BM25 + E5 + Rerank | 0.529 | 0.480 | 0.745 | 0.892 | 0.673 |

## Gõ sai chính tả

| Cấu hình | Hit@1 | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|---|
| BM25 | 0.745 | 0.701 | 0.951 | 0.980 | 0.843 |
| Vector hashing | 0.647 | 0.603 | 0.824 | 0.902 | 0.759 |
| Vector E5 | 0.814 | 0.765 | 0.941 | 0.980 | 0.892 |
| Hybrid BM25 + hashing (đang dùng) | 0.735 | 0.686 | 0.892 | 0.946 | 0.828 |
| Hybrid BM25 + E5 | 0.892 | 0.843 | 0.980 | 0.985 | 0.939 |
| BM25 + Rerank | 0.853 | 0.799 | 0.941 | 0.980 | 0.906 |
| Hybrid BM25 + hashing + Rerank | 0.902 | 0.843 | 0.946 | 0.980 | 0.933 |
| Hybrid BM25 + E5 + Rerank | 0.931 | 0.877 | 0.975 | 0.985 | 0.959 |
