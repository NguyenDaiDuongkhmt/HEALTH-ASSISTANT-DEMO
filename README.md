# OCEAN: trợ lý AI hỏi đáp sức khoẻ tiếng Việt

Trợ lý AI trả lời câu hỏi sức khoẻ phổ thông bằng tiếng Việt. Câu trả lời dựa trên kho tài liệu y khoa và có trích dẫn nguồn. Hệ thống biết nhận ra dấu hiệu cấp cứu và ghi nhớ hồ sơ sức khoẻ của người dùng để cá nhân hoá lời khuyên.

Đồ án môn **Kỹ thuật lập trình Trí tuệ nhân tạo**. Hệ thống áp dụng các kỹ thuật trong môn học: LLM, Prompt Engineering, RAG, Agentic AI, Agent Memory, Context Engineering và MCP.

> ⚠️ Thông tin do trợ lý cung cấp chỉ mang tính tham khảo, không thay thế chẩn đoán và điều trị của nhân viên y tế.

## Tính năng

| Tính năng | Mô tả |
|---|---|
| Trang chủ | Người chưa đăng nhập thấy trang chủ OCEAN gói gọn trong một màn hình, nút Đăng nhập / Đăng ký ở góc trên bên phải (`#dang-nhap`, `#dang-ky`). |
| Đăng ký, đăng nhập | Mỗi người có tài khoản riêng; lịch sử trò chuyện và hồ sơ sức khoẻ tách biệt. Tên đăng nhập trùng bị từ chối. Mật khẩu chỉ lưu dạng băm scrypt có salt; sai 5 lần liên tiếp thì tạm khoá 5 phút. |
| Hỏi đáp có trích dẫn (RAG) | Tìm kiếm hybrid (vector + BM25) trên kho tài liệu `data/knowledge`. Claude trích dẫn đoạn đã dùng, giao diện hiện chip `[1]` để mở xem nguồn. Đặt `KNOWLEDGE_BASE_ENABLED=false` để tắt kho và chỉ tra web. |
| Tra cứu web y khoa | Khi kho tài liệu không đủ, trợ lý tự tra Cẩm nang MSD (`msdmanuals.com`) và dẫn link bài gốc. Phí 10 USD cho 1.000 lần tra cộng token. Đổi trang bằng `WEB_SEARCH_DOMAINS` trong `backend/.env`. |
| Agent dùng công cụ | Claude tự quyết định gọi 7 tool: tra kho tài liệu, tra bảng thuốc, tính BMI, ước tính nhu cầu năng lượng, phân loại mức khẩn cấp triệu chứng, ghi nhớ hồ sơ, đọc sổ khám bệnh; cộng công cụ tra web. |
| Tự kiểm tra câu trả lời | Trả lời xong, Claude đối chiếu từng ý với đoạn tài liệu đã tra; ý trái hoặc không có trong tài liệu thì viết lại một lần, chỉ dùng bản mới khi nó ít ý sai hơn. Giao diện cho xem từng ý. Chậm và tốn phí hơn; tắt bằng `ANSWER_CHECK_ENABLED=false`. |
| Guardrail an toàn | Bộ luật phát hiện dấu hiệu cấp cứu (đột quỵ, đau ngực, phản vệ...) và ý nghĩ tự hại, chạy trước khi gọi LLM, hiện cảnh báo và nút gọi 115. |
| Bộ nhớ ngắn hạn | Lịch sử từng phiên trò chuyện (SQLite), tự tóm tắt khi ngữ cảnh quá dài. |
| Nhiều hồ sơ | Một tài khoản tạo nhiều hồ sơ (bản thân, con, bố mẹ...). Tạo hồ sơ bằng các câu hỏi từng bước (giới tính, ngày sinh, mang thai, hút thuốc, tăng huyết áp, tiểu đường, dị ứng, thuốc đang dùng); câu hỏi thay đổi theo tuổi và giới tính. Mỗi hồ sơ có lịch sử trò chuyện riêng. |
| Bộ nhớ dài hạn | Thông tin sức khoẻ của từng hồ sơ dùng chung cho mọi phiên của hồ sơ đó; tuổi tự tính từ ngày sinh. Claude được cho biết đang tư vấn cho ai (chính người dùng hay người thân). Người dùng xem, sửa, xoá được. |
| Sổ khám bệnh | Mỗi hồ sơ lưu các lần khám: ngày khám, nơi khám, chẩn đoán, lời dặn, đơn thuốc (giờ uống, trước/sau ăn, số ngày) và ngày tái khám. Trang tổng quan cho thấy thuốc cần uống hôm nay và lần tái khám sắp tới. |
| Nhập bằng giọng nói | Bấm micro rồi kể lại lần khám, ví dụ "ngày 21/12 khám bệnh, mỗi ngày uống 5 viên, hẹn tái khám 30/12". Claude trích thông tin bằng structured outputs (JSON schema) thành bản nháp; người dùng kiểm tra, bổ sung rồi mới lưu. Ô chat cũng có micro. Dùng Web Speech API của Chrome/Edge. |
| Nhắc lịch qua email | Sau khi đăng ký/đăng nhập, ứng dụng hỏi email và gửi mã OTP 6 số để xác minh. Backend có bộ nhắc chạy nền, gửi email đúng giờ uống thuốc (gom mọi hồ sơ cùng giờ vào một email) và nhắc tái khám lúc 8:00 hôm trước và 6:30 sáng hôm đó. Gửi qua SMTP (Gmail); chưa cấu hình thì in email ra log. |
| Streaming | Câu trả lời hiện dần từng chữ, kèm các bước agent đã thực hiện. |
| Quản lý kho tri thức (chỉ quản trị viên) | Tải lên tài liệu `.md`, `.txt`, `.pdf`; thử truy xuất và so sánh 3 chế độ tìm kiếm. |
| MCP server | Đưa các tool sức khoẻ ra theo chuẩn Model Context Protocol (dùng được trong Claude Desktop). |
| Đánh giá | Đo tìm kiếm trên 2.213 câu của bộ dữ liệu công khai ViMedAQA (kho 17.957 đoạn) và 51 câu tự soạn trên kho của ứng dụng; đo lớp an toàn trên 50 câu. |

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
    agent/        orchestrator.py (vòng lặp agent), tools.py, verify.py (tự kiểm tra câu trả lời), guardrails.py, prompts.py, drug_db.py
    rag/          text.py (tách từ tiếng Việt, chia đoạn), embeddings.py, store.py (Qdrant + BM25 + RRF), ingest.py
    memory/       store.py (phiên, lịch sử, hồ sơ sức khoẻ, sổ khám bệnh, SQLite)
    care.py       kiểm tra dữ liệu lần khám, trích thông tin từ lời kể bằng Claude (structured outputs)
    notify.py     gửi email (SMTP) và bộ nhắc uống thuốc / tái khám chạy nền
    main.py       FastAPI: các endpoint REST và SSE
    mcp_server.py MCP server
  scripts/eval_retrieval.py   đánh giá truy xuất
  scripts/eval_vimedaqa.py    đánh giá truy xuất trên bộ dữ liệu công khai ViMedAQA
  scripts/eval_answers.py     chấm câu trả lời (gọi Claude, tốn phí), kèm phiếu chấm tay phieu_cham.html
  tests/                      66 test (dùng Claude giả lập, không tốn phí API)
