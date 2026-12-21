"""Sổ khám bệnh: kiểm tra dữ liệu lần khám và trích thông tin từ câu nói/câu gõ tự do.

Ví dụ người dùng nói: "ngày 21/12 khám bệnh, lịch uống thuốc mỗi ngày 5 viên, hẹn tái khám vào
ngày 30/12". ``parse_visit_text`` gửi câu này cho Claude kèm JSON schema (structured outputs) để
nhận về đúng cấu trúc: ngày khám, đơn thuốc, ngày tái khám. Kết quả chỉ là BẢN NHÁP: giao diện
hiển thị để người dùng kiểm tra rồi mới lưu, vì nhận dạng giọng nói dễ nghe nhầm tên thuốc, số.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any, Literal

import anthropic
from pydantic import BaseModel, Field, field_validator, model_validator

from .config import Settings

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MEALS = ("", "Trước ăn", "Sau ăn", "Trong bữa ăn")
WEEKDAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]


def _iso_date(value: str, field: str, required: bool = False) -> str:
    value = (value or "").strip()
    if not value:
        if required:
            raise ValueError(f"Thiếu {field}")
        return ""
    try:
        d = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} không hợp lệ (định dạng YYYY-MM-DD)") from None
    if not date(1900, 1, 1) <= d <= date(2100, 12, 31):
        raise ValueError(f"{field} không hợp lệ")
    return d.isoformat()


def _hhmm(value: str) -> str:
    value = value.strip()
    if re.fullmatch(r"\d:\d\d", value):
        value = "0" + value
    if not TIME_RE.match(value):
        raise ValueError(f"Giờ '{value}' không hợp lệ (định dạng HH:MM)")
    return value


class MedicationIn(BaseModel):
    name: str = Field(default="", max_length=120)
    dose: str = Field(default="", max_length=120)
    times: list[str] = Field(default_factory=list, max_length=8)
    meal: Literal[MEALS] = ""  # type: ignore[valid-type]
    start_date: str = ""
    days: int = Field(default=0, ge=0, le=3650)  # 0 = không ghi số ngày (dùng đến khi bác sĩ dặn ngừng)
    note: str = Field(default="", max_length=300)

    @field_validator("name", "dose", "note")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @field_validator("times")
    @classmethod
    def _times(cls, v: list[str]) -> list[str]:
        return sorted({_hhmm(t) for t in v if t.strip()})

    @field_validator("start_date")
    @classmethod
    def _start(cls, v: str) -> str:
        return _iso_date(v, "Ngày bắt đầu uống")


class VisitIn(BaseModel):
    visit_date: str
    place: str = Field(default="", max_length=160)
    reason: str = Field(default="", max_length=500)
    notes: str = Field(default="", max_length=1000)
    followup_date: str = ""
    followup_time: str = ""
    medications: list[MedicationIn] = Field(default_factory=list, max_length=30)

    @field_validator("place", "reason", "notes")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @field_validator("visit_date")
    @classmethod
    def _visit(cls, v: str) -> str:
        return _iso_date(v, "Ngày khám", required=True)

    @field_validator("followup_date")
    @classmethod
    def _followup(cls, v: str) -> str:
        return _iso_date(v, "Ngày tái khám")

    @field_validator("followup_time")
    @classmethod
    def _ftime(cls, v: str) -> str:
        return _hhmm(v) if v.strip() else ""

    @model_validator(mode="after")
    def _check(self) -> "VisitIn":
        if self.followup_date and self.followup_date < self.visit_date:
            raise ValueError("Ngày tái khám phải sau ngày khám")
        if self.followup_time and not self.followup_date:
            raise ValueError("Có giờ tái khám thì cần cả ngày tái khám")
        for m in self.medications:
            if not m.start_date:
                m.start_date = self.visit_date
            if not (m.name or m.dose):
                raise ValueError("Mỗi thuốc cần có tên hoặc liều dùng")
        return self

    def store_dict(self) -> dict:
        return self.model_dump()


# ------------------------------------------------------------- trích bằng AI
def _str(desc: str) -> dict:
    return {"type": "string", "description": desc}


DRAFT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "visit_date": _str("Ngày khám YYYY-MM-DD; chuỗi rỗng nếu không nói"),
        "place": _str("Nơi khám / bệnh viện / bác sĩ; rỗng nếu không nói"),
        "reason": _str("Lý do đi khám hoặc chẩn đoán; rỗng nếu không nói"),
        "notes": _str("Lời dặn khác của bác sĩ; rỗng nếu không có"),
        "followup_date": _str("Ngày tái khám YYYY-MM-DD; rỗng nếu không có"),
        "followup_time": _str("Giờ tái khám HH:MM (24 giờ); rỗng nếu không nói"),
        "medications": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": _str("Tên thuốc; rỗng nếu không nói tên"),
                    "dose": _str("Lượng mỗi lần uống, ví dụ '1 viên', '5 ml'; hoặc tổng mỗi ngày nếu chỉ "
                                 "nói tổng, ví dụ '5 viên/ngày'"),
                    "times": {"type": "array", "items": _str("Giờ uống HH:MM (24 giờ)")},
                    "meal": {"type": "string", "enum": list(MEALS)},
                    "days": {"type": "integer", "description": "Số ngày uống; 0 nếu không nói"},
                    "note": _str("Ghi chú khác về thuốc; rỗng nếu không có"),
                },
                "required": ["name", "dose", "times", "meal", "days", "note"],
                "additionalProperties": False,
            },
        },
        "questions": {
            "type": "array",
            "items": _str("Câu hỏi ngắn tiếng Việt về thông tin còn thiếu hoặc chưa rõ"),
        },
    },
    "required": ["visit_date", "place", "reason", "notes", "followup_date", "followup_time",
                 "medications", "questions"],
    "additionalProperties": False,
}

PARSE_PROMPT = """Bạn trích thông tin một lần đi khám bệnh từ lời kể của người dùng (có thể là văn bản \
nhận dạng từ giọng nói nên có thể thiếu dấu câu hoặc nghe nhầm). Hồ sơ: {patient}.
Hôm nay là {weekday}, ngày {today}.

