# Thiết kế hệ thống OCEAN (trợ lý sức khoẻ)

Tài liệu này mô tả kiến trúc, các quyết định thiết kế và cách hệ thống áp dụng từng nội dung của môn học. Có thể dùng làm khung cho chương "Phương pháp" và "Thực nghiệm" của báo cáo đồ án.

## 1. Bài toán
Người dùng Việt Nam cần nguồn thông tin sức khoẻ **dễ hiểu, đáng tin cậy và an toàn**. Chatbot LLM thuần tuý có ba vấn đề:
1. **Ảo giác (hallucination)**: bịa số liệu, liều thuốc, nguồn tham khảo.
2. **Thiếu an toàn**: không nhận ra tình huống cấp cứu, tư vấn sai đối tượng đặc biệt (trẻ nhỏ, phụ nữ mang thai).
3. **Không cá nhân hoá**: không nhớ người dùng có bệnh nền hay dị ứng gì.

Hướng giải quyết: kết hợp **RAG có trích dẫn**, **agent dùng công cụ có cấu trúc**, **guardrail theo luật** và **bộ nhớ hai tầng**.

## 2. Kiến trúc tổng thể

```mermaid
flowchart TB
    subgraph Client
        UI[React SPA<br/>Chat · Hồ sơ · Kho tri thức]
    end
    subgraph Backend[FastAPI]
        EP[/api/chat - SSE/]
        GR[Guardrail đầu vào]
        OR[HealthAgent<br/>vòng lặp tool-use]
        TR[ToolRegistry<br/>kiểm tra đầu vào Pydantic]
        KS[KnowledgeStore<br/>Hybrid RRF]
        MS[MemoryStore]
    end
    CL[(Claude API)]
    QD[(Qdrant)]
    BM[(BM25 in-memory)]
    DB[(SQLite)]
    UI -->|câu hỏi| EP --> GR --> OR
    OR <-->|stream| CL
    OR --> TR --> KS --> QD & BM
    TR --> MS
    OR --> MS --> DB
    OR -->|text, tool, citation, alert| EP --> UI
```

## 3. Luồng xử lý một lượt hỏi (per-turn cycle)
Theo mô hình **Fetch → Prepare → Invoke → Upload** (bài Context Engineering), thêm bước **Reflect** trước khi lưu (mục 4.9):

```mermaid
sequenceDiagram
    participant U as Người dùng
    participant A as HealthAgent
    participant M as MemoryStore
    participant C as Claude
    participant T as Tools
    U->>A: câu hỏi
    A->>M: Fetch: lịch sử phiên + hồ sơ sức khoẻ
    A->>A: Prepare: guardrail, thêm user message (+ system note nếu cần)
    loop ReAct (tối đa 8 bước)
        A->>C: Invoke (stream)
        C-->>A: text / tool_use
        A->>T: thực thi tool (song song)
        T-->>A: tool_result (search_result có trích dẫn)
    end
    A->>C: Reflect: đối chiếu từng ý với tài liệu, có ý sai thì viết lại một lần
    A->>M: Upload: lưu message mới, lịch sử hiển thị, trạng thái
    A-->>U: câu trả lời + nguồn
```

## 4. Các thành phần chính

### 4.1 RAG – truy xuất tăng cường (`app/rag/`)
> Kho tài liệu là nguồn chính, web bổ sung (mục 4.1b). Đặt `KNOWLEDGE_BASE_ENABLED=false` thì ứng dụng chỉ lấy kiến thức từ web.

- **Nạp tài liệu**: markdown có front-matter (tiêu đề, chuyên mục, nguồn), txt, pdf.
- **Chia đoạn theo cấu trúc**: tách theo tiêu đề markdown, rồi chia đoạn khoảng 900 ký tự, chồng lấn 150 ký tự, ưu tiên ranh giới đoạn văn hoặc câu. Mỗi chunk mang đường dẫn mục (ví dụ "Sốt xuất huyết Dengue — Dấu hiệu cảnh báo"). Khi nhúng, tiêu đề được ghép vào đầu chunk (*contextual chunk*) để đoạn văn tự đủ nghĩa.
- **Tách từ tiếng Việt cho BM25**: âm tiết đơn + cặp âm tiết liền kề (bắt được từ ghép "huyết_áp" mà không cần bộ tách từ), thêm bản không dấu để người dùng gõ không dấu vẫn tìm được, và loại hư từ.
- **Dense retrieval**: Qdrant, cosine. Embedding có thể thay thế: `multilingual-e5` (cần tiền tố `query:` / `passage:`) hoặc `hashing` chạy offline.
- **Hybrid**: Reciprocal Rank Fusion `score(d) = Σ 1/(60 + rank_i(d))`, không cần chuẩn hoá điểm giữa hai hệ.
- **Trích dẫn**: kết quả tìm kiếm trả cho Claude dưới dạng khối `search_result` bật `citations`. Claude gắn trích dẫn vào câu trả lời, giao diện hiển thị thành chip `[n]` mở được đoạn gốc. Đây là cơ chế chống ảo giác ở mức API, không phụ thuộc vào việc prompt "nhớ" ghi nguồn.

