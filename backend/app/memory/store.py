"""Bộ nhớ của trợ lý, lưu trong SQLite.

- Bộ nhớ ngắn hạn (Session): ``events`` là danh sách message gửi cho Claude, chỉ thêm vào
  (append-only) để giữ nguyên tiền tố hội thoại: prompt cache tiếp tục trúng và các khối
  thinking cũ vẫn hợp lệ. ``state`` là vùng nhớ tạm (bản tóm tắt, vị trí bắt đầu ngữ cảnh...).
- Lịch sử hiển thị (``turns``): những gì giao diện cần (câu hỏi, câu trả lời, nguồn, tool đã gọi).
- Bộ nhớ dài hạn (``profile_facts``): hồ sơ sức khoẻ người dùng tự cung cấp (tuổi, bệnh nền,
  dị ứng...) - tồn tại qua nhiều phiên, người dùng xem/sửa/xoá được.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

PROFILE_KEYS = {
    "age": "Tuổi",
    "sex": "Giới tính",
    "weight_kg": "Cân nặng (kg)",
    "height_cm": "Chiều cao (cm)",
    "conditions": "Bệnh nền / tiền sử",
    "allergies": "Dị ứng",
    "medications": "Thuốc đang dùng",
    "pregnancy": "Mang thai / cho con bú",
    "lifestyle": "Lối sống (hút thuốc, rượu bia, vận động)",
    "notes": "Ghi chú khác",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT 'Cuộc trò chuyện mới',
    state TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id, id);
CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    extra TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS profile_facts (
    user_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (user_id, key)
);
"""


class MemoryStore:
    def __init__(self, db_path: Path | str):
        if str(db_path) != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        self._lock = threading.Lock()

    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    # --------------------------------------------------------------- sessions
    def create_session(self, user_id: str = "default", session_id: str | None = None) -> str:
        sid = session_id or uuid.uuid4().hex
        now = time.time()
        self._exec(
            "INSERT OR IGNORE INTO sessions(id, user_id, created_at, updated_at) VALUES (?,?,?,?)",
            (sid, user_id, now, now),
        )
        return sid

    def get_session(self, session_id: str) -> dict | None:
        row = self._exec("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["state"] = json.loads(d["state"])
        return d

    def list_sessions(self, user_id: str = "default") -> list[dict]:
        rows = self._exec(
            "SELECT id, title, created_at, updated_at FROM sessions WHERE user_id=? ORDER BY updated_at DESC",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def rename_session(self, session_id: str, title: str) -> None:
        self._exec("UPDATE sessions SET title=?, updated_at=? WHERE id=?", (title[:120], time.time(), session_id))

    def delete_session(self, session_id: str) -> None:
        self._exec("DELETE FROM sessions WHERE id=?", (session_id,))

    def get_state(self, session_id: str) -> dict:
        s = self.get_session(session_id)
        return s["state"] if s else {}

    def update_state(self, session_id: str, **changes) -> dict:
        state = self.get_state(session_id)
        state.update(changes)
        self._exec(
            "UPDATE sessions SET state=?, updated_at=? WHERE id=?",
            (json.dumps(state, ensure_ascii=False), time.time(), session_id),
        )
        return state

    # ----------------------------------------------------------------- events
    def append_events(self, session_id: str, messages: list[dict]) -> None:
        now = time.time()
        with self._lock:
            self._conn.executemany(
                "INSERT INTO events(session_id, role, content, created_at) VALUES (?,?,?,?)",
                [(session_id, m["role"], json.dumps(m["content"], ensure_ascii=False), now) for m in messages],
            )
            self._conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (now, session_id))
            self._conn.commit()

    def get_events(self, session_id: str, start: int = 0) -> list[dict]:
        rows = self._exec(
            "SELECT role, content FROM events WHERE session_id=? ORDER BY id", (session_id,)
        ).fetchall()
        return [{"role": r["role"], "content": json.loads(r["content"])} for r in rows[start:]]

    def count_events(self, session_id: str) -> int:
        return self._exec("SELECT COUNT(*) FROM events WHERE session_id=?", (session_id,)).fetchone()[0]

    # ------------------------------------------------------------------ turns
    def add_turn(self, session_id: str, question: str, answer: str, extra: dict) -> None:
        self._exec(
            "INSERT INTO turns(session_id, question, answer, extra, created_at) VALUES (?,?,?,?,?)",
            (session_id, question, answer, json.dumps(extra, ensure_ascii=False), time.time()),
        )

    def get_turns(self, session_id: str) -> list[dict]:
        rows = self._exec(
            "SELECT question, answer, extra, created_at FROM turns WHERE session_id=? ORDER BY id", (session_id,)
        ).fetchall()
        return [
            {"question": r["question"], "answer": r["answer"], "created_at": r["created_at"], **json.loads(r["extra"])}
            for r in rows
        ]

    # ---------------------------------------------------------------- profile
    def get_profile(self, user_id: str = "default") -> dict[str, str]:
        rows = self._exec("SELECT key, value FROM profile_facts WHERE user_id=? ORDER BY key", (user_id,)).fetchall()
        return {r["key"]: r["value"] for r in rows}

    def set_profile_fact(self, key: str, value: str, user_id: str = "default") -> None:
        if key not in PROFILE_KEYS:
            raise ValueError(f"Khoá hồ sơ không hợp lệ: {key}")
        value = value.strip()
        if not value:
            self.delete_profile_fact(key, user_id)
            return
        self._exec(
            "INSERT INTO profile_facts(user_id, key, value, updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (user_id, key, value[:500], time.time()),
        )

    def delete_profile_fact(self, key: str, user_id: str = "default") -> None:
        self._exec("DELETE FROM profile_facts WHERE user_id=? AND key=?", (user_id, key))

    def clear_profile(self, user_id: str = "default") -> None:
        self._exec("DELETE FROM profile_facts WHERE user_id=?", (user_id,))


def format_profile(profile: dict[str, str]) -> str:
    if not profile:
        return "(Người dùng chưa cung cấp thông tin sức khoẻ nào.)"
    return "\n".join(f"- {PROFILE_KEYS.get(k, k)}: {v}" for k, v in profile.items())
