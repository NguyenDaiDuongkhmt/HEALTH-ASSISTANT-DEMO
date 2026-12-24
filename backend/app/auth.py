"""Đăng ký / đăng nhập người dùng.

Bảo mật mật khẩu:
- KHÔNG lưu mật khẩu gốc. Mỗi mật khẩu được băm bằng scrypt (hàm băm "chậm", chống dò
  mật khẩu bằng GPU) với một salt ngẫu nhiên 16 byte riêng cho từng người dùng.
  Lộ cơ sở dữ liệu thì kẻ tấn công cũng chỉ thấy salt + giá trị băm.
- So sánh giá trị băm bằng hmac.compare_digest (thời gian hằng) để tránh tấn công đo thời gian.
- Token đăng nhập là chuỗi ngẫu nhiên 256 bit; CSDL chỉ lưu SHA-256 của token.
- Sai mật khẩu quá nhiều lần liên tiếp -> tạm khoá đăng nhập tên đó vài phút.

Quản trị viên: chỉ MỘT tài khoản, tạo sẵn từ ADMIN_USERNAME / ADMIN_PASSWORD trong .env lúc
khởi động (cột users.is_admin). Đăng ký qua web luôn tạo người dùng thường, và tên của quản
trị viên bị giữ chỗ nên không ai đăng ký trùng được.

Email nhắc lịch: người dùng nhập email, hệ thống gửi mã 6 số; chỉ khi nhập đúng mã thì email mới
được dùng để gửi nhắc nhở (tránh gửi thư rác tới email của người khác). Mã cũng chỉ lưu SHA-256.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import math
import re
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("health-assistant.auth")
ADMIN_PASSWORD_MIN = 8

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.]{3,32}$")
PASSWORD_MIN, PASSWORD_MAX = 6, 128
TOKEN_TTL_SECONDS = 30 * 24 * 3600  # token hết hạn sau 30 ngày
MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 5 * 60

# Tham số scrypt (khuyến nghị OWASP: N=2^17, r=8, p=1 -> ~128 MB RAM mỗi lần băm)
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**17, 8, 1
SCRYPT_MAXMEM = 256 * 1024 * 1024

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_tokens (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tokens_user ON auth_tokens(user_id);
CREATE TABLE IF NOT EXISTS email_codes (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    sent_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0
);
"""

# Cột thêm dần qua các phiên bản (CSDL cũ được bổ sung lúc khởi động)
_USER_COLUMNS = {
    "is_admin": "INTEGER NOT NULL DEFAULT 0",
    "email": "TEXT NOT NULL DEFAULT ''",
    "notify_meds": "INTEGER NOT NULL DEFAULT 1",
    "notify_followups": "INTEGER NOT NULL DEFAULT 1",
}
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")
EMAIL_CODE_TTL = 10 * 60
EMAIL_CODE_COOLDOWN = 60  # giây giữa hai lần gửi mã
EMAIL_CODE_MAX_ATTEMPTS = 5
EMAIL_CODES_PER_DAY = 10  # số mã tối đa gửi cho một tài khoản trong 24 giờ


