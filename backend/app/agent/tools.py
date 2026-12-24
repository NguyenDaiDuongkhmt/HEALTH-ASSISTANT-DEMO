"""Các công cụ (tools) mà agent được phép gọi.

Mỗi tool gồm: tên, mô tả (để Claude biết khi nào dùng), JSON schema đầu vào, và hàm thực thi.
Đầu vào luôn được kiểm tra bằng Pydantic trước khi chạy: dữ liệu do mô hình sinh ra là
không tin cậy (có thể thiếu trường, sai kiểu khi stream bị cắt ngang).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from ..care import care_summary
from ..memory.store import PROFILE_KEYS, MemoryStore
from ..rag.store import KnowledgeStore
from ..rag.text import normalize, strip_accents
from .drug_db import DRUGS, find_drug

CATEGORIES = [
    "tim-mach", "noi-tiet", "ho-hap", "truyen-nhiem", "tieu-hoa", "dinh-duong",
    "so-cuu", "tam-than", "nhi-khoa", "san-phu-khoa", "co-xuong-khop", "thuoc", "loi-song", "da-lieu",
]


# ----------------------------------------------------------------- input models
class SearchInput(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    category: Literal[tuple(CATEGORIES)] | None = None  # type: ignore[valid-type]
    top_k: int = Field(default=5, ge=1, le=8)


class BMIInput(BaseModel):
    weight_kg: float = Field(gt=1, lt=400)
    height_cm: float = Field(gt=40, lt=260)


class EnergyInput(BaseModel):
    sex: Literal["nam", "nu"]
    age: int = Field(ge=15, le=100)
    weight_kg: float = Field(gt=25, lt=400)
    height_cm: float = Field(gt=120, lt=260)
    activity_level: Literal["it_van_dong", "nhe", "vua", "nhieu", "rat_nhieu"] = "nhe"


class SymptomInput(BaseModel):
    symptoms: list[str] = Field(min_length=1, max_length=20)
    age_years: float | None = Field(default=None, ge=0, le=120)
    duration_days: float | None = Field(default=None, ge=0, le=3650)
    temperature_c: float | None = Field(default=None, ge=30, le=45)
    pregnant: bool | None = None


class DrugInput(BaseModel):
    drug_name: str = Field(min_length=2, max_length=80)


class CareInput(BaseModel):
    pass


class ProfileInput(BaseModel):
    key: Literal[tuple(PROFILE_KEYS)]  # type: ignore[valid-type]
    value: str = Field(min_length=1, max_length=300)


# --------------------------------------------------------------- tool results
@dataclass
class ToolOutput:
    content: str | list[dict]  # nội dung trả cho Claude trong tool_result
    summary: str  # tóm tắt ngắn cho giao diện
    is_error: bool = False
    sources: list[dict] = field(default_factory=list)
    data: dict | None = None


# ------------------------------------------------------------- implementations
def bmi(weight_kg: float, height_cm: float) -> dict:
    """BMI = cân nặng (kg) / chiều cao (m)^2, phân loại theo ngưỡng cho người châu Á (WHO 2004 / IDI&WPRO)."""
    h = height_cm / 100
    value = round(weight_kg / (h * h), 1)
    if value < 18.5:
        cat = "Thiếu cân"
    elif value < 23:
        cat = "Bình thường"
    elif value < 25:
        cat = "Thừa cân (nguy cơ)"
    elif value < 30:
        cat = "Béo phì độ I"
    else:
        cat = "Béo phì độ II"
    lo, hi = round(18.5 * h * h, 1), round(22.9 * h * h, 1)
    return {
        "bmi": value,
        "phan_loai": cat,
        "chuan_ap_dung": "Ngưỡng BMI cho người trưởng thành châu Á (WHO/IDI & WPRO 2000)",
        "can_nang_khuyen_nghi_kg": [lo, hi],
        "luu_y": "BMI không áp dụng chính xác cho trẻ em/vị thành niên (dùng biểu đồ tăng trưởng theo tuổi), "
        "phụ nữ mang thai, vận động viên nhiều cơ bắp, người cao tuổi.",
    }


_ACTIVITY = {"it_van_dong": 1.2, "nhe": 1.375, "vua": 1.55, "nhieu": 1.725, "rat_nhieu": 1.9}


def energy(sex: str, age: int, weight_kg: float, height_cm: float, activity_level: str) -> dict:
    """Năng lượng nghỉ (BMR) theo công thức Mifflin-St Jeor, nhân hệ số vận động -> TDEE."""
    bmr = 10 * weight_kg + 6.25 * height_cm - 5 * age + (5 if sex == "nam" else -161)
    tdee = bmr * _ACTIVITY[activity_level]
    return {
        "bmr_kcal": round(bmr),
        "tdee_kcal": round(tdee),
        "giam_can_an_toan_kcal": round(max(tdee - 500, 1200 if sex == "nu" else 1500)),
        "cong_thuc": "Mifflin-St Jeor; hệ số vận động " + str(_ACTIVITY[activity_level]),
        "luu_y": "Ước tính trung bình, sai số cá nhân khoảng ±10%. Không áp dụng cho phụ nữ mang thai/cho con bú, "
        "người có bệnh lý chuyển hoá - cần tư vấn chuyên gia dinh dưỡng.",
    }


_RED_FLAGS: list[tuple[str, str]] = [
    (r"dau (that |tuc )?nguc", "Đau/tức ngực"),
    (r"kho tho|tho gap|ngat tho|tim tai", "Khó thở"),
    (r"meo mieng|liet|yeu nua nguoi|noi ngong|noi kho", "Dấu hiệu thần kinh khu trú (nghi đột quỵ)"),
    (r"co giat|bat tinh|ngat|lo mo|li bi|lu lan", "Rối loạn ý thức / co giật"),
    (r"non ra mau|ho ra mau|phan den|di ngoai ra mau|chay mau", "Xuất huyết"),
    (r"cung co|gay cung", "Cứng gáy"),
    (r"dau bung du doi|bung cung", "Đau bụng dữ dội"),
    (r"sung (moi|mat|hong|luoi)", "Sưng môi/mặt/họng (nghi phản vệ)"),
    (r"dau dau (du doi|nhu bua bo|dot ngot)", "Đau đầu dữ dội đột ngột"),
    (r"chay mau chan rang|chay mau cam|xuat huyet duoi da|cham do", "Dấu hiệu xuất huyết (cần loại trừ sốt xuất huyết nặng)"),
]
_SOON_FLAGS: list[tuple[str, str]] = [
    (r"sot", "Sốt"),
    (r"non (nhieu|lien tuc)|tieu chay (nhieu|nhieu lan)", "Mất nước do nôn/tiêu chảy"),
    (r"tieu buot|tieu rat|tieu ra mau", "Triệu chứng tiết niệu"),
    (r"sut can", "Sụt cân không rõ nguyên nhân"),
    (r"ho (keo dai|ra dom xanh)|ho lau", "Ho kéo dài"),
    (r"vang da|vang mat", "Vàng da"),
    (r"phat ban|noi man", "Phát ban"),
]


def assess_urgency(inp: SymptomInput) -> dict:
    """Phân loại mức độ khẩn cấp dựa trên luật (triage), KHÔNG chẩn đoán bệnh."""
    text = strip_accents(normalize(" ; ".join(inp.symptoms)))
    reasons: list[str] = []
    level = 0  # 0: theo dõi tại nhà, 1: khám trong 24-48h, 2: cấp cứu ngay

    for pat, label in _RED_FLAGS:
        if re.search(pat, text):
            reasons.append(label)
            level = 2
    t = inp.temperature_c
    age = inp.age_years
    if t is not None:
        if t >= 40:
            reasons.append(f"Sốt rất cao ({t}°C)")
            level = max(level, 2)
        elif t >= 38 and age is not None and age < 0.25:
            reasons.append("Trẻ dưới 3 tháng tuổi sốt từ 38°C")
            level = 2
        elif t >= 39:
            reasons.append(f"Sốt cao ({t}°C)")
            level = max(level, 1)
    if inp.pregnant and re.search(r"ra mau|dau bung|phu|nhuc dau|giam thai may|mo mat", text):
        reasons.append("Triệu chứng bất thường khi mang thai")
        level = 2
    if level < 2:
        for pat, label in _SOON_FLAGS:
            if re.search(pat, text):
                if label == "Sốt" and inp.duration_days is not None and inp.duration_days >= 3:
                    reasons.append("Sốt kéo dài từ 3 ngày")
                    level = max(level, 1)
                elif label != "Sốt":
                    reasons.append(label)
                    level = max(level, 1)
        if age is not None and (age < 1 or age >= 75) and re.search(r"sot|non|tieu chay|bo an|kho tho", text):
            reasons.append("Nhóm tuổi nguy cơ cao (dưới 1 tuổi hoặc từ 75 tuổi)")
            level = max(level, 1)
        if inp.duration_days is not None and inp.duration_days >= 14:
            reasons.append("Triệu chứng kéo dài trên 2 tuần")
            level = max(level, 1)

    labels = {
        2: ("cap_cuu", "Cần cấp cứu ngay: gọi 115 hoặc đến khoa cấp cứu gần nhất."),
        1: ("kham_som", "Nên đi khám bác sĩ sớm (trong vòng 24–48 giờ), sớm hơn nếu nặng lên."),
        0: ("theo_doi", "Có thể theo dõi và chăm sóc tại nhà; đi khám nếu triệu chứng nặng lên hoặc không đỡ."),
    }
    code, advice = labels[level]
    return {
        "muc_do": code,
        "khuyen_cao": advice,
        "ly_do": reasons or ["Không phát hiện dấu hiệu báo động trong mô tả"],
        "luu_y": "Đánh giá tự động dựa trên luật, chỉ để tham khảo, không thay thế khám trực tiếp.",
    }


def drug_info(name: str) -> dict | None:
    found = find_drug(name)
    if not found:
        return None
    key, info = found
    return {"thuoc": key, **{k: v for k, v in info.items() if k != "names"},
            "luu_y_chung": "Thông tin tham khảo. Đọc kỹ tờ hướng dẫn sử dụng và hỏi dược sĩ/bác sĩ, "
            "đặc biệt khi mang thai, cho con bú, có bệnh nền hoặc đang dùng thuốc khác."}


# ------------------------------------------------------------------ registry
# Công cụ lấy kiến thức từ dữ liệu soạn sẵn; bỏ hết khi KNOWLEDGE_BASE_ENABLED=false
KNOWLEDGE_BASE_TOOLS = ("search_health_knowledge", "lookup_drug_info")


class ToolRegistry:
    def __init__(self, knowledge: KnowledgeStore | None, memory: MemoryStore, user_id: str = "default", top_k: int = 5,
                 timezone: str = "Asia/Ho_Chi_Minh"):
        self.tz = ZoneInfo(timezone)
        self.knowledge = knowledge
        self.memory = memory
        self.user_id = user_id
        self.default_top_k = top_k
        self._handlers: dict[str, tuple[type[BaseModel], Callable[[Any, str], ToolOutput]]] = {
            "search_health_knowledge": (SearchInput, self._search),
            "calculate_bmi": (BMIInput, self._bmi),
            "estimate_daily_energy": (EnergyInput, self._energy),
            "assess_symptom_urgency": (SymptomInput, self._urgency),
            "lookup_drug_info": (DrugInput, self._drug),
            "save_user_profile": (ProfileInput, self._save_profile),
            "get_care_records": (CareInput, self._care),
        }
        if knowledge is None:
            for name in KNOWLEDGE_BASE_TOOLS:
                del self._handlers[name]

    # ---- definitions sent to Claude (thứ tự cố định để prompt cache ổn định)
    @staticmethod
    def definitions(knowledge_base: bool = True) -> list[dict]:
        def schema(model: type[BaseModel]) -> dict:
            s = model.model_json_schema()
            s.pop("title", None)
            for prop in s.get("properties", {}).values():
                prop.pop("title", None)
            s["additionalProperties"] = False
            return s

        tools = [
            {
                "name": "search_health_knowledge",
                "description": "Tìm kiếm trong cơ sở tri thức y khoa đã được kiểm duyệt (bệnh thường gặp, phòng bệnh, "
                "dinh dưỡng, sơ cứu, sức khoẻ tâm thần, nhi khoa, thai sản...). Dùng cho MỌI câu hỏi kiến thức "
                "sức khoẻ trước khi trả lời, để câu trả lời dựa trên tài liệu và có trích dẫn. Viết query "
                "tiếng Việt có dấu, ngắn gọn, chứa thuật ngữ chính; có thể gọi nhiều lần với các query khác "
                "nhau cho câu hỏi nhiều ý. category là tuỳ chọn để lọc theo chuyên mục.",
                "input_schema": schema(SearchInput),
            },
            {
                "name": "calculate_bmi",
                "description": "Tính chỉ số khối cơ thể (BMI) và phân loại theo ngưỡng cho người châu Á, kèm khoảng "
                "cân nặng khuyến nghị. Dùng khi người dùng cho biết cân nặng và chiều cao hoặc hỏi về BMI.",
                "input_schema": schema(BMIInput),
            },
            {
                "name": "estimate_daily_energy",
                "description": "Ước tính nhu cầu năng lượng mỗi ngày (BMR, TDEE theo Mifflin-St Jeor) cho người "
                "trưởng thành. Dùng khi người dùng hỏi nên ăn bao nhiêu calo, lên kế hoạch giảm/tăng cân. "
                "Chỉ gọi khi đã biết đủ giới tính, tuổi, cân nặng, chiều cao.",
                "input_schema": schema(EnergyInput),
            },
            {
                "name": "assess_symptom_urgency",
                "description": "Phân loại mức độ khẩn cấp của triệu chứng (cấp cứu / khám sớm / theo dõi tại nhà) "
                "bằng bộ luật dấu hiệu báo động. Dùng khi người dùng mô tả triệu chứng của chính họ hoặc người "
                "thân. Truyền triệu chứng dạng danh sách cụm từ tiếng Việt, kèm tuổi, số ngày, nhiệt độ nếu biết. "
                "Đây là công cụ phân loại, không phải chẩn đoán.",
                "input_schema": schema(SymptomInput),
            },
            {
                "name": "lookup_drug_info",
                "description": "Tra cứu thông tin thuốc thông dụng từ cơ sở dữ liệu có cấu trúc: nhóm thuốc, công "
                "dụng, lưu ý liều, cảnh báo, tương tác, thuốc kê đơn hay không. Dùng khi người dùng hỏi về "
                "một thuốc cụ thể. Chỉ có một số thuốc phổ biến; nếu không có, nói rõ và khuyên hỏi dược sĩ.",
                "input_schema": schema(DrugInput),
            },
            {
                "name": "save_user_profile",
                "description": "Ghi nhớ lâu dài một thông tin sức khoẻ mà người dùng TỰ NÓI RÕ về bản thân họ (tuổi, "
                "giới tính, cân nặng, chiều cao, bệnh nền, dị ứng, thuốc đang dùng, mang thai, lối sống) để cá "
                "nhân hoá các lần tư vấn sau. Không suy đoán, không lưu thông tin về người khác, không lưu "
                "khi người dùng chỉ hỏi chung chung. Mỗi lần gọi lưu một khoá; giá trị mới ghi đè giá trị cũ, "
                "vì vậy với danh sách (ví dụ nhiều bệnh nền) hãy ghi đầy đủ cả giá trị cũ còn đúng.",
                "input_schema": schema(ProfileInput),
            },
            {
                "name": "get_care_records",
                "description": "Đọc sổ khám bệnh của hồ sơ đang tư vấn: thuốc đang dùng theo đơn (tên, liều, giờ "
                "uống, ngày hết thuốc), lịch tái khám sắp tới và các lần khám gần đây (ngày, nơi khám, chẩn "
                "đoán, lời dặn). Dùng khi người dùng hỏi về lịch uống thuốc, lịch tái khám, lần khám trước, "
                "hoặc trước khi tư vấn thuốc/triệu chứng để kiểm tra thuốc đang dùng và tương tác thuốc.",
                "input_schema": schema(CareInput),
            },
        ]
        if not knowledge_base:
            tools = [t for t in tools if t["name"] not in KNOWLEDGE_BASE_TOOLS]
        for t in tools:
            # Tham số tool được stream ngay khi sinh ra; ta tự kiểm tra hợp lệ ở execute()
            t["eager_input_streaming"] = True
        return tools

    # ---- execution
    def execute(self, name: str, raw_input: Any, citation_offset: int = 0, user_id: str | None = None) -> ToolOutput:
        """user_id truyền theo từng lời gọi để nhiều người dùng chat song song không ghi nhầm hồ sơ."""
        entry = self._handlers.get(name)
        if entry is None:
            return ToolOutput(f"Không có công cụ tên {name}.", f"Công cụ không tồn tại: {name}", is_error=True)
        model, handler = entry
        try:
            args = model.model_validate(raw_input if isinstance(raw_input, dict) else json.loads(raw_input))
        except (ValidationError, ValueError, TypeError) as e:
            return ToolOutput(f"Tham số không hợp lệ: {e}", "Tham số không hợp lệ", is_error=True)
        try:
            out = handler(args, user_id or self.user_id)
        except Exception as e:  # lỗi công cụ được trả về cho mô hình để nó tự xử lý
            return ToolOutput(f"Công cụ gặp lỗi: {e}", "Công cụ gặp lỗi", is_error=True)
        for i, s in enumerate(out.sources):
            s["index"] = citation_offset + i
        return out

    def _search(self, a: SearchInput, user_id: str) -> ToolOutput:
        hits = self.knowledge.search(a.query, top_k=a.top_k or self.default_top_k, category=a.category)
        if not hits and a.category:  # lọc chuyên mục quá hẹp -> thử lại không lọc
            hits = self.knowledge.search(a.query, top_k=a.top_k or self.default_top_k)
        if not hits:
            return ToolOutput("Không tìm thấy tài liệu liên quan trong cơ sở tri thức.", "Không tìm thấy tài liệu")
        blocks, sources = [], []
        for h in hits:
            d = h.to_dict()
            blocks.append(
                {
                    "type": "search_result",
                    "source": f"kb://{d['doc_id']}#{d['chunk_id'][:8]}",
                    "title": f"{d['title']} — {d['section']}",
                    "content": [{"type": "text", "text": d["text"]}],
                    "citations": {"enabled": True},
                }
            )
            sources.append(d)
        return ToolOutput(blocks, f"Tìm thấy {len(hits)} đoạn tài liệu", sources=sources)

    def _bmi(self, a: BMIInput, user_id: str) -> ToolOutput:
        r = bmi(a.weight_kg, a.height_cm)
        return ToolOutput(json.dumps(r, ensure_ascii=False), f"BMI = {r['bmi']} ({r['phan_loai']})", data=r)

    def _energy(self, a: EnergyInput, user_id: str) -> ToolOutput:
        r = energy(a.sex, a.age, a.weight_kg, a.height_cm, a.activity_level)
        return ToolOutput(json.dumps(r, ensure_ascii=False), f"TDEE ≈ {r['tdee_kcal']} kcal/ngày", data=r)

    def _urgency(self, a: SymptomInput, user_id: str) -> ToolOutput:
        r = assess_urgency(a)
        names = {"cap_cuu": "CẤP CỨU", "kham_som": "Nên khám sớm", "theo_doi": "Theo dõi tại nhà"}
        return ToolOutput(json.dumps(r, ensure_ascii=False), f"Mức độ: {names[r['muc_do']]}", data=r)

    def _drug(self, a: DrugInput, user_id: str) -> ToolOutput:
        r = drug_info(a.drug_name)
        if r is None:
            available = ", ".join(DRUGS)
            return ToolOutput(
                f"Không có thuốc '{a.drug_name}' trong cơ sở dữ liệu. Các thuốc hiện có: {available}.",
                "Không có trong CSDL thuốc",
            )
        return ToolOutput(json.dumps(r, ensure_ascii=False), f"Thông tin thuốc: {r['thuoc']}", data=r)

    def _care(self, a: CareInput, user_id: str) -> ToolOutput:
        visits = self.memory.list_visits(user_id)
        if not visits:
            return ToolOutput("Sổ khám bệnh của hồ sơ này chưa có lần khám nào.", "Sổ khám bệnh trống")
        r = care_summary(visits, datetime.now(self.tz).date())
        return ToolOutput(json.dumps(r, ensure_ascii=False),
                          f"Đọc sổ khám bệnh: {len(r['thuoc_dang_dung'])} thuốc đang dùng", data=r)

    def _save_profile(self, a: ProfileInput, user_id: str) -> ToolOutput:
        self.memory.set_profile_fact(a.key, a.value, user_id)
        label = PROFILE_KEYS[a.key]
        return ToolOutput(f"Đã lưu vào hồ sơ: {label} = {a.value}", f"Đã ghi nhớ: {label}", data={a.key: a.value})
