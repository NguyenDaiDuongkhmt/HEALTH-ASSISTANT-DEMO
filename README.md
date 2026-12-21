# Trợ lý Sức khoẻ: AI hỏi đáp sức khoẻ tiếng Việt

Trợ lý AI trả lời câu hỏi sức khoẻ phổ thông bằng tiếng Việt. Câu trả lời dựa trên kho tài liệu y khoa và có trích dẫn nguồn. Hệ thống biết nhận ra dấu hiệu cấp cứu và ghi nhớ hồ sơ sức khoẻ của người dùng để cá nhân hoá lời khuyên.

Đồ án môn **Kỹ thuật lập trình Trí tuệ nhân tạo**. Hệ thống áp dụng các kỹ thuật trong môn học: LLM, Prompt Engineering, RAG, Agentic AI, Agent Memory, Context Engineering và MCP.

> ⚠️ Thông tin do trợ lý cung cấp chỉ mang tính tham khảo, không thay thế chẩn đoán và điều trị của nhân viên y tế.

## Tính năng

| Tính năng | Mô tả |
|---|---|
| Đăng ký, đăng nhập | Mỗi người có tài khoản riêng; lịch sử trò chuyện và hồ sơ sức khoẻ tách biệt. Tên đăng nhập trùng bị từ chối. Mật khẩu chỉ lưu dạng băm scrypt có salt; sai 5 lần liên tiếp thì tạm khoá 5 phút. |
| Hỏi đáp có trích dẫn (RAG) | Tìm kiếm hybrid (vector + BM25) trên kho tri thức. Claude trích dẫn đoạn tài liệu đã dùng, giao diện hiện chip `[1]` để mở xem nguồn. |
| Agent dùng công cụ | Claude tự quyết định gọi 6 tool: tra cứu tri thức, tính BMI, ước tính nhu cầu năng lượng, phân loại mức khẩn cấp triệu chứng, tra cứu thuốc, ghi nhớ hồ sơ. |
| Guardrail an toàn | Bộ luật phát hiện dấu hiệu cấp cứu (đột quỵ, đau ngực, phản vệ...) và ý nghĩ tự hại, chạy trước khi gọi LLM, hiện cảnh báo và nút gọi 115. |
| Bộ nhớ ngắn hạn | Lịch sử từng phiên trò chuyện (SQLite), tự tóm tắt khi ngữ cảnh quá dài. |
| Nhiều hồ sơ | Một tài khoản tạo nhiều hồ sơ (bản thân, con, bố mẹ...). Tạo hồ sơ bằng các câu hỏi từng bước (giới tính, ngày sinh, mang thai, hút thuốc, tăng huyết áp, tiểu đường, dị ứng, thuốc đang dùng); câu hỏi thay đổi theo tuổi và giới tính. Mỗi hồ sơ có lịch sử trò chuyện riêng. |
| Bộ nhớ dài hạn | Thông tin sức khoẻ của từng hồ sơ dùng chung cho mọi phiên của hồ sơ đó; tuổi tự tính từ ngày sinh. Claude được cho biết đang tư vấn cho ai (chính người dùng hay người thân). Người dùng xem, sửa, xoá được. |
| Streaming | Câu trả lời hiện dần từng chữ, kèm các bước agent đã thực hiện. |
| Quản lý kho tri thức (chỉ quản trị viên) | Tải lên tài liệu `.md`, `.txt`, `.pdf`; thử truy xuất và so sánh 3 chế độ tìm kiếm. |
| MCP server | Đưa các tool sức khoẻ ra theo chuẩn Model Context Protocol (dùng được trong Claude Desktop). |
| Đánh giá | Bộ 51 câu hỏi có nhãn, đo Hit@k, Recall@k, MRR, nDCG@k cho 3 chế độ truy xuất. |

## Kiến trúc

```mermaid
flowchart LR
    U[Người dùng] --> FE[React + Vite<br/>giao diện chat]
    FE -- SSE /api/chat --> API[FastAPI]
    API --> G{Guardrail<br/>cấp cứu / khủng hoảng}
    G --> AG[Agent điều phối<br/>vòng lặp tool-use]
    AG <-- streaming --> C[(Claude API<br/>claude-opus-5-5)]
    AG --> T[Tools]
    T --> R[RAG hybrid]
    R --> Q[(Qdrant<br/>vector)]
    R --> B[(BM25<br/>từ khoá)]
    T --> D[(CSDL thuốc)]
    T --> M[(SQLite<br/>phiên + hồ sơ)]
    AG --> M
    MCP[MCP server] --> T
```

Chi tiết thiết kế (luồng xử lý mỗi lượt, context engineering, bộ nhớ, đánh giá) xem ở [docs/KIEN_TRUC.md](docs/KIEN_TRUC.md).

## Cấu trúc thư mục