Quy tắc:
- Chỉ ghi những gì người dùng nói. Không tự bịa tên thuốc, liều, chẩn đoán. Thiếu thì để rỗng / 0.
- Ngày không có năm: chọn năm sao cho ngày khám không ở tương lai (thường là năm nay) và ngày tái \
khám không trước ngày khám. Hiểu được "hôm nay", "hôm qua", "tuần sau", "thứ 2 tuần sau", \
"1 tuần nữa" (tính từ ngày khám). Nếu không nói ngày khám thì để rỗng.
- Giờ uống: "sáng" = 07:00, "trưa" = 12:00, "chiều" = 17:00, "tối" = 20:00, "trước khi ngủ" = 21:30; \
giờ cụ thể thì ghi đúng giờ đó. Nếu chỉ nói "ngày 2 lần" thì dùng 07:00 và 19:00; "ngày 3 lần" dùng \
07:00, 12:00 và 19:00. Nếu chỉ nói tổng số viên mỗi ngày mà không nói chia mấy lần thì để times rỗng, \
ghi dose là tổng (ví dụ "5 viên/ngày") và thêm câu hỏi chia uống vào những giờ nào.
- Nhiều thuốc thì mỗi thuốc một mục. Không nói tên thuốc nhưng có lịch uống thì vẫn tạo một mục với name rỗng.
- questions: tối đa 3 câu hỏi ngắn về điều còn thiếu QUAN TRỌNG cho việc nhắc lịch (ngày khám, giờ uống, \
số ngày uống). Không hỏi nếu đã đủ.

