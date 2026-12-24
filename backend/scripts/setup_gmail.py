"""Cài Gmail để OCEAN gửi email thật (mã OTP, nhắc uống thuốc, nhắc tái khám).

Hỏi địa chỉ Gmail và Mật khẩu ứng dụng, gửi thử một email; gửi được mới lưu vào backend/.env.
Trên Windows: bấm đúp cai-gmail.bat.  Cách khác:  python -m scripts.setup_gmail
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
from getpass import getpass
from pathlib import Path

from app.config import BACKEND_DIR, Settings
from app.notify import Mailer, MailError

ENV_FILE = BACKEND_DIR / ".env"
GUIDE = """
=== CÀI GMAIL CHO OCEAN ===

Cần một tài khoản Gmail để GỬI email, và một "Mật khẩu ứng dụng" 16 chữ cái:
  1. Bật Xác minh 2 bước:   https://myaccount.google.com/signinoptions/twosv
  2. Tạo mật khẩu ứng dụng: https://myaccount.google.com/apppasswords
     (đặt tên là OCEAN, bấm Tạo, rồi chép 16 chữ cái hiện ra)

Đây KHÔNG phải mật khẩu đăng nhập Gmail. Không gửi mật khẩu này cho ai, kể cả qua chat.
"""


def update_env(path: Path, values: dict[str, str]) -> None:
    """Sửa đúng các dòng KEY=..., giữ nguyên mọi dòng khác; thiếu dòng nào thì thêm vào cuối."""
    if not path.exists():
        shutil.copyfile(path.with_name(".env.example"), path)
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    for key, value in values.items():
        found = False
        for i, line in enumerate(lines):
            if re.match(rf"\s*(export\s+)?{key}\s*=", line):
                lines[i], found = f"{key}={value}", True
        if not found:
            lines.append(f"{key}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def ask_address() -> str:
    while True:
        address = input("Địa chỉ Gmail dùng để gửi: ").strip()
        if re.fullmatch(r"[^@\s]+@[A-Za-z0-9.-]+\.[A-Za-z]+", address):
            return address
        print("  Địa chỉ chưa đúng. Ví dụ: tenban@gmail.com")


def ask_password() -> str:
    print("\nDán mật khẩu ứng dụng rồi bấm Enter (bấm chuột phải để dán; màn hình KHÔNG hiện chữ là bình thường).")
    while True:
        password = re.sub(r"[^A-Za-z]", "", getpass("Mật khẩu ứng dụng: "))
        if len(password) == 16:
            return password
        print(f"  Nhận được {len(password)} chữ cái, cần đúng 16. Hãy chép lại mật khẩu ứng dụng rồi dán bằng chuột phải.")


def main() -> int:
    logging.disable(logging.CRITICAL)  # lỗi đã được giải thích bằng tiếng Việt bên dưới
    print(GUIDE)
    while True:
        values = {"SMTP_HOST": "smtp.gmail.com", "SMTP_PORT": "587", "SMTP_USERNAME": ask_address(),
                  "SMTP_PASSWORD": ask_password(), "SMTP_FROM": ""}
        address = values["SMTP_USERNAME"]
        print(f"\nĐang gửi email thử tới {address} ...")
        mailer = Mailer(Settings(_env_file=None, **{k.lower(): v for k, v in values.items()}))
        try:
            asyncio.run(mailer.send(address, "OCEAN đã kết nối Gmail",
                                    "Cài đặt thành công. Từ giờ OCEAN gửi mã OTP và nhắc lịch bằng tài khoản này."))
        except MailError as e:
            print(f"\n  CHƯA ĐƯỢC: {e}\n  Chưa lưu gì. Nhập lại, hoặc bấm Ctrl+C để thoát.\n")
            continue
        update_env(ENV_FILE, values)
        print(f"\n  THÀNH CÔNG. Đã lưu vào {ENV_FILE}")
        print(f"  Mở hộp thư {address} để xem email thử (xem cả mục Thư rác).")
        print("  Bước cuối: bấm đúp chay-web.bat để bật lại web.")
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nĐã thoát, chưa thay đổi gì.")
