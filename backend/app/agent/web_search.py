"""Tra cứu web trực tiếp, chỉ trong các trang y tế được chọn trước.

Dùng công cụ web_search chạy phía máy chủ Claude: không cần khoá API riêng, không phải tự tải
tài liệu lên, và mỗi ý lấy từ web đều kèm trích dẫn tới trang gốc. Mặc định đây là nguồn kiến thức
duy nhất; nếu bật kho tài liệu nội bộ thì kho được tra trước, web bổ sung (xem prompts.system_prompt).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

TOOL_NAME = "web_search"

ERROR_MESSAGES = {
    "max_uses_exceeded": "Đã hết số lần tra web cho câu hỏi này",
    "too_many_requests": "Tra web đang quá tải",
}


def tool_definition(domains: list[str], max_uses: int) -> dict:
    return {
        "type": "web_search_20260318",
        "name": TOOL_NAME,
        "max_uses": max_uses,
        "allowed_domains": domains,
        # Gọi trực tiếp (không lọc kết quả bằng code) để trích dẫn trỏ thẳng về trang gốc
        "allowed_callers": ["direct"],
    }


def parse_domains(text: str) -> list[str]:
    """Đọc danh sách tên miền cách nhau bằng dấu phẩy, bỏ https:// và dấu / thừa."""
    out: list[str] = []
    for part in text.split(","):
        d = part.strip().lower().removeprefix("https://").removeprefix("http://").rstrip("/")
        if d and d not in out:
            out.append(d)
    return out


def site_name(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def citation_source(citation: Any) -> dict | None:
    """Trích dẫn web -> thông tin nguồn cho giao diện. Chỉ nhận liên kết http(s)."""
    url = getattr(citation, "url", "") or ""
    if urlparse(url).scheme not in ("http", "https"):
        return None
    site = site_name(url)
    return {
        "doc_id": "",
        "title": getattr(citation, "title", None) or site,
        "section": site,
        "text": getattr(citation, "cited_text", "") or "",
        "source": site,
        "score": 0.0,
        "url": url,
    }


def result_summary(content: Any) -> tuple[str, bool]:
    """Tóm tắt khối web_search_tool_result cho giao diện: (mô tả, có lỗi không)."""
    if not isinstance(content, list):  # lỗi trả về một object thay vì danh sách
        code = getattr(content, "error_code", "")
        return ERROR_MESSAGES.get(code, "Không tra được web lúc này"), True
    if not content:
        return "Không tìm thấy trang phù hợp", False
    sites = list(dict.fromkeys(site_name(r.url) for r in content))
    return f"Tìm thấy {len(content)} trang: {', '.join(sites[:4])}{'…' if len(sites) > 4 else ''}", False


def drop_unfinished(messages: list[dict]) -> None:
    """Bỏ lệnh tra web chưa có kết quả khi lượt hỏi kết thúc giữa chừng (hết độ dài, hết số bước).

    API từ chối lịch sử còn lệnh dở dang, nên nếu lưu lại thì cả cuộc trò chuyện sẽ hỏng.
    """
    done = {
        b.get("tool_use_id")
        for m in messages if isinstance(m["content"], list)
        for b in m["content"] if b.get("type") == "web_search_tool_result"
    }
    for m in messages:
        if m["role"] != "assistant" or not isinstance(m["content"], list):
            continue
        kept = [b for b in m["content"] if b.get("type") != "server_tool_use" or b.get("id") in done]
        if len(kept) != len(m["content"]):
            m["content"] = kept or [{"type": "text", "text": "(...)"}]