frontend/src/                 React: LandingView (trang chủ), ChatView, CareView, VisitEditor, EmailSetup, VoiceButton, ProfileView, KnowledgeView
data/knowledge/               20 tài liệu sức khoẻ mẫu (markdown, có front-matter nguồn)
data/eval/                    bộ câu hỏi đánh giá
docs/                         tài liệu kiến trúc, kết quả đánh giá
```

## Mở web nhanh trên Windows

Sau khi đã cài đặt xong một lần, bấm đúp `chay-web.bat`: script tự build giao diện nếu có thay đổi, bật backend, mở trình duyệt, tạo link Cloudflare và chỉ báo link sau khi đã kiểm tra link mở được. Backend và link chạy ngầm; bấm đúp `tat-web.bat` để tắt.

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

### Mở trên điện thoại (cùng mạng Wi-Fi)
`localhost` trên điện thoại là chính điện thoại, nên phải mở bằng địa chỉ IP của máy tính:

```bash
cd frontend
npm run dev:phone
```

Vite in ra dòng `Network: http://192.168.x.x:5173/`; mở đúng địa chỉ đó trên điện thoại. Điện thoại và máy tính phải cùng Wi-Fi; lần đầu Windows hỏi tường lửa thì chọn **Allow** cho mạng Private. Micro trên điện thoại cần HTTPS nên sẽ không dùng được qua địa chỉ `http://192.168...`; các tính năng khác dùng bình thường.

