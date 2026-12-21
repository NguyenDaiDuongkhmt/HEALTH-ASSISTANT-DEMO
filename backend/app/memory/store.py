"""Bộ nhớ của trợ lý, lưu trong SQLite.

- Bộ nhớ ngắn hạn (Session): ``events`` là danh sách message gửi cho Claude, chỉ thêm vào
  (append-only) để giữ nguyên tiền tố hội thoại: prompt cache tiếp tục trúng và các khối
  thinking cũ vẫn hợp lệ. ``state`` là vùng nhớ tạm (bản tóm tắt, vị trí bắt đầu ngữ cảnh...).
- Lịch sử hiển thị (``turns``): những gì giao diện cần (câu hỏi, câu trả lời, nguồn, tool đã gọi).
- Hồ sơ (``patients``): một tài khoản có nhiều hồ sơ (bản thân, con, bố mẹ...). Phiên trò chuyện
  và thông tin sức khoẻ gắn với từng hồ sơ: cột ``user_id`` của ``sessions``/``profile_facts``
  chứa id hồ sơ.
- Bộ nhớ dài hạn (``profile_facts``): thông tin sức khoẻ của hồ sơ (ngày sinh, bệnh nền,
  dị ứng...) - tồn tại qua nhiều phiên, người dùng xem/sửa/xoá được.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from datetime import date
from pathlib import Path

PROFILE_KEYS = {
    "age": "Tuổi",
    "birth_date": "Ngày sinh (YYYY-MM-DD)",
    "sex": "Giới tính",
    "weight_kg": "Cân nặng (kg)",
    "height_cm": "Chiều cao (cm)",
    "conditions": "Bệnh nền / tiền sử",
    "allergies": "Dị ứng",
    "medications": "Thuốc đang dùng",
    "pregnancy": "Mang thai / cho con bú",
    "smoking": "Hút thuốc lá",
    "lifestyle": "Lối sống (rượu bia, vận động, ăn uống)",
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
CREATE TABLE IF NOT EXISTS patients (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    name TEXT NOT NULL,
    relation TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_patients_account ON patients(account_id, created_at);
CREATE TABLE IF NOT EXISTS profile_facts (
    user_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (user_id, key)
);
"""


class _Result:
    """Kết quả truy vấn đã đọc xong (thay cho sqlite3.Cursor)."""

    def __init__(self, rows: list[sqlite3.Row]):
        self._rows = rows

    def fetchone(self) -> sqlite3.Row | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[sqlite3.Row]:
        return self._rows


class MemoryStore:
    def __init__(self, db_path: Path | str):
        if str(db_path) != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        self._lock = threading.Lock()

    def _exec(self, sql: str, params: tuple = ()) -> "_Result":
        # Đọc hết kết quả TRONG lúc giữ khoá: kết nối SQLite dùng chung giữa các luồng, nếu
        # đọc sau khi nhả khoá thì một truy vấn song song có thể làm hỏng kết quả đang đọc.
        with self._lock:
            cur = self._conn.execute(sql, params)
            rows = cur.fetchall()
            self._conn.commit()
            return _Result(rows)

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

    # --------------------------------------------------------------- patients
    def create_patient(self, account_id: str, name: str, relation: str) -> dict:
        pid = "p_" + uuid.uuid4().hex[:16]
        now = time.time()
        self._exec(
            "INSERT INTO patients(id, account_id, name, relation, created_at) VALUES (?,?,?,?,?)",
            (pid, account_id, name.strip()[:60], relation, now),
        )
        return {"id": pid, "name": name.strip()[:60], "relation": relation, "created_at": now}

    def list_patients(self, account_id: str) -> list[dict]:
        rows = self._exec(
            "SELECT id, name, relation, created_at FROM patients WHERE account_id=? ORDER BY created_at",
            (account_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_patient(self, patient_id: str) -> dict | None:
        row = self._exec("SELECT * FROM patients WHERE id=?", (patient_id,)).fetchone()
        return dict(row) if row else None

    def update_patient(self, patient_id: str, name: str | None = None, relation: str | None = None) -> None:
        if name is not None:
            self._exec("UPDATE patients SET name=? WHERE id=?", (name.strip()[:60], patient_id))
        if relation is not None:
            self._exec("UPDATE patients SET relation=? WHERE id=?", (relation, patient_id))

    def delete_patient(self, patient_id: str) -> None:
        """Xoá hồ sơ cùng toàn bộ phiên trò chuyện và thông tin sức khoẻ của nó."""
        self._exec("DELETE FROM sessions WHERE user_id=?", (patient_id,))
        self._exec("DELETE FROM profile_facts WHERE user_id=?", (patient_id,))
        self._exec("DELETE FROM patients WHERE id=?", (patient_id,))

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


def age_from_birth_date(value: str, today: date | None = None) -> str | None:
    """'2023-05-10' -> '2 tuổi 7 tháng' (trẻ dưới 6 tuổi ghi thêm số tháng)."""
    try:
        born = date.fromisoformat(value)
    except ValueError:
        return None
    today = today or date.today()
    months = (today.year - born.year) * 12 + today.month - born.month - (today.day < born.day)
    if months < 0:
        return None
    years, rem = divmod(months, 12)
    if years == 0:
        return f"{months} tháng tuổi"
    if years < 6 and rem:
        return f"{years} tuổi {rem} tháng"
    return f"{years} tuổi"


def format_profile(profile: dict[str, str], today: date | None = None) -> str:
    if not profile:
        return "(Chưa có thông tin sức khoẻ nào.)"
    lines = []
    for k, v in profile.items():
        lines.append(f"- {PROFILE_KEYS.get(k, k)}: {v}")
        if k == "birth_date" and (age := age_from_birth_date(v, today)):
            lines.append(f"- Tuổi hiện tại (tính từ ngày sinh): {age}")
    return "\n".join(lines)