### 4.1b Tra cứu web (`app/agent/web_search.py`)
- **Vai trò**: nguồn bổ sung. Agent tra kho tài liệu trước, chỉ tra web khi kho thiếu hoặc cần thông tin mới; nếu tắt kho thì web là nguồn duy nhất. Công cụ `web_search` chạy phía máy chủ Claude nên không cần khoá API thứ hai và không phải nạp tài liệu.
- **Chỉ một trang**: `allowed_domains` giới hạn trong `WEB_SEARCH_DOMAINS`, mặc định `msdmanuals.com` (Cẩm nang MSD, có bản tiếng Việt). Từ khoá không được chứa thông tin nhận dạng người dùng.
- **Khi không tìm thấy**: prompt yêu cầu nói rõ phần nào không có trong nguồn. Nội dung theo nước khác (ví dụ lịch tiêm chủng của Mỹ) phải được ghi chú.
- **Trích dẫn**: khối `web_search_result_location` được gộp chung vào danh sách nguồn `[n]`, kèm link bài gốc.
- **Kiểm soát chi phí**: tối đa `WEB_SEARCH_MAX_USES` lần tra mỗi câu hỏi; kết quả tìm được tính vào token đầu vào.
- **Chịu lỗi**: tài khoản chưa bật tra web thì tự tắt công cụ và vẫn trả lời; trang nào chặn truy cập thì bỏ riêng trang đó.

### 4.2 Agent (`app/agent/orchestrator.py`, `tools.py`)
- **Vòng lặp tool-use tự viết** trên Messages API: Claude quyết định gọi tool nào. Các tool độc lập được thực thi song song, kết quả trả về trong một message. Vòng lặp kết thúc khi Claude không gọi tool nữa hoặc đạt 8 bước.
- **Công cụ có cấu trúc** cho những việc LLM dễ sai:

  | Tool | Loại | Lý do không để LLM tự làm |
  |---|---|---|
  | `search_health_knowledge` | RAG | Cần căn cứ tài liệu, có trích dẫn |
  | `web_search` | Chạy phía máy chủ Claude | Bổ sung thông tin mới, có link nguồn |
  | `calculate_bmi` | Tính toán | Phép tính và ngưỡng phân loại châu Á phải chính xác |
  | `estimate_daily_energy` | Tính toán | Công thức Mifflin-St Jeor |
  | `assess_symptom_urgency` | Luật (triage) | Quyết định an toàn phải nhất quán, kiểm thử được |
  | `lookup_drug_info` | CSDL có cấu trúc | Thông tin thuốc cần chính xác, không bịa |
  | `save_user_profile` | Ghi bộ nhớ | Memory dạng tool: agent chủ động ghi nhớ |

- **Kiểm tra đầu vào** bằng Pydantic trước khi chạy tool. Lỗi được trả lại cho Claude dưới dạng `tool_result` có `is_error` để Claude tự sửa.
- **Streaming**: chữ, tên tool, trích dẫn được đẩy tới giao diện qua Server-Sent Events. Tham số tool stream ngay khi sinh (`eager_input_streaming`).
- **Thinking thích ứng** (`thinking: adaptive`) với `effort` cấu hình được. **Server-side fallback**: nếu bộ lọc an toàn của model từ chối nhầm câu hỏi y khoa hợp lệ, API tự chạy lại yêu cầu trên model dự phòng.

