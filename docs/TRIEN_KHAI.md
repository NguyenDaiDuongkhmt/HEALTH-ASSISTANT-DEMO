# Đưa ứng dụng lên Internet

Sau khi làm xong, ứng dụng có một địa chỉ dạng `https://ten-app.up.railway.app`. Ai có đường link
đều mở được, trên điện thoại (4G hay Wi-Fi nào cũng được) hoặc máy tính. Ứng dụng chạy 24/7 nên
email nhắc uống thuốc vẫn gửi khi laptop của bạn đã tắt. Địa chỉ là `https`, nên micro trên điện
thoại cũng dùng được.

Hướng dẫn dùng **Railway** (railway.com): kết nối với GitHub, tự build từ `Dockerfile` có sẵn
trong repo, có ổ đĩa lưu dữ liệu và tự cấp https. Cách khác xem cuối trang.

> 💰 **Chi phí.** Railway không có gói miễn phí dùng lâu dài. Gói Hobby khoảng **5 USD/tháng**,
> đã gồm một phần tài nguyên, đủ cho đồ án. Giá có thể thay đổi, hãy xem tại railway.com/pricing
> trước khi đăng ký. Tiền gọi Claude API tính riêng ở Claude Console.

---

## Bước 0: Chuẩn bị

- Code đã nằm trên GitHub. Railway lấy code từ một **nhánh (branch)**. Code mới nhất đang ở nhánh
  `claude/wizardly-tesla-5x43lz`. Bạn có hai lựa chọn:
  - **Gộp (merge) vào `main`** trên GitHub, rồi cho Railway dùng `main` (gọn hơn về lâu dài), hoặc
  - để nguyên và chọn nhánh `claude/wizardly-tesla-5x43lz` ở bước 2.
- Có sẵn: khoá Claude API, mật khẩu ứng dụng Gmail (nếu muốn gửi email thật).

## Bước 1: Tạo tài khoản Railway

1. Vào https://railway.com, bấm **Login** và chọn **Login with GitHub**.
2. Nâng lên gói **Hobby** (cần thẻ thanh toán quốc tế: Visa/Mastercard, thẻ ghi nợ cũng được).

## Bước 2: Tạo dự án từ GitHub

1. Bấm **New Project** rồi chọn **Deploy from GitHub repo**.
2. Lần đầu, Railway xin quyền đọc repo: cho phép repo `health-assistant-demo`.
3. Chọn repo. Railway thấy `Dockerfile` và bắt đầu build (vài phút).
4. Nếu code chưa nằm ở `main`: mở service, vào **Settings → Source → Branch** rồi chọn
   `claude/wizardly-tesla-5x43lz`.

Lần build đầu có thể chạy được nhưng chưa có dữ liệu bền và chưa có biến cấu hình. Làm tiếp các bước dưới.

## Bước 3: Gắn ổ đĩa lưu dữ liệu (QUAN TRỌNG)

Không có ổ đĩa thì **mỗi lần cập nhật code, toàn bộ tài khoản, hồ sơ, sổ khám bị xoá sạch**.

1. Trong dự án, bấm chuột phải vào service (hoặc **+ New**), chọn **Volume**.
2. Gắn vào service của app, **Mount path** điền đúng: `/data`
3. Dung lượng 1 GB là quá đủ.

Ứng dụng tự lưu mọi thứ vào `/data` (CSDL, chỉ mục tìm kiếm, tài liệu tri thức). Lần chạy đầu nó tự
chép bộ tài liệu mẫu vào đó.

## Bước 4: Khai báo biến cấu hình

Mở service, vào tab **Variables**, bấm **Raw Editor** rồi dán nội dung dưới đây và **sửa giá trị
cho bạn** (không dán file `.env` lên GitHub; khai báo ở đây là an toàn):

```
ANTHROPIC_API_KEY=khoa-claude-cua-ban
CLAUDE_MODEL=claude-opus-5-5

ADMIN_USERNAME=quantri
ADMIN_PASSWORD=mot-mat-khau-dai-va-kho-doan

SIGNUP_CODE=ma-moi-tuy-ban-dat
DAILY_AI_LIMIT=30

SMTP_USERNAME=gmail-gui@gmail.com
SMTP_PASSWORD=mat-khau-ung-dung-16-ky-tu
TIMEZONE=Asia/Ho_Chi_Minh
APP_URL=https://dien-sau-buoc-5.up.railway.app
```

Ý nghĩa các biến bảo vệ:

