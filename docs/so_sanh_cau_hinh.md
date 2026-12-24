# So sánh các cấu hình tìm kiếm

51 câu hỏi có nhãn tài liệu đúng, kho 20 tài liệu, 120 đoạn. Tạo bằng `python -m scripts.eval_compare`, không gọi LLM.

## Tổng hợp MRR@10

| Cấu hình | Có dấu | Không dấu | Gõ sai chính tả | Trung bình |
|---|---|---|---|---|
| C1. BM25, chỉ âm tiết | 0.935 | 0.305 | 0.898 | 0.712 |
| C2. BM25, thêm cặp âm tiết | 0.951 | 0.309 | 0.879 | 0.713 |
| C3. BM25, thêm bản không dấu | 0.948 | 0.909 | 0.878 | 0.911 |
| C4. Vector (hashing) | 0.854 | 0.854 | 0.761 | 0.823 |
| C5. Hybrid = C2 + C4 | 0.931 | 0.689 | 0.860 | 0.827 |
| C6. Hybrid = C3 + C4 (đang dùng) | 0.933 | 0.897 | 0.844 | 0.891 |

## Có dấu

| Cấu hình | Hit@1 | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|---|
| C1. BM25, chỉ âm tiết | 0.882 | 0.824 | 0.971 | 0.980 | 0.935 |
| C2. BM25, thêm cặp âm tiết | 0.922 | 0.873 | 0.980 | 0.980 | 0.951 |
| C3. BM25, thêm bản không dấu | 0.902 | 0.853 | 1.000 | 1.000 | 0.948 |
| C4. Vector (hashing) | 0.765 | 0.725 | 0.941 | 0.951 | 0.854 |
| C5. Hybrid = C2 + C4 | 0.882 | 0.833 | 0.951 | 1.000 | 0.931 |
| C6. Hybrid = C3 + C4 (đang dùng) | 0.882 | 0.833 | 0.980 | 1.000 | 0.933 |

## Không dấu

| Cấu hình | Hit@1 | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|---|
| C1. BM25, chỉ âm tiết | 0.196 | 0.176 | 0.324 | 0.402 | 0.305 |
| C2. BM25, thêm cặp âm tiết | 0.196 | 0.176 | 0.324 | 0.422 | 0.309 |
| C3. BM25, thêm bản không dấu | 0.843 | 0.794 | 0.971 | 1.000 | 0.909 |
| C4. Vector (hashing) | 0.765 | 0.725 | 0.941 | 0.951 | 0.854 |
| C5. Hybrid = C2 + C4 | 0.549 | 0.490 | 0.725 | 0.902 | 0.689 |
| C6. Hybrid = C3 + C4 (đang dùng) | 0.804 | 0.755 | 0.971 | 1.000 | 0.897 |

## Gõ sai chính tả

| Cấu hình | Hit@1 | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|---|
| C1. BM25, chỉ âm tiết | 0.835 | 0.784 | 0.951 | 0.975 | 0.898 |
| C2. BM25, thêm cặp âm tiết | 0.804 | 0.755 | 0.939 | 0.975 | 0.879 |
| C3. BM25, thêm bản không dấu | 0.796 | 0.749 | 0.959 | 0.976 | 0.878 |
| C4. Vector (hashing) | 0.647 | 0.602 | 0.839 | 0.906 | 0.761 |
| C5. Hybrid = C2 + C4 | 0.776 | 0.731 | 0.920 | 0.967 | 0.860 |
| C6. Hybrid = C3 + C4 (đang dùng) | 0.753 | 0.708 | 0.900 | 0.955 | 0.844 |

Ví dụ câu gõ sai: “Huyết áp bao nhiêu htì được coi là cao huyết áp?” (gốc: “Huyết áp bao nhiêu thì được coi là cao huyết áp?”)

## Độ dài đoạn / chồng lấn (C6, có dấu)

| Ký tự | Hit@1 | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|---|
| 300 / 50 (224 đoạn) | 0.843 | 0.794 | 0.980 | 1.000 | 0.917 |
| 600 / 100 (137 đoạn) | 0.863 | 0.814 | 1.000 | 1.000 | 0.925 |
| 900 / 150 (120 đoạn) | 0.882 | 0.833 | 0.980 | 1.000 | 0.933 |
| 1500 / 200 (119 đoạn) | 0.882 | 0.833 | 0.980 | 1.000 | 0.933 |

## Ghép tiêu đề vào đoạn (C6)

| Cách làm | Hit@1 | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|---|
| Có dấu, không ghép | 0.745 | 0.696 | 0.980 | 1.000 | 0.857 |
| Có dấu, có ghép (đang dùng) | 0.882 | 0.833 | 0.980 | 1.000 | 0.933 |
| Không dấu, không ghép | 0.745 | 0.696 | 0.951 | 0.980 | 0.855 |
| Không dấu, có ghép (đang dùng) | 0.804 | 0.755 | 0.971 | 1.000 | 0.897 |
| Gõ sai chính tả, không ghép | 0.616 | 0.571 | 0.853 | 0.912 | 0.751 |
| Gõ sai chính tả, có ghép (đang dùng) | 0.753 | 0.708 | 0.900 | 0.955 | 0.844 |

## Từng câu: C3 (BM25) và C6 (Hybrid), Hit@1

| Kiểu gõ | Cả hai đúng | Chỉ C3 đúng | Chỉ C6 đúng | Cả hai sai |
|---|---|---|---|---|
| Có dấu | 44 | 2 | 1 | 4 |
| Không dấu | 38 | 5 | 3 | 5 |