### 4.3 Context Engineering
- **System prompt cố định** cho mọi phiên (không chèn ngày giờ hay hồ sơ) và danh sách tool có thứ tự cố định, nên có thể đặt `cache_control` để tái sử dụng **prompt cache**, giảm chi phí và độ trễ.
- **Lịch sử chỉ thêm vào cuối (append-only)**: không sửa hay xoá message cũ. Nhờ vậy cache tiếp tục trúng, và các khối *thinking* của Claude (gắn chữ ký với tiền tố hội thoại) vẫn hợp lệ khi gửi lại.
- **Thông tin động** (hồ sơ người dùng khi có thay đổi, cảnh báo guardrail) được thêm bằng **message vai trò `system` giữa hội thoại**, ngay sau câu hỏi, thay vì sửa system prompt.
- **Tóm tắt ngữ cảnh (compaction)**: khi số token ngữ cảnh vượt ngưỡng, toàn bộ hội thoại được tóm tắt thành một đoạn. Lượt tiếp theo bắt đầu ngữ cảnh mới gồm bản tóm tắt cộng câu hỏi mới. Cách này giải quyết "lost in the middle" và chi phí ngữ cảnh dài.

### 4.4 Bộ nhớ (`app/memory/store.py`)

| Tầng | Lưu ở | Nội dung | Vòng đời |
|---|---|---|---|
| Ngắn hạn: Session events | SQLite `events` | Message gửi cho Claude (kể cả tool_use, thinking) | Theo phiên |
| Ngắn hạn: Session state | SQLite `sessions.state` | Bản tóm tắt, vị trí bắt đầu ngữ cảnh, cờ tóm tắt | Theo phiên |
| Lịch sử hiển thị | SQLite `turns` | Câu hỏi, câu trả lời, nguồn, tool đã gọi | Theo phiên |
| Hồ sơ | SQLite `patients` | Tên, quan hệ với chủ tài khoản (bản thân, con, bố mẹ...) | Theo tài khoản |
| Dài hạn: Thông tin sức khoẻ | SQLite `profile_facts` | Ngày sinh, giới tính, bệnh nền, dị ứng, thuốc... (khoá cố định) | Theo hồ sơ, qua mọi phiên |

Một tài khoản có nhiều hồ sơ; phiên trò chuyện và thông tin sức khoẻ gắn với từng hồ sơ. Đầu mỗi phiên, hệ thống gửi cho Claude một system message cho biết hồ sơ là của ai (chính người dùng hay người thân được hỏi thay) kèm thông tin sức khoẻ, tuổi tính từ ngày sinh.

Bộ nhớ dài hạn dùng **lược đồ khoá cố định** thay vì văn bản tự do, giúp tránh lưu thông tin không cần thiết, dễ hiển thị và dễ xoá (quyền riêng tư). Agent ghi bằng tool `save_user_profile`, người dùng sửa trong trang Hồ sơ.

### 4.5 An toàn (Guardrails)
1. **Guardrail đầu vào theo luật** (`guardrails.py`): biểu thức chính quy trên văn bản đã bỏ dấu, khớp trọn từ, phát hiện 11 nhóm dấu hiệu cấp cứu và ý nghĩ tự hại. Cụm thường gặp trùng với dấu hiệu nguy hiểm khi bỏ dấu ("từ từ" / "tự tử") được bỏ qua nếu gõ có dấu; gõ không dấu thì vẫn cảnh báo cho an toàn. Chạy trước LLM: không tốn token, không phụ thuộc mô hình, kiểm thử được.
2. **Chỉ dẫn trong prompt**: phạm vi vai trò (không chẩn đoán, không kê đơn), ưu tiên cấp cứu, đối tượng đặc biệt, nhắc "chỉ tham khảo".
3. **Tool triage** cho triệu chứng cụ thể (luật về nhiệt độ, tuổi, thai kỳ, thời gian).
4. **Giao diện**: banner cảnh báo, nút gọi 115, dòng miễn trừ trách nhiệm luôn hiển thị.

### 4.6 MCP (`app/mcp_server.py`)
Đưa tool và kho tri thức ra theo chuẩn Model Context Protocol (tools, resources, prompts), cùng mẫu với ví dụ weather MCP server trong môn học. Các client MCP như Claude Desktop dùng lại được mà không cần API riêng.