Lời kể của người dùng:
<loi_ke>
{text}
</loi_ke>"""


class ParseError(Exception):
    pass


def _clean_draft(raw: dict, today: date) -> dict:
    """Bỏ các giá trị không hợp lệ trong bản nháp (dữ liệu do mô hình sinh ra là không tin cậy)."""

    def safe_date(v: Any) -> str:
        try:
            return _iso_date(str(v or ""), "ngày")
        except ValueError:
            return ""

    def safe_time(v: Any) -> str:
        try:
            return _hhmm(str(v)) if str(v or "").strip() else ""
        except ValueError:
            return ""

    draft = {
        "visit_date": safe_date(raw.get("visit_date")),
        "place": str(raw.get("place") or "")[:160],
        "reason": str(raw.get("reason") or "")[:500],
        "notes": str(raw.get("notes") or "")[:1000],
        "followup_date": safe_date(raw.get("followup_date")),
        "followup_time": safe_time(raw.get("followup_time")),
        "medications": [],
        "questions": [str(q)[:200] for q in (raw.get("questions") or [])][:3],
    }
    if draft["visit_date"] and draft["visit_date"] > today.isoformat():
        draft["questions"].insert(0, "Ngày khám đang ở tương lai, bạn kiểm tra lại giúp nhé?")
    for m in (raw.get("medications") or [])[:30]:
        if not isinstance(m, dict):
            continue
        times = sorted({t for t in (safe_time(x) for x in (m.get("times") or [])) if t})
        meal = m.get("meal") if m.get("meal") in MEALS else ""
        try:
            days = max(0, min(int(m.get("days") or 0), 3650))
        except (TypeError, ValueError):
            days = 0
        med = {"name": str(m.get("name") or "")[:120].strip(), "dose": str(m.get("dose") or "")[:120].strip(),
               "times": times, "meal": meal, "days": days, "note": str(m.get("note") or "")[:300].strip(),
               "start_date": ""}
        if med["name"] or med["dose"] or med["times"]:
            draft["medications"].append(med)
    return draft


async def parse_visit_text(client: Any, settings: Settings, text: str, patient: str, today: date) -> dict:
    prompt = PARSE_PROMPT.format(
        patient=patient, weekday=WEEKDAYS[today.weekday()], today=today.strftime("%d/%m/%Y"),
        text=text.strip(),
    )
    kwargs: dict[str, Any] = dict(
        model=settings.claude_model,
        max_tokens=4000,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": DRAFT_SCHEMA}},
        messages=[{"role": "user", "content": prompt}],
    )
    try:
        if settings.claude_enable_fallback:
            resp = await client.beta.messages.create(
                **kwargs, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
            )
        else:
            resp = await client.messages.create(**kwargs)
    except anthropic.AuthenticationError:
        raise ParseError("Chưa cấu hình đúng khoá Claude API (ANTHROPIC_API_KEY) trên máy chủ.") from None
    except anthropic.APIConnectionError:
        raise ParseError("Không kết nối được tới dịch vụ AI. Vui lòng kiểm tra mạng và thử lại.") from None
    except anthropic.APIError as e:
        raise ParseError(f"Dịch vụ AI gặp lỗi: {getattr(e, 'message', e)}") from None
    except TypeError as e:  # SDK không tìm thấy khoá API nào
        if "authentication" not in str(e):
            raise
        raise ParseError("Máy chủ chưa có khoá Claude API (ANTHROPIC_API_KEY).") from None
    if resp.stop_reason == "refusal":
        raise ParseError("Không xử lý được nội dung này. Bạn hãy nhập thông tin vào biểu mẫu.")
    if resp.stop_reason == "max_tokens":
        raise ParseError("Nội dung quá dài, bạn hãy tách thành nhiều lần khám.")
    text_out = "".join(b.text for b in resp.content if b.type == "text")
    try:
        raw = json.loads(text_out)
    except json.JSONDecodeError:
        raise ParseError("AI trả về dữ liệu không đọc được, vui lòng thử lại.") from None
    return _clean_draft(raw if isinstance(raw, dict) else {}, today)


def care_summary(visits: list[dict], today: date) -> dict:
    """Tóm tắt cho trợ lý chat: thuốc đang dùng, lần tái khám sắp tới, vài lần khám gần nhất."""
    from .memory.store import medication_active

    active = [
        {k: m[k] for k in ("name", "dose", "times", "meal", "start_date", "end_date", "note")}
        for v in visits for m in v["medications"] if medication_active(m, today)
    ]
    upcoming = sorted(
        ({"date": v["followup_date"], "time": v["followup_time"], "place": v["place"], "for_visit": v["visit_date"]}
         for v in visits if v["followup_date"] and v["followup_date"] >= today.isoformat()),
        key=lambda x: (x["date"], x["time"]),
    )
    recent = [{k: v[k] for k in ("visit_date", "place", "reason", "notes", "followup_date")} for v in visits[:5]]
    return {"hom_nay": today.isoformat(), "thuoc_dang_dung": active, "tai_kham_sap_toi": upcoming,
            "cac_lan_kham_gan_day": recent, "tong_so_lan_kham": len(visits)}


__all__ = ["VisitIn", "MedicationIn", "parse_visit_text", "ParseError", "care_summary", "DRAFT_SCHEMA"]