| Biến | Vì sao cần khi đưa lên mạng |
|---|---|
| `SIGNUP_CODE` | Mã mời. Người lạ có link cũng **không đăng ký được** nếu không có mã. Bạn chỉ đưa mã cho người dùng thật (người nhà, thầy cô, bạn cùng nhóm). Để trống thì ai cũng đăng ký được. |
| `DAILY_AI_LIMIT` | Mỗi tài khoản chỉ được hỏi AI tối đa bấy nhiêu lần mỗi ngày (chat + đọc lời kể lần khám). Mỗi câu hỏi tốn tiền API của bạn; giới hạn này chặn việc một người dùng hết tiền. |
| `ADMIN_PASSWORD` | Trên Internet sẽ có người thử dò mật khẩu. Dùng mật khẩu dài (≥ 12 ký tự), không dùng lại mật khẩu khác. |

Muốn tiết kiệm tiền API hơn thì đổi `CLAUDE_MODEL=claude-sonnet-5-5`.

Lưu biến xong, Railway tự chạy lại app.

## Bước 5: Lấy đường link https

1. Mở service, vào **Settings → Networking**, bấm **Generate Domain**.
2. Railway cấp địa chỉ dạng `https://xxxx.up.railway.app`. Nếu được hỏi cổng, để mặc định (app tự
   đọc biến `PORT` Railway cấp).
3. Quay lại **Variables**, sửa `APP_URL` thành đúng địa chỉ này (để link trong email nhắc trỏ đúng).

## Bước 6: Kiểm tra

1. Mở link trên điện thoại bằng **4G** (tắt Wi-Fi) để chắc chắn ai ở đâu cũng vào được.
2. Đăng ký tài khoản với mã mời. Nhập email, nhận mã, tạo hồ sơ.
3. Vào **Sổ khám bệnh**, bấm micro và nói thử một lần khám.
4. Vào **Nhắc lịch & email**, bấm **Gửi email thử**.
5. Đăng nhập bằng tài khoản quản trị để thấy mục **Kho tri thức**.

Xem nhật ký: mở service, chọn **Deployments**, rồi chọn bản đang chạy, mục **View logs**.

## Cập nhật sau này

Mỗi lần đẩy (push) code mới lên đúng nhánh trên GitHub, Railway tự build và chạy bản mới. Dữ liệu
trong ổ `/data` được giữ nguyên.

## Giữ an toàn chi phí

- Vào **Claude Console** (platform.claude.com), đặt **giới hạn chi tiêu hàng tháng** (spend limit) cho
  khoá API. Đây là chốt chặn cuối cùng nếu có gì bất thường.
- Railway cũng có mục giới hạn chi tiêu (usage limit) trong phần thanh toán.
- Khi không cần nữa (ví dụ sau buổi bảo vệ đồ án), xoá dự án trên Railway để không bị tính tiền tiếp.

## Sự cố thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| Đăng ký xong, cập nhật code thì mất hết tài khoản | Chưa gắn ổ đĩa hoặc mount path không phải `/data` (bước 3). |
| Chat báo "chưa có thông tin xác thực Claude API" | Thiếu hoặc sai `ANTHROPIC_API_KEY` ở Variables. |
| Không gửi được email, báo Gmail từ chối đăng nhập | `SMTP_PASSWORD` phải là mật khẩu ứng dụng, không phải mật khẩu Gmail. |
| Nhắc uống thuốc lệch giờ | Kiểm tra `TIMEZONE=Asia/Ho_Chi_Minh`. |
| Build lỗi | Xem log build; thường do chọn sai nhánh (bước 2). |

## Cách khác (không dùng Railway)

Ứng dụng là một Docker image bình thường, chạy được ở mọi nơi có Docker và ổ đĩa:

- **Render / Fly.io**: tương tự Railway; nhớ chọn gói có ổ đĩa (persistent disk / volume) gắn vào
  `/data` và **không** chọn gói miễn phí tự tắt khi không dùng (bộ nhắc lịch sẽ ngừng).
- **VPS** (máy chủ ảo, vài USD/tháng): cài Docker rồi chạy:

  ```bash
  docker build -t health-assistant .
  docker run -d --restart unless-stopped -p 80:8000 -v health_data:/data --env-file backend/.env health-assistant
  ```

  Muốn có https trên VPS thì cần tên miền và một reverse proxy như Caddy (tự lấy chứng chỉ https).

Yêu cầu chung: chỉ chạy **một** bản app (một instance). SQLite, chỉ mục tìm kiếm cục bộ và bộ nhắc
lịch không được chạy song song nhiều bản.
