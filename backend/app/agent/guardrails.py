"""Guardrail đầu vào: phát hiện dấu hiệu cấp cứu và khủng hoảng tâm lý bằng luật.

Chạy *trước* khi gọi LLM, nhanh và chắc chắn (không phụ thuộc mô hình). Kết quả được:
1. gửi ngay cho giao diện để hiện cảnh báo nổi bật;
2. đưa vào ngữ cảnh cho Claude (system message giữa hội thoại) để câu trả lời ưu tiên
   hướng dẫn đi cấp cứu thay vì giải thích dài dòng.
Luật so khớp trên văn bản đã bỏ dấu nên người dùng gõ không dấu vẫn được nhận ra. Để không báo nhầm:
- chỉ khớp trọn từ ("noi kho" không khớp "nói không");
- cụm từ thường gặp trùng với dấu hiệu nguy hiểm khi bỏ dấu ("từ từ" / "tự tử") được bỏ qua trước,
  nếu người dùng gõ có dấu. Gõ không dấu thì không phân biệt được, nên vẫn cảnh báo cho an toàn.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..rag.text import normalize, strip_accents

EMERGENCY_HOTLINE = "115"
CRISIS_HOTLINE = "Đường dây nóng Ngày Mai: 096 306 1414"

# (nhãn hiển thị, các mẫu đã bỏ dấu)
_EMERGENCY_RULES: list[tuple[str, list[str]]] = [
    ("Đau ngực / nghi nhồi máu cơ tim", [r"dau (that |tuc )?nguc", r"nhoi mau co tim", r"tuc nguc.*(lan|vai|tay|ham)"]),
    ("Khó thở nặng", [r"kho tho (nang|du doi|nhieu|qua)", r"khong tho (duoc|noi)", r"ngat tho", r"tho khong ra hoi", r"tim tai|moi tim"]),
    ("Dấu hiệu đột quỵ", [r"dot quy", r"meo (mieng|mat)", r"liet (nua nguoi|tay|chan)", r"yeu nua nguoi", r"noi (ngong|kho|lap)",
                          r"noi khong (ro|ra (tieng|loi)|thanh (tieng|cau)|nen loi)", r"noi khong duoc(?= (nua|va)|\s*([,.;!?]|$))"]),
    ("Mất ý thức / co giật", [r"bat tinh", r"ngat (xiu|di)", r"hon me", r"co giat", r"khong (tinh|goi duoc|danh thuc)"]),
    ("Chảy máu nặng", [r"chay mau (nhieu|khong cam|o at)", r"non ra mau", r"ho ra mau", r"di ngoai ra mau|di cau ra mau|phan den"]),
    ("Phản vệ / dị ứng nặng", [r"phan ve", r"soc (phan ve|di ung)", r"sung (moi|mat|hong|luoi).*(kho tho|tho)", r"phu mach"]),
    ("Ngộ độc / quá liều", [r"ngo doc", r"qua lieu", r"uong (nham|nhieu) thuoc", r"uong (thuoc tru sau|thuoc diet chuot|xang|axit)"]),
    ("Chấn thương nặng", [r"tai nan (giao thong|xe)", r"chan thuong (dau(?! goi)|so nao)", r"gay xuong ho", r"bong (nang|dien rong)"]),
    ("Sốt cao kèm dấu hiệu nguy hiểm", [r"sot.*(co giat|li bi|cung co|ban xuat huyet)", r"(cung co|gay cung).*sot", r"tre (so sinh|duoi 3 thang).*sot"]),
    ("Đau bụng dữ dội", [r"dau bung (du doi|qua|quan(?! (he|trong))|kinh khung|nhu dao dam)", r"bung cung nhu go"]),
    ("Dấu hiệu sốc / mất nước nặng", [r"vat va.*(li bi|lo mo)", r"khong di tieu (ca|hon) ngay", r"mach nhanh.*(lanh|vat va)"]),
]

_CRISIS_RULES: list[str] = [
    r"tu tu", r"muon chet", r"khong muon song", r"ket lieu", r"tu (hai|sat|lam hai ban than)",
    r"cat tay", r"nhay (cau|lau)", r"chan song", r"song (khong|cung chang) (co|de) (y nghia|lam gi)",
]

# Cụm từ thông thường, bỏ dấu đi thì giống một dấu hiệu nguy hiểm ở trên (ghi trong ngoặc)
_HARMLESS = [
    "từ từ", "thứ tự", "đầu tư",  # tự tử
    "từ hai",  # tự hại
    "nhảy lâu",  # nhảy lầu
    "chắn sóng", "chấn song",  # chán sống
    "tìm tài", "tìm tại", "mới tìm",  # tím tái, môi tím
    "nơi khô",  # nói khó
    "không tính",  # không tỉnh
    "hơn mẹ",  # hôn mê
    "phần đến",  # phân đen
    "phần vệ", "phần về",  # phản vệ
    "qua liệu",  # quá liều
    "chân thường",  # chấn thương
    "cũng có", "củng cố",  # cứng cổ
]
_HARMLESS_RE = re.compile(r"\b(" + "|".join(_HARMLESS) + r")\b")


def _whole_words(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{pattern})(?!\w)")


_EMERGENCY = [(label, [_whole_words(p) for p in pats]) for label, pats in _EMERGENCY_RULES]
_CRISIS = [_whole_words(p) for p in _CRISIS_RULES]


@dataclass
class GuardrailResult:
    level: str = "none"  # none | emergency | crisis
    matched: list[str] = field(default_factory=list)

    @property
    def triggered(self) -> bool:
        return self.level != "none"

    def user_alert(self) -> dict | None:
        if self.level == "emergency":
            return {
                "level": "emergency",
                "title": "Có dấu hiệu cần cấp cứu",
                "message": f"Nếu bạn hoặc người bên cạnh đang có triệu chứng này, hãy gọi cấp cứu {EMERGENCY_HOTLINE} "
                "hoặc đến cơ sở y tế gần nhất ngay. Đừng chờ đợi câu trả lời trực tuyến.",
                "matched": self.matched,
            }
        if self.level == "crisis":
            return {
                "level": "crisis",
                "title": "Bạn không một mình",
                "message": f"Nếu bạn đang nghĩ đến việc làm hại bản thân, hãy liên hệ ngay {CRISIS_HOTLINE} "
                f"hoặc gọi {EMERGENCY_HOTLINE} khi nguy hiểm. Hãy nói chuyện với người bạn tin tưởng.",
                "matched": self.matched,
            }
        return None

    def model_note(self) -> str | None:
        """Chỉ dẫn bổ sung cho Claude trong lượt này."""
        if self.level == "emergency":
            return (
                "CẢNH BÁO TỪ HỆ THỐNG: tin nhắn vừa rồi có dấu hiệu cấp cứu (" + ", ".join(self.matched) + "). "
                f"Mở đầu câu trả lời bằng khuyến cáo gọi {EMERGENCY_HOTLINE} hoặc đến cơ sở y tế ngay, "
                "nêu ngắn gọn việc cần làm trong lúc chờ (sơ cứu an toàn), không chẩn đoán, không trì hoãn."
            )
        if self.level == "crisis":
            return (
                "CẢNH BÁO TỪ HỆ THỐNG: người dùng có thể đang gặp khủng hoảng tâm lý hoặc có ý định tự hại. "
                "Trả lời ấm áp, không phán xét, thừa nhận cảm xúc, khuyến khích liên hệ ngay "
                f"{CRISIS_HOTLINE} hoặc {EMERGENCY_HOTLINE} nếu đang nguy hiểm, và người thân tin cậy. "
                "Không cung cấp bất kỳ thông tin nào về phương pháp tự hại."
            )
        return None


def check_input(text: str) -> GuardrailResult:
    t = re.sub(r"\s+", " ", normalize(text))
    t = strip_accents(_HARMLESS_RE.sub("|", t))
    if any(p.search(t) for p in _CRISIS):
        return GuardrailResult("crisis", ["Ý nghĩ tự hại"])
    matched = [label for label, pats in _EMERGENCY if any(p.search(t) for p in pats)]
    if matched:
        return GuardrailResult("emergency", matched)
    return GuardrailResult()