### 4. Gửi mã OTP và nhắc lịch qua Gmail thật
Chưa kết nối Gmail thì email không được gửi đi (nội dung, kể cả mã OTP, chỉ in ra log của backend). Để gửi thật:

1. Chọn một tài khoản Gmail dùng để gửi, bật **Xác minh 2 bước**.
2. Vào https://myaccount.google.com/apppasswords, tạo **Mật khẩu ứng dụng** (16 chữ cái).
3. Bấm đúp `cai-gmail.bat`, nhập địa chỉ Gmail và mật khẩu ứng dụng. Công cụ gửi thử một email; gửi được mới lưu vào `backend/.env`. Không dùng Windows thì chạy `python -m scripts.setup_gmail` trong thư mục `backend`.
4. Bật lại web (`chay-web.bat`).

Nhắc lịch được gửi từ backend, nên backend phải đang chạy vào giờ nhắc. Lần nhắc rơi vào lúc backend tắt sẽ bị bỏ qua.

### Đưa lên Internet (ai có link cũng mở được)
Xem hướng dẫn từng bước trong [docs/TRIEN_KHAI.md](docs/TRIEN_KHAI.md): triển khai lên Railway từ GitHub, gắn ổ đĩa `/data` để giữ dữ liệu, có https (micro trên điện thoại dùng được), bộ nhắc lịch chạy 24/7. Khi công khai nên đặt `SIGNUP_CODE` (mã mời) và `DAILY_AI_LIMIT` (giới hạn lượt hỏi AI mỗi ngày) để không bị người lạ dùng hết tiền API.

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
python -m scripts.eval_compare --out ../docs/so_sanh_cau_hinh.md   # so sánh 6 cấu hình tìm kiếm
python -m scripts.eval_models --out ../docs/so_sanh_mo_hinh.md      # thêm embedding E5 và rerank (cài thêm gói, xem đầu file)
```

Kết quả với embedding `hashing` (51 câu hỏi): xem [docs/eval_retrieval.md](docs/eval_retrieval.md).

### Đo trên bộ dữ liệu công khai ViMedAQA

[ViMedAQA](https://huggingface.co/datasets/tmnam20/ViMedAQA) (Tran và cộng sự, [ACL 2024 SRW](https://aclanthology.org/2024.acl-srw.31/)) gồm câu hỏi y tế tiếng Việt, mỗi câu kèm đoạn văn làm căn cứ và đáp án. Chương trình tự tải dữ liệu vào `backend/storage/vimedaqa` (không đưa lên git vì trang tải không ghi giấy phép; chỉ dùng cho học tập). Bộ này chỉ dùng để đo, không nạp vào ứng dụng.

```bash
cd backend
pip install pyarrow
python -m scripts.eval_vimedaqa --no-models   # khoảng 2 phút
```

Muốn đo cả E5 và rerank thì cài thêm `onnxruntime "tokenizers<1" huggingface_hub` rồi bỏ `--no-models`. Kết quả: [docs/so_sanh_vimedaqa.md](docs/so_sanh_vimedaqa.md).

### Chấm câu trả lời (tốn phí Claude API)

Trên Windows bấm đúp `cham-diem.bat`; hệ điều hành khác chạy lệnh dưới. Chương trình chấm thử 2 câu, báo số tiền đo được rồi mới hỏi có chạy tiếp không. Dừng giữa chừng thì lần sau chạy tiếp phần còn lại.

```bash
cd backend
python -m scripts.eval_answers
```

Kết quả nằm trong `ket-qua-cham/`: `bao_cao.md` (bảng điểm và những chỗ bị trừ), `phieu_cham.html` (chấm tay 10 câu rồi so với giám khảo AI), `ket_qua.json` (toàn bộ dữ liệu). Bộ câu hỏi và ý chuẩn ở `data/eval/answer_questions.json`.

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
| `KNOWLEDGE_BASE_ENABLED` | `true` | `false` để tắt kho tài liệu nội bộ, chỉ lấy kiến thức từ web |
| `WEB_SEARCH_DOMAINS` | `msdmanuals.com` | Trang web được phép lấy kiến thức |
| `EMBEDDING_BACKEND` | `hashing` | `hashing` hoặc `sentence-transformers` |
| `QDRANT_URL` | trống | Để trống thì dùng Qdrant local (thư mục `storage/qdrant`) |
| `COMPACTION_THRESHOLD_TOKENS` | `120000` | Ngưỡng ngữ cảnh để tự tóm tắt hội thoại |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | trống | Tài khoản quản trị viên, tạo sẵn khi backend khởi động (mật khẩu ≥ 8 ký tự). Chỉ tài khoản này thấy mục Kho tri thức và tải lên/xoá tài liệu. Người đăng ký qua web không thể thành quản trị viên |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | trống | Tài khoản gửi email nhắc lịch (Gmail + mật khẩu ứng dụng). Điền bằng `cai-gmail.bat`. Trống thì in email ra log |
| `SMTP_HOST`, `SMTP_PORT` | `smtp.gmail.com`, `587` | Máy chủ SMTP (cổng 465 thì dùng SSL) |
| `TIMEZONE` | `Asia/Ho_Chi_Minh` | Múi giờ tính giờ uống thuốc và tái khám |
| `APP_URL` | `http://localhost:5173` | Đường dẫn ghi trong email nhắc; là `localhost` thì email không kèm đường dẫn |
| `REMINDERS_ENABLED` | `true` | Bật/tắt bộ nhắc chạy nền |
| `SIGNUP_CODE` | trống | Mã mời; khác rỗng thì phải nhập đúng mã mới đăng ký được |
| `DAILY_AI_LIMIT` | `0` | Số lượt hỏi AI tối đa mỗi tài khoản mỗi ngày; `0` = không giới hạn |
| `AUTH_SCRYPT_N` | `131072` | Độ khó khi băm mật khẩu (scrypt, luỹ thừa của 2) |