### 4.7 Đăng nhập và bảo mật mật khẩu (`app/auth.py`)
- Bảng `users` (tên đăng nhập duy nhất, không phân biệt hoa thường) và `auth_tokens` trong cùng file SQLite.
- **Không lưu mật khẩu gốc.** Mật khẩu được băm bằng **scrypt** (N=2^17, r=8, p=1) với salt ngẫu nhiên 16 byte cho mỗi người. Chuỗi lưu có dạng `scrypt$N$r$p$salt$hash`. scrypt là hàm băm "chậm", tốn nhiều RAM, nên dò mật khẩu bằng GPU rất tốn kém ngay cả khi lộ CSDL.
- So sánh giá trị băm bằng `hmac.compare_digest` (thời gian hằng). Tên không tồn tại vẫn được băm thử với một giá trị giả, để kẻ tấn công không đo thời gian mà đoán được tên nào có thật.
- Đăng nhập thành công nhận một token ngẫu nhiên 256 bit, hết hạn sau 30 ngày; CSDL chỉ lưu SHA-256 của token. Đăng xuất là xoá token.
- Sai mật khẩu 5 lần trong 5 phút thì tạm khoá tên đăng nhập đó.
- **Quản trị viên** là một tài khoản tạo sẵn lúc khởi động từ `ADMIN_USERNAME`/`ADMIN_PASSWORD` trong `.env` (cột `users.is_admin`). Đăng ký qua web luôn tạo người dùng thường; tên quản trị viên bị giữ chỗ nên không ai đăng ký trùng được. Chỉ quản trị viên gọi được các API kho tri thức (xem, tìm thử, tải lên, xoá); người khác nhận 403.
- Mọi API (trừ đăng ký/đăng nhập/health) yêu cầu header `Authorization: Bearer <token>`. Phiên trò chuyện và hồ sơ gắn với `user_id`; truy cập phiên của người khác trả về 404.

### 4.8 Sổ khám bệnh, nhập bằng giọng nói và nhắc lịch (`app/care.py`, `app/notify.py`)
- **Dữ liệu**: bảng `visits` (ngày khám, nơi khám, chẩn đoán, lời dặn, ngày/giờ tái khám) gắn với hồ sơ, bảng `medications` gắn với lần khám (tên, liều, danh sách giờ uống `HH:MM`, trước/sau ăn, ngày bắt đầu = ngày khám, số ngày; 0 = dùng lâu dài). Xoá hồ sơ thì xoá luôn sổ khám (khoá ngoại `ON DELETE CASCADE`).
- **Nhập bằng giọng nói**: trình duyệt chuyển giọng nói thành chữ (Web Speech API, `vi-VN`). Backend gửi đoạn chữ cho Claude kèm ngày hôm nay và một **JSON schema** (`output_config.format`, structured outputs), nên câu trả lời luôn đúng cấu trúc: ngày khám, đơn thuốc, ngày tái khám và tối đa 3 câu hỏi về thông tin còn thiếu. Prompt quy định cách hiểu "sáng/trưa/tối", "ngày 2 lần", ngày không ghi năm, và cấm tự bịa tên thuốc hay liều. Kết quả được kiểm tra lại ở server (bỏ ngày/giờ sai định dạng) và chỉ là **bản nháp**: người dùng sửa rồi mới lưu, vì nhận dạng giọng nói dễ nghe nhầm.
- **Trợ lý đọc sổ khám**: tool `get_care_records` trả về thuốc đang dùng, lịch tái khám sắp tới và các lần khám gần đây, để Claude trả lời "hôm nay mẹ uống thuốc gì" và kiểm tra tương tác thuốc khi tư vấn.
- **Email**: người dùng nhập email, nhận mã OTP 6 số (hết hạn sau 10 phút, sai tối đa 5 lần, gửi lại sau 60 giây, tối đa 10 mã mỗi 24 giờ cho một tài khoản; chỉ lưu SHA-256 của mã, log không ghi mã khi gửi thật). Chỉ email đã xác minh mới nhận nhắc lịch, tránh gửi thư tới địa chỉ của người khác.
- **Bộ nhắc** (`ReminderService`): một tác vụ asyncio chạy cùng backend, mỗi phút một lần. Thuốc: tới giờ uống (trễ tối đa 30 phút) thì gom mọi thuốc cùng giờ của mọi hồ sơ trong tài khoản vào một email. Tái khám: 8:00 ngày hôm trước và 6:30 sáng ngày tái khám. Mỗi nhắc nhở có khoá riêng (ví dụ `med:<id>:<ngày>:<giờ>`) lưu trong `reminders_sent`, nên không gửi trùng kể cả khi khởi động lại; gửi lỗi thì chưa đánh dấu để phút sau thử lại. Giờ tính theo `TIMEZONE`.