```
backend/
  app/
    agent/        orchestrator.py (vòng lặp agent), tools.py, guardrails.py, prompts.py, drug_db.py
    rag/          text.py (tách từ tiếng Việt, chia đoạn), embeddings.py, store.py (Qdrant + BM25 + RRF), ingest.py
    memory/       store.py (phiên, lịch sử, hồ sơ sức khoẻ, SQLite)
    main.py       FastAPI: các endpoint REST và SSE
    mcp_server.py MCP server
  scripts/eval_retrieval.py   đánh giá truy xuất
  tests/                      22 test (dùng Claude giả lập, không tốn phí API)
frontend/src/                 React: ChatView, Message, ProfileView, KnowledgeView
data/knowledge/               20 tài liệu sức khoẻ mẫu (markdown, có front-matter nguồn)
data/eval/                    bộ câu hỏi đánh giá
docs/                         tài liệu kiến trúc, kết quả đánh giá
```

## Cài đặt và chạy

Yêu cầu: Python ≥ 3.11, Node.js ≥ 20 và tài khoản Claude API.

### 1. Thông tin xác thực Claude
Cách nhanh nhất trên máy cá nhân là đăng nhập bằng trình duyệt qua [Anthropic CLI](https://platform.claude.com/docs) (`ant auth login`); SDK tự nhận thông tin này. Cách thứ hai là tạo API key tại https://platform.claude.com rồi đặt vào `backend/.env`:

```bash
cp backend/.env.example backend/.env
```

Sau đó điền `ANTHROPIC_API_KEY=...` vào file `backend/.env`.

### 2. Backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000
```

Lần chạy đầu, hệ thống tự lập chỉ mục thư mục `data/knowledge`. Tài liệu API: http://localhost:8000/docs

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

Mở http://localhost:5173 (Vite tự chuyển tiếp `/api` sang backend).

### Chạy bằng Docker (Qdrant server + ứng dụng)

```bash
docker compose up --build
```

Mở http://localhost:8000. API key đọc từ `backend/.env`.

### Embedding chất lượng cao (khuyến nghị khi demo)
Mặc định dùng embedding `hashing`, chạy offline, không cần tải model. Để tìm kiếm ngữ nghĩa thật sự (hiểu từ đồng nghĩa), dùng mô hình đa ngôn ngữ E5:

```bash
pip install -e ".[embeddings]"
```

Sau đó đặt `EMBEDDING_BACKEND=sentence-transformers` trong `backend/.env`. Collection Qdrant gắn với tên embedder nên đổi model sẽ tự lập chỉ mục lại.

## Kiểm thử và đánh giá

```bash
cd backend
pytest -q
```

```bash
cd backend
python -m scripts.eval_retrieval --k 5 --out ../docs/eval_retrieval.md
```

Kết quả với embedding `hashing` (51 câu hỏi): xem [docs/eval_retrieval.md](docs/eval_retrieval.md).

## MCP server

```bash
cd backend
python -m app.mcp_server
```

Khai báo trong `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "health": {
      "command": "/đường/dẫn/backend/.venv/bin/python",
      "args": ["-m", "app.mcp_server"],
      "cwd": "/đường/dẫn/backend"
    }
  }
}
```

## Cấu hình chính (`backend/.env`)

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `CLAUDE_MODEL` | `claude-opus-5-5` | Model Claude |
| `CLAUDE_EFFORT` | `medium` | Mức suy luận: `low`, `medium`, `high`, `xhigh`, `max` |
| `CLAUDE_ENABLE_FALLBACK` | `true` | Tự chuyển model dự phòng khi bộ lọc an toàn từ chối nhầm |
| `EMBEDDING_BACKEND` | `hashing` | `hashing` hoặc `sentence-transformers` |
| `QDRANT_URL` | trống | Để trống thì dùng Qdrant local (thư mục `storage/qdrant`) |
| `COMPACTION_THRESHOLD_TOKENS` | `120000` | Ngưỡng ngữ cảnh để tự tóm tắt hội thoại |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | trống | Tài khoản quản trị viên, tạo sẵn khi backend khởi động (mật khẩu ≥ 8 ký tự). Chỉ tài khoản này thấy mục Kho tri thức và tải lên/xoá tài liệu. Người đăng ký qua web không thể thành quản trị viên |
| `AUTH_SCRYPT_N` | `131072` | Độ khó khi băm mật khẩu (scrypt, luỹ thừa của 2) |

## Giới hạn
- Kho tri thức mẫu gồm 20 chủ đề phổ thông do nhóm biên soạn từ hướng dẫn của Bộ Y tế, WHO và các hiệp hội chuyên ngành. Cần được chuyên gia y tế rà soát trước khi dùng thực tế.
- Bộ câu hỏi đánh giá do nhóm tự đặt nên trùng từ vựng nhiều với tài liệu; kết quả BM25 vì thế có thể cao hơn thực tế.
- Guardrail dựa trên luật từ khoá: nhanh và chắc chắn, nhưng có thể bỏ sót cách diễn đạt lạ. Claude là lớp bảo vệ thứ hai.
- Đăng nhập dùng token lưu trong `localStorage` của trình duyệt. Khi đưa lên mạng thật cần chạy qua HTTPS. Chỉ có một tài khoản quản trị, khai báo bằng `ADMIN_USERNAME`/`ADMIN_PASSWORD` trong `.env`; chưa có trang quản lý quyền.