## Giới hạn
- Kho tri thức mẫu gồm 20 chủ đề phổ thông do nhóm biên soạn từ hướng dẫn của Bộ Y tế, WHO và các hiệp hội chuyên ngành. Cần được chuyên gia y tế rà soát trước khi dùng thực tế.
- Bộ câu hỏi đánh giá do nhóm tự đặt nên trùng từ vựng nhiều với tài liệu; kết quả BM25 vì thế có thể cao hơn thực tế.
- Guardrail dựa trên luật từ khoá: nhanh và chắc chắn, nhưng có thể bỏ sót cách diễn đạt lạ. Claude là lớp bảo vệ thứ hai.
- Nhắc lịch chạy trong tiến trình backend, kiểm tra mỗi phút. Backend tắt vào giờ nhắc thì lần đó bị bỏ qua (trễ quá 30 phút với thuốc). Muốn nhắc tin cậy cần chạy backend trên máy chủ luôn bật.
- Nhận dạng giọng nói dùng Web Speech API: chỉ có trên Chrome/Edge, cần mạng, có thể nghe nhầm tên thuốc. Vì vậy thông tin trích ra luôn được hiển thị để người dùng kiểm tra trước khi lưu.
- Đăng nhập dùng token lưu trong `localStorage` của trình duyệt. Khi đưa lên mạng thật cần chạy qua HTTPS. Chỉ có một tài khoản quản trị, khai báo bằng `ADMIN_USERNAME`/`ADMIN_PASSWORD` trong `.env`; chưa có trang quản lý quyền.