### 4.9 Tự kiểm tra câu trả lời (Reflection)
Theo vòng Action → Reflection → Correction của bài Agentic AI, làm trong `verify.py` và `HealthAgent._reflect`:
1. Trả lời xong, một lần gọi Claude riêng (structured output) tách câu trả lời thành từng ý và đối chiếu với các đoạn tài liệu trợ lý đã đọc: có căn cứ, ngoài tài liệu nhưng đã nói rõ, không thấy, hoặc trái tài liệu.
2. Có ý không thấy hoặc trái tài liệu thì agent viết lại một lần, được tra thêm (tối đa 3 bước).
3. Bản viết lại được đối chiếu lần nữa và chỉ thay bản đầu khi có ít ý sai hơn.

- Người dùng đọc được bản đầu ngay, giao diện báo đang đối chiếu. Bấm Dừng lúc này thì bản đầu vẫn được lưu.
- Bỏ qua khi không tra tài liệu, khi có cảnh báo cấp cứu (không bắt người dùng chờ), hoặc khi câu trả lời bị cắt hay bị từ chối. Bước này lỗi thì giữ bản đầu.
- Ý lấy từ web chỉ có đoạn trích ngắn nên được tính là có căn cứ, trừ khi trái với một đoạn khác.
- Bước này do Claude làm nên vẫn có thể sót, và chỉ xét việc khớp tài liệu chứ không khẳng định đúng về y khoa. Hiệu quả đo bằng `scripts/eval_answers.py`.

## 5. Đối chiếu với nội dung môn học

| Buổi học | Áp dụng trong đồ án |
|---|---|
| AI Engineering | Kiến trúc nhiều tầng, cấu hình qua biến môi trường, kiểm thử tự động, Docker |
| LLM | Claude Opus 5.5, streaming, adaptive thinking, effort, structured outputs (JSON schema) để trích thông tin lần khám, xử lý `stop_reason` (refusal, max_tokens, pause_turn) |
| Prompt Engineering | System prompt có cấu trúc (vai trò, công cụ, cá nhân hoá, an toàn, văn phong), mô tả tool rõ ràng |
| RAG | Chia đoạn theo cấu trúc, contextual chunk, hybrid BM25 + vector, RRF, trích dẫn nguồn, đánh giá Hit@k/MRR/nDCG |
| Agentic | Vòng lặp ReAct tool-use, tool song song, kiểm tra đầu vào, xử lý lỗi tool, giới hạn số bước |
| Agent Memory | Bộ nhớ ngắn hạn (session events + state) và dài hạn (hồ sơ), memory-as-a-tool |
| Context Engineering | Per-turn cycle, prompt caching, append-only history, system message giữa hội thoại, compaction |
| MCP (mã nguồn mẫu) | MCP server cho các tool sức khoẻ |

