# Truy xuất trên bộ dữ liệu ViMedAQA

Nguồn: [tmnam20/ViMedAQA](https://huggingface.co/datasets/tmnam20/ViMedAQA), bản `1b36d77`; Tran và cộng sự, [ViMedAQA](https://aclanthology.org/2024.acl-srw.31/), ACL 2024 SRW. Nội dung gốc từ youmed.vn. Tạo bằng `python -m scripts.eval_vimedaqa`, không gọi LLM.

- 44.228 câu hỏi (đã bỏ câu có đoạn văn trống), 17.957 đoạn văn duy nhất, 1.935 bài viết.
- Kho gồm mọi đoạn văn; đo trên 2.213 câu của tập test. Mỗi câu có đúng 1 đoạn chuẩn.
- Đoạn dài trung vị 89 từ, có 54 đoạn dài hơn 512 từ. 37% số đoạn không nhắc tới tên bài (tên bệnh, thuốc, bộ phận cơ thể hoặc dược liệu).
- Sai số do chọn mẫu tối đa khoảng ±2.1 điểm phần trăm (khoảng tin cậy 95%).
- Đoạn khác cũng trả lời được câu hỏi vẫn bị tính là sai, nên điểm có thể thấp hơn thực tế.
- E5 là `intfloat/multilingual-e5-small`; rerank là `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, chấm lại 10 đoạn đầu.

## Chủ đề

| Chủ đề | Số đoạn | Số câu thử |
|---|---|---|
| Bộ phận cơ thể | 1.783 | 247 |
| Bệnh | 5.936 | 783 |
| Thuốc | 4.317 | 489 |
| Dược liệu | 5.921 | 694 |

## Tổng hợp MRR@10

| Cấu hình | Có dấu | Không dấu | Gõ sai chính tả | Trung bình |
|---|---|---|---|---|
| C1. BM25, chỉ âm tiết | 0.775 | 0.139 | 0.636 | 0.516 |
| C2. BM25, thêm cặp âm tiết | 0.777 | 0.148 | 0.635 | 0.520 |
| C3. BM25, thêm bản không dấu | 0.753 | 0.765 | 0.601 | 0.707 |
| C4. Vector hashing | 0.487 | 0.487 | 0.380 | 0.451 |
| C5. Hybrid = C2 + C4 | 0.633 | 0.491 | 0.525 | 0.550 |
| C6. Hybrid = C3 + C4 (đang dùng) | 0.621 | 0.624 | 0.509 | 0.585 |
| C7. Vector E5 | 0.804 | 0.126 | 0.633 | 0.521 |
| C8. Hybrid = C3 + C7 | 0.826 | 0.472 | 0.704 | 0.667 |
| C9. Tự chọn: có dấu dùng C8, không dấu dùng C3 | 0.826 | 0.765 | 0.704 | 0.765 |

## Có dấu

| Cấu hình | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|
| C1. BM25, chỉ âm tiết | 68.1% | 84.5% | 90.2% | 0.775 |
| C2. BM25, thêm cặp âm tiết | 69.0% | 84.4% | 89.6% | 0.777 |
| C3. BM25, thêm bản không dấu | 66.7% | 82.0% | 87.4% | 0.753 |
| C4. Vector hashing | 39.8% | 54.7% | 60.1% | 0.487 |
| C5. Hybrid = C2 + C4 | 51.7% | 69.6% | 78.9% | 0.633 |
| C6. Hybrid = C3 + C4 (đang dùng) | 50.8% | 68.7% | 76.5% | 0.621 |
| C7. Vector E5 | 71.6% | 87.9% | 92.2% | 0.804 |
| C8. Hybrid = C3 + C7 | 73.8% | 90.0% | 94.8% | 0.826 |
| C9. Tự chọn: có dấu dùng C8, không dấu dùng C3 | 73.8% | 90.0% | 94.8% | 0.826 |

## Không dấu

| Cấu hình | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|
| C1. BM25, chỉ âm tiết | 8.5% | 16.2% | 20.8% | 0.139 |
| C2. BM25, thêm cặp âm tiết | 9.2% | 17.2% | 22.1% | 0.148 |
| C3. BM25, thêm bản không dấu | 67.8% | 83.3% | 88.4% | 0.765 |
| C4. Vector hashing | 39.8% | 54.7% | 60.1% | 0.487 |
| C5. Hybrid = C2 + C4 | 40.6% | 55.5% | 62.2% | 0.491 |
| C6. Hybrid = C3 + C4 (đang dùng) | 51.1% | 68.6% | 77.3% | 0.624 |
| C7. Vector E5 | 7.4% | 15.2% | 19.8% | 0.126 |
| C8. Hybrid = C3 + C7 | 19.0% | 69.9% | 81.1% | 0.472 |
| C9. Tự chọn: có dấu dùng C8, không dấu dùng C3 | 67.8% | 83.3% | 88.4% | 0.765 |

## Gõ sai chính tả

| Cấu hình | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|
| C1. BM25, chỉ âm tiết | 54.0% | 70.4% | 76.4% | 0.636 |
| C2. BM25, thêm cặp âm tiết | 54.0% | 70.1% | 76.2% | 0.635 |
| C3. BM25, thêm bản không dấu | 50.7% | 66.6% | 72.8% | 0.601 |
| C4. Vector hashing | 30.2% | 42.8% | 48.6% | 0.380 |
| C5. Hybrid = C2 + C4 | 41.0% | 58.7% | 67.6% | 0.525 |
| C6. Hybrid = C3 + C4 (đang dùng) | 39.9% | 57.2% | 65.4% | 0.509 |
| C7. Vector E5 | 52.9% | 70.2% | 77.8% | 0.633 |
| C8. Hybrid = C3 + C7 | 59.8% | 79.1% | 85.4% | 0.704 |
| C9. Tự chọn: có dấu dùng C8, không dấu dùng C3 | 59.8% | 79.1% | 85.4% | 0.704 |

## Ghép tiêu đề vào đoạn

| Cách làm | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|
| Có dấu, C3, không ghép | 50.3% | 64.0% | 69.5% | 0.585 |
| Có dấu, C3, có ghép | 66.7% | 82.0% | 87.4% | 0.753 |
| Có dấu, C6, không ghép | 35.2% | 49.8% | 57.1% | 0.450 |
| Có dấu, C6, có ghép | 50.8% | 68.7% | 76.5% | 0.621 |
| Không dấu, C3, không ghép | 51.4% | 65.5% | 70.9% | 0.596 |
| Không dấu, C3, có ghép | 67.8% | 83.3% | 88.4% | 0.765 |
| Không dấu, C6, không ghép | 35.3% | 49.5% | 57.3% | 0.451 |
| Không dấu, C6, có ghép | 51.1% | 68.6% | 77.3% | 0.624 |
| Gõ sai chính tả, C3, không ghép | 37.7% | 51.3% | 57.7% | 0.460 |
| Gõ sai chính tả, C3, có ghép | 50.7% | 66.6% | 72.8% | 0.601 |
| Gõ sai chính tả, C6, không ghép | 27.0% | 41.3% | 48.8% | 0.365 |
| Gõ sai chính tả, C6, có ghép | 39.9% | 57.2% | 65.4% | 0.509 |

## Theo chủ đề (câu có dấu), Recall@1

| Cấu hình | Bộ phận cơ thể | Bệnh | Thuốc | Dược liệu |
|---|---|---|---|---|
| C1. BM25, chỉ âm tiết | 68.4% | 65.6% | 72.0% | 67.9% |
| C2. BM25, thêm cặp âm tiết | 69.6% | 71.1% | 65.0% | 69.3% |
| C3. BM25, thêm bản không dấu | 70.9% | 70.5% | 56.4% | 68.2% |
| C4. Vector hashing | 47.4% | 44.7% | 35.0% | 34.9% |
| C5. Hybrid = C2 + C4 | 59.1% | 56.4% | 46.4% | 47.4% |
| C6. Hybrid = C3 + C4 (đang dùng) | 59.1% | 56.6% | 43.1% | 46.8% |
| C7. Vector E5 | 67.6% | 64.5% | 75.3% | 78.5% |
| C8. Hybrid = C3 + C7 | 70.0% | 71.0% | 74.4% | 78.0% |
| C9. Tự chọn: có dấu dùng C8, không dấu dùng C3 | 70.0% | 71.0% | 74.4% | 78.0% |

## Rerank (cùng 1.000 câu chọn ngẫu nhiên)

| Cấu hình | Recall@1 | Recall@3 | Recall@5 | MRR@10 |
|---|---|---|---|---|
| Có dấu, C3. BM25, thêm bản không dấu | 64.9% | 80.4% | 86.1% | 0.737 |
| Có dấu, C8. Hybrid = C3 + C7 | 74.0% | 89.7% | 94.3% | 0.826 |
| Có dấu, C10. C8 + Rerank | 79.7% | 91.8% | 94.7% | 0.861 |
| Không dấu, C3. BM25, thêm bản không dấu | 65.7% | 82.4% | 87.5% | 0.751 |
| Không dấu, C8. Hybrid = C3 + C7 | 18.9% | 68.0% | 80.6% | 0.465 |
| Không dấu, C10. C8 + Rerank | 20.7% | 42.4% | 61.4% | 0.380 |

## Thời gian thêm mỗi câu (CPU, trung vị)

- Vector E5 cho câu hỏi: 7 ms
- Rerank 10 đoạn: 537 ms