class AuthError(Exception):
    """Lỗi nghiệp vụ, có mã HTTP gợi ý và thông báo tiếng Việt cho người dùng."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class User:
    id: str
    username: str
    is_admin: bool = False


def hash_password(password: str, *, n: int = SCRYPT_N, r: int = SCRYPT_R, p: int = SCRYPT_P) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=SCRYPT_MAXMEM, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_hex, digest_hex = stored.split("$")
        if algo != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt_hex), n=int(n), r=int(r), p=int(p),
            maxmem=SCRYPT_MAXMEM, dklen=len(digest_hex) // 2,
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class _Result:
    """Kết quả truy vấn đã đọc xong (thay cho sqlite3.Cursor)."""

    def __init__(self, rows: list[sqlite3.Row]):
        self._rows = rows

    def fetchone(self) -> sqlite3.Row | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[sqlite3.Row]:
        return self._rows


class AuthStore:
    def __init__(self, db_path: Path | str, *, scrypt_n: int = SCRYPT_N):
        if str(db_path) != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(users)")}
        for name, decl in _USER_COLUMNS.items():
            if name not in cols:  # CSDL tạo từ phiên bản cũ
                self._conn.execute(f"ALTER TABLE users ADD COLUMN {name} {decl}")
        self._conn.commit()
        self._lock = threading.Lock()
        self._reserved: set[str] = set()  # tên không cho đăng ký (tên quản trị viên)
        self._scrypt_n = scrypt_n
        # Giá trị băm giả để thời gian xử lý "tên không tồn tại" giống "sai mật khẩu"
        self._dummy_hash = hash_password(secrets.token_hex(8), n=scrypt_n)
        self._failed: dict[str, list[float]] = {}
        self._codes_sent: dict[str, list[float]] = {}  # các lần gửi mã OTP trong 24 giờ qua

    def _exec(self, sql: str, params: tuple = ()) -> "_Result":
        # Đọc hết kết quả TRONG lúc giữ khoá: kết nối SQLite dùng chung giữa các luồng, nếu
        # đọc sau khi nhả khoá thì một truy vấn song song có thể làm hỏng kết quả đang đọc.
        with self._lock:
            cur = self._conn.execute(sql, params)
            rows = cur.fetchall()
            self._conn.commit()
            return _Result(rows)

    # ------------------------------------------------------------- register
    def register(self, username: str, password: str) -> User:
        username = username.strip()
        if not USERNAME_RE.match(username):
            raise AuthError(422, "Tên đăng nhập dài 3–32 ký tự, chỉ gồm chữ không dấu, số, dấu chấm hoặc gạch dưới.")
        if not (PASSWORD_MIN <= len(password) <= PASSWORD_MAX):
            raise AuthError(422, f"Mật khẩu phải dài từ {PASSWORD_MIN} đến {PASSWORD_MAX} ký tự.")
        if username.lower() in self._reserved or self.username_taken(username):
            raise AuthError(409, "Tên đăng nhập đã tồn tại, vui lòng chọn tên khác.")
        user = User(id="u_" + secrets.token_hex(8), username=username)
        try:
            self._exec(
                "INSERT INTO users(id, username, password_hash, created_at) VALUES (?,?,?,?)",
                (user.id, username, hash_password(password, n=self._scrypt_n), time.time()),
            )
        except sqlite3.IntegrityError:  # hai người đăng ký cùng tên cùng lúc
            raise AuthError(409, "Tên đăng nhập đã tồn tại, vui lòng chọn tên khác.") from None
        return user

    def username_taken(self, username: str) -> bool:
        if username.strip().lower() in self._reserved:
            return True
        row = self._exec("SELECT 1 FROM users WHERE username=?", (username.strip(),)).fetchone()
        return row is not None

    # ---------------------------------------------------------------- admin
    def ensure_admin(self, username: str, password: str) -> bool:
        """Tạo/cập nhật tài khoản quản trị từ cấu hình. Trả về True nếu có quản trị viên.

        Chạy mỗi lần khởi động: đổi ADMIN_PASSWORD trong .env rồi khởi động lại là đổi mật khẩu.
        Mọi tài khoản khác bị gỡ quyền, nên luôn chỉ có đúng tài khoản trong .env là quản trị viên.
        """
        username = username.strip()
        if username:
            self._reserved.add(username.lower())
        if not username or not password:
            self._exec("UPDATE users SET is_admin=0 WHERE is_admin=1")
            if username:
                log.warning("Có ADMIN_USERNAME nhưng thiếu ADMIN_PASSWORD: chưa tạo tài khoản quản trị")
            return False
        if not USERNAME_RE.match(username):
            raise ValueError("ADMIN_USERNAME dài 3–32 ký tự, chỉ gồm chữ không dấu, số, dấu chấm hoặc gạch dưới")
        if len(password) < ADMIN_PASSWORD_MIN:
            raise ValueError(f"ADMIN_PASSWORD phải dài ít nhất {ADMIN_PASSWORD_MIN} ký tự")

        row = self._exec("SELECT id, password_hash, is_admin FROM users WHERE username=?", (username,)).fetchone()
        if row is None:
            uid = "u_" + secrets.token_hex(8)
            self._exec(
                "INSERT INTO users(id, username, password_hash, created_at, is_admin) VALUES (?,?,?,?,1)",
                (uid, username, hash_password(password, n=self._scrypt_n), time.time()),
            )
            log.info("Đã tạo tài khoản quản trị '%s'", username)
        else:
            uid = row["id"]
            if not row["is_admin"]:
                log.warning("Tài khoản '%s' đã có từ trước: chuyển thành quản trị viên và đặt lại mật khẩu", username)
                self._exec("DELETE FROM auth_tokens WHERE user_id=?", (uid,))  # đăng xuất mọi phiên cũ
            if not verify_password(password, row["password_hash"]):
                self._exec("UPDATE users SET password_hash=? WHERE id=?", (hash_password(password, n=self._scrypt_n), uid))
            self._exec("UPDATE users SET is_admin=1 WHERE id=?", (uid,))
        self._exec("UPDATE users SET is_admin=0 WHERE is_admin=1 AND id<>?", (uid,))
        return True

    # ---------------------------------------------------------------- login
    def login(self, username: str, password: str) -> tuple[User, str]:
        key = username.strip().lower()
        now = time.time()
        recent = [t for t in self._failed.get(key, []) if now - t < LOCKOUT_SECONDS]
        if len(recent) >= MAX_FAILED_LOGINS:
            wait = int(LOCKOUT_SECONDS - (now - recent[0])) // 60 + 1
            raise AuthError(429, f"Sai mật khẩu quá nhiều lần. Vui lòng thử lại sau khoảng {wait} phút.")

        row = self._exec(
            "SELECT id, username, password_hash, is_admin FROM users WHERE username=?", (username.strip(),)
        ).fetchone()
        ok = verify_password(password, row["password_hash"] if row else self._dummy_hash)
        if not row or not ok:
            self._failed[key] = recent + [now]
            raise AuthError(401, "Sai tên đăng nhập hoặc mật khẩu.")
        self._failed.pop(key, None)
        user = User(id=row["id"], username=row["username"], is_admin=bool(row["is_admin"]))
        return user, self.issue_token(user.id)

    def issue_token(self, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        self._exec("DELETE FROM auth_tokens WHERE expires_at < ?", (now,))
        self._exec(
            "INSERT INTO auth_tokens(token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
            (_token_hash(token), user_id, now, now + TOKEN_TTL_SECONDS),
        )
        return token

    def user_for_token(self, token: str) -> User | None:
        row = self._exec(
            "SELECT u.id, u.username, u.is_admin FROM auth_tokens t JOIN users u ON u.id = t.user_id "
            "WHERE t.token_hash=? AND t.expires_at > ?",
            (_token_hash(token), time.time()),
        ).fetchone()
        return User(id=row["id"], username=row["username"], is_admin=bool(row["is_admin"])) if row else None

    def logout(self, token: str) -> None:
        self._exec("DELETE FROM auth_tokens WHERE token_hash=?", (_token_hash(token),))

    # ------------------------------------------------------- email nhắc lịch
    def contact(self, user_id: str) -> dict:
        row = self._exec(
            "SELECT email, notify_meds, notify_followups FROM users WHERE id=?", (user_id,)
        ).fetchone()
        pending = self._exec(
            "SELECT email FROM email_codes WHERE user_id=? AND expires_at > ?", (user_id, time.time())
        ).fetchone()
        return {
            "email": row["email"] if row else "",
            "pending_email": pending["email"] if pending else "",
            "resend_after": self._resend_after(user_id),
            "notify_meds": bool(row["notify_meds"]) if row else True,
            "notify_followups": bool(row["notify_followups"]) if row else True,
        }

    def _resend_after(self, user_id: str) -> int:
        """Số giây còn phải đợi trước khi được gửi mã tiếp theo."""
        sent = self._codes_sent.get(user_id)
        return max(0, math.ceil(EMAIL_CODE_COOLDOWN - (time.time() - sent[-1]))) if sent else 0

    def start_email_verification(self, user_id: str, email: str) -> tuple[str, str]:
        """Tạo mã xác minh cho email mới. Trả về (email đã chuẩn hoá, mã 6 số) để gửi đi."""
        email = email.strip()
        if len(email) > 254 or not EMAIL_RE.match(email):
            raise AuthError(422, "Địa chỉ email chưa đúng. Ví dụ: tenban@gmail.com")
        now = time.time()
        if wait := self._resend_after(user_id):
            raise AuthError(429, f"Vui lòng đợi {wait} giây rồi gửi lại mã.")
        sent = [t for t in self._codes_sent.get(user_id, []) if now - t < 24 * 3600]
        if len(sent) >= EMAIL_CODES_PER_DAY:
            raise AuthError(429, "Bạn đã yêu cầu quá nhiều mã hôm nay. Vui lòng thử lại vào ngày mai.")
        self._codes_sent[user_id] = [*sent, now]
        code = f"{secrets.randbelow(10**6):06d}"
        self._exec(
            "INSERT INTO email_codes(user_id, email, code_hash, sent_at, expires_at, attempts) VALUES (?,?,?,?,?,0) "
            "ON CONFLICT(user_id) DO UPDATE SET email=excluded.email, code_hash=excluded.code_hash, "
            "sent_at=excluded.sent_at, expires_at=excluded.expires_at, attempts=0",
            (user_id, email, _token_hash(user_id + ":" + code), now, now + EMAIL_CODE_TTL),
        )
        return email, code

    def cancel_email_verification(self, user_id: str) -> None:
        self._exec("DELETE FROM email_codes WHERE user_id=?", (user_id,))

    def code_not_delivered(self, user_id: str) -> None:
        """Gửi email thất bại: huỷ mã và không tính lần gửi này, để người dùng thử lại được ngay."""
        self.cancel_email_verification(user_id)
        if self._codes_sent.get(user_id):
            self._codes_sent[user_id].pop()

    def verify_email(self, user_id: str, code: str) -> str:
        row = self._exec(
            "SELECT email, code_hash, expires_at, attempts FROM email_codes WHERE user_id=?", (user_id,)
        ).fetchone()
        if not row or row["expires_at"] < time.time():
            raise AuthError(410, "Mã đã hết hạn. Vui lòng gửi lại mã mới.")
        if row["attempts"] >= EMAIL_CODE_MAX_ATTEMPTS:
            raise AuthError(429, "Nhập sai quá nhiều lần. Vui lòng gửi lại mã mới.")
        if not hmac.compare_digest(_token_hash(user_id + ":" + code.strip()), row["code_hash"]):
            self._exec("UPDATE email_codes SET attempts = attempts + 1 WHERE user_id=?", (user_id,))
            raise AuthError(422, "Mã xác minh không đúng.")
        self._exec("UPDATE users SET email=? WHERE id=?", (row["email"], user_id))
        self.cancel_email_verification(user_id)
        return row["email"]

    def remove_email(self, user_id: str) -> None:
        self._exec("UPDATE users SET email='' WHERE id=?", (user_id,))
        self.cancel_email_verification(user_id)

    def set_notify_prefs(self, user_id: str, notify_meds: bool, notify_followups: bool) -> None:
        self._exec(
            "UPDATE users SET notify_meds=?, notify_followups=? WHERE id=?",
            (int(notify_meds), int(notify_followups), user_id),
        )

    def notify_targets(self) -> dict[str, dict]:
        """Tài khoản đã xác minh email: {user_id: {username, email, notify_meds, notify_followups}}."""
        rows = self._exec(
            "SELECT id, username, email, notify_meds, notify_followups FROM users WHERE email <> ''"
        ).fetchall()
        return {
            r["id"]: {"username": r["username"], "email": r["email"],
                      "notify_meds": bool(r["notify_meds"]), "notify_followups": bool(r["notify_followups"])}
            for r in rows
        }