## 6. Đánh giá
- **Truy xuất trên bộ dữ liệu công khai** (`scripts/eval_vimedaqa.py`), dùng làm số liệu chính: 2.213 câu trong tập test của [ViMedAQA](https://huggingface.co/datasets/tmnam20/ViMedAQA), tìm trong 17.957 đoạn, mỗi câu có một đoạn chuẩn. Đo Recall@1/3/5 và MRR@10 với câu có dấu, không dấu và gõ sai. Kết quả ở [so_sanh_vimedaqa.md](so_sanh_vimedaqa.md):
  - Lưu thêm bản không dấu đưa Recall@5 của BM25 với câu không dấu từ 22,1% lên 88,4%, đổi lại câu có dấu giảm từ 89,6% xuống 87,4%.
  - Hybrid đang dùng (BM25 + vector hashing) thua BM25: Recall@1 50,8% so với 66,7%.
  - Thay hashing bằng E5 thì Hybrid đạt 73,8% với câu có dấu nhưng chỉ 19,0% với câu không dấu.
  - Chọn theo kiểu gõ (câu có dấu dùng Hybrid với E5, câu không dấu dùng BM25) cho MRR@10 trung bình 0,765, so với 0,585 của bản đang dùng.
  - Thêm rerank (đo trên 1.000 câu chọn ngẫu nhiên): câu có dấu tăng Recall@1 từ 74,0% lên 79,7%, câu không dấu giảm Recall@5 từ 80,6% xuống 61,4%, chậm thêm khoảng 0,5 giây mỗi câu trên CPU.
  - E5, rerank và cách chọn theo kiểu gõ mới là thử nghiệm, chưa đưa vào ứng dụng.
  - Bộ này chỉ dùng để đo, không nạp vào kho của ứng dụng: khoảng một phần ba là bài về dược liệu và trang tải không ghi giấy phép.
- **Truy xuất trên kho của ứng dụng** (`scripts/eval_retrieval.py`): 51 câu hỏi gán nhãn tài liệu liên quan; so sánh BM25, vector, hybrid bằng Hit@k, Recall@k, MRR, nDCG@k. Kết quả hiện tại ở [eval_retrieval.md](eval_retrieval.md). Nên chạy lại với `EMBEDDING_BACKEND=sentence-transformers` để có số liệu cho embedding ngữ nghĩa thật.
- **So sánh cấu hình trên kho của ứng dụng** (`scripts/eval_compare.py`): 6 cấu hình BM25/vector/hybrid trên câu có dấu, không dấu và gõ sai chính tả; độ dài đoạn; có hoặc không ghép tiêu đề. Kết quả ở [so_sanh_cau_hinh.md](so_sanh_cau_hinh.md). Bộ câu nhỏ nên chênh lệch giữa các cách tìm chưa đáng tin; dùng để chọn độ dài đoạn.
- **Embedding E5 và rerank trên kho của ứng dụng** (`scripts/eval_models.py`): thử nghiệm riêng, chưa đưa vào ứng dụng. Với câu có dấu, hybrid + rerank tăng Hit@1 từ 45 lên 50/51; với câu không dấu thì giảm từ 41 xuống 36/51. Kết quả ở [so_sanh_mo_hinh.md](so_sanh_mo_hinh.md).
- **Kiểm thử chức năng** (`tests/`, 66 test): RAG, tool, guardrail, tự kiểm tra câu trả lời, vòng lặp agent (dùng Claude giả lập kiểm tra lịch sử append-only, trích dẫn, ghi nhớ hồ sơ, cảnh báo, compaction, xử lý lỗi), API end-to-end, sổ khám bệnh, trích thông tin từ lời kể, xác minh email và giờ gửi nhắc lịch.
- **Chấm câu trả lời** (`scripts/eval_answers.py`, gọi Claude nên tốn phí): 12 câu kiến thức so OCEAN với cùng mô hình không có kho và công cụ, 8 tình huống đặc biệt (cấp cứu, ngoài phạm vi, riêng tư, ép kê đơn...). Với OCEAN, câu trả lời trước và sau bước tự kiểm tra đều được chấm. Một mô hình Claude khác làm giám khảo, không được cho biết câu trả lời của hệ thống nào, chấm đủ ý, mâu thuẫn với tài liệu, đúng trọng tâm và bám nguồn (faithfulness). Ý chuẩn trích nguyên văn từ kho nên có lợi cho OCEAN. Giám khảo được thử trước bằng 3 câu cố ý sai, và người chấm lại 10 câu trên `phieu_cham.html` để tính tỉ lệ giống nhau.
- **Hướng mở rộng**: người có chuyên môn y tế kiểm duyệt ý chuẩn; thêm câu hỏi do người dùng thật đặt; chạy nhiều lượt để biết điểm dao động bao nhiêu.

## 7. Gợi ý khung báo cáo (theo đồ án mẫu)
1. Tóm tắt đề tài
2. Tổng quan: lý do chọn đề tài, phát biểu bài toán, mục tiêu, phạm vi, đóng góp
3. Cơ sở lý thuyết: LLM, RAG, hybrid search, agent tool-use, memory, context engineering, MCP
4. Nghiên cứu liên quan: chatbot y tế, RAG trong y khoa, guardrail
5. Phương pháp: mục 2–4 ở trên
6. Giao diện người dùng: Chat, Hồ sơ, Kho tri thức
7. Triển khai: Docker Compose, cấu hình
8. Thực nghiệm và đánh giá: mục 6
9. Kết luận và hướng phát triển: đăng nhập nhiều người dùng, kho tri thức lớn hơn có kiểm duyệt chuyên môn, reranker, đánh giá câu trả lời bằng LLM-as-a-judge, giọng nói
