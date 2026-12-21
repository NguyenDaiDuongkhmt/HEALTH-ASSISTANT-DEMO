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
- Sổ khám bệnh (``visits``, ``medications``): các lần đi khám của từng hồ sơ, đơn thuốc kèm
  giờ uống và ngày tái khám. ``reminders_sent`` ghi lại nhắc nhở đã gửi để không gửi trùng.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from datetime import date, timedelta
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
CREATE TABLE IF NOT EXISTS visits (
    id TEXT PRIMARY KEY,
    patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    visit_date TEXT NOT NULL,
    place TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    followup_date TEXT NOT NULL DEFAULT '',
    followup_time TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_visits_patient ON visits(patient_id, visit_date);
CREATE TABLE IF NOT EXISTS medications (
    id TEXT PRIMARY KEY,
    visit_id TEXT NOT NULL REFERENCES visits(id) ON DELETE CASCADE,
    name TEXT NOT NULL DEFAULT '',
    dose TEXT NOT NULL DEFAULT '',
    times TEXT NOT NULL DEFAULT '[]',
    meal TEXT NOT NULL DEFAULT '',
    start_date TEXT NOT NULL,
    days INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_medications_visit ON medications(visit_id, position);
CREATE TABLE IF NOT EXISTS ai_usage (
    account_id TEXT NOT NULL,
    day TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (account_id, day)
);
CREATE TABLE IF NOT EXISTS reminders_sent (
    key TEXT PRIMARY KEY,
    sent_at REAL NOT NULL
);
"""

VISIT_FIELDS = ("visit_date", "place", "reason", "notes", "followup_date", "followup_time")
MED_FIELDS = ("name", "dose", "times", "meal", "start_date", "days", "note")


def medication_end(med: dict) -> date | None:
    """Ngày cuối cùng còn uống thuốc; None = dùng lâu dài (không ghi số ngày)."""
    if not med.get("days"):
        return None
    return date.fromisoformat(med["start_date"]) + timedelta(days=int(med["days"]) - 1)


def medication_active(med: dict, day: date) -> bool:
    start = date.fromisoformat(med["start_date"])
    end = medication_end(med)
    return start <= day and (end is None or day <= end)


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

    def _write_many(self, statements: list[tuple[str, tuple]]) -> None:
        """Chạy nhiều câu lệnh trong cùng một giao dịch (lỗi giữa chừng thì không ghi gì)."""
        with self._lock:
            try:
                for sql, params in statements:
                    self._conn.execute(sql, params)
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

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
        self._exec("DELETE FROM patients WHERE id=?", (patient_id,))  # sổ khám bệnh xoá theo (CASCADE)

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

    # ------------------------------------------------------------ sổ khám bệnh
    def _visit_statements(self, vid: str, data: dict) -> list[tuple[str, tuple]]:
        stmts: list[tuple[str, tuple]] = [("DELETE FROM medications WHERE visit_id=?", (vid,))]
        for i, m in enumerate(data.get("medications", [])):
            stmts.append((
                "INSERT INTO medications(id, visit_id, name, dose, times, meal, start_date, days, note, position) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("m_" + uuid.uuid4().hex[:16], vid, m["name"], m["dose"], json.dumps(m["times"]), m["meal"],
                 m["start_date"] or data["visit_date"], int(m["days"]), m["note"], i),
            ))
        return stmts

    def add_visit(self, patient_id: str, data: dict) -> dict:
        vid = "v_" + uuid.uuid4().hex[:16]
        self._write_many([
            ("INSERT INTO visits(id, patient_id, visit_date, place, reason, notes, followup_date, followup_time, "
             "created_at) VALUES (?,?,?,?,?,?,?,?,?)",
             (vid, patient_id, *(data[k] for k in VISIT_FIELDS), time.time())),
            *self._visit_statements(vid, data),
        ])
        return self.get_visit(vid)  # type: ignore[return-value]

    def update_visit(self, visit_id: str, data: dict) -> dict:
        self._write_many([
            ("UPDATE visits SET " + ", ".join(f"{k}=?" for k in VISIT_FIELDS) + " WHERE id=?",
             (*(data[k] for k in VISIT_FIELDS), visit_id)),
            *self._visit_statements(visit_id, data),
        ])
        return self.get_visit(visit_id)  # type: ignore[return-value]

    def delete_visit(self, visit_id: str) -> None:
        self._exec("DELETE FROM visits WHERE id=?", (visit_id,))

    def _medications(self, visit_ids: list[str]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {v: [] for v in visit_ids}
        if not visit_ids:
            return out
        marks = ",".join("?" * len(visit_ids))
        rows = self._exec(
            f"SELECT * FROM medications WHERE visit_id IN ({marks}) ORDER BY position", tuple(visit_ids)
        ).fetchall()
        for r in rows:
            m = {k: r[k] for k in ("id", *MED_FIELDS)}
            m["times"] = json.loads(m["times"])
            end = medication_end(m)
            m["end_date"] = end.isoformat() if end else ""
            out[r["visit_id"]].append(m)
        return out

    def get_visit(self, visit_id: str) -> dict | None:
        row = self._exec("SELECT * FROM visits WHERE id=?", (visit_id,)).fetchone()
        if not row:
            return None
        v = dict(row)
        v["medications"] = self._medications([visit_id])[visit_id]
        return v

    def list_visits(self, patient_id: str) -> list[dict]:
        """Các lần khám, mới nhất trước, kèm đơn thuốc."""
        rows = self._exec(
            "SELECT * FROM visits WHERE patient_id=? ORDER BY visit_date DESC, created_at DESC", (patient_id,)
        ).fetchall()
        visits = [dict(r) for r in rows]
        meds = self._medications([v["id"] for v in visits])
        for v in visits:
            v["medications"] = meds[v["id"]]
        return visits

    def care_items(self, day: date) -> tuple[list[dict], list[dict]]:
        """Cho bộ nhắc lịch: (thuốc đang dùng ngày ``day``, lần khám có tái khám từ ``day`` trở đi).

        Mỗi dòng kèm account_id, tên hồ sơ để gom nhắc nhở theo tài khoản.
        """
        rows = self._exec(
            "SELECT m.*, v.patient_id, p.name AS patient_name, p.account_id FROM medications m "
            "JOIN visits v ON v.id = m.visit_id JOIN patients p ON p.id = v.patient_id "
            "WHERE m.start_date <= ?",
            (day.isoformat(),),
        ).fetchall()
        meds = []
        for r in rows:
            m = dict(r)
            m["times"] = json.loads(m["times"])
            if m["times"] and medication_active(m, day):
                meds.append(m)
        visits = [dict(r) for r in self._exec(
            "SELECT v.*, p.name AS patient_name, p.account_id FROM visits v JOIN patients p ON p.id = v.patient_id "
            "WHERE v.followup_date >= ?",
            (day.isoformat(),),
        ).fetchall()]
        return meds, visits

    def use_ai_quota(self, account_id: str, day: str, limit: int) -> bool:
        """Tính thêm một lượt gọi AI; False nếu tài khoản đã dùng hết ``limit`` lượt trong ngày."""
        if limit <= 0:
            return True
        rows = self._exec(
            "INSERT INTO ai_usage(account_id, day, count) VALUES (?,?,1) "
            "ON CONFLICT(account_id, day) DO UPDATE SET count = count + 1 WHERE count < ? RETURNING count",
            (account_id, day, limit),
        ).fetchall()
        return bool(rows)

    def reminder_sent(self, key: str) -> bool:
        return self._exec("SELECT 1 FROM reminders_sent WHERE key=?", (key,)).fetchone() is not None

    def mark_reminders_sent(self, keys: list[str]) -> None:
        now = time.time()
        self._write_many([("INSERT OR IGNORE INTO reminders_sent(key, sent_at) VALUES (?,?)", (k, now)) for k in keys])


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
