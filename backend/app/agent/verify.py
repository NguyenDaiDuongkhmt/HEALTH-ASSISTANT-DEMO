"""Tự kiểm tra câu trả lời (Reflection): đối chiếu từng ý với các đoạn tài liệu trợ lý đã đọc.

Chỉ kiểm tra câu trả lời có khớp với tài liệu hay không, không khẳng định ý đó đúng về y khoa.
Bước này gặp lỗi thì trả về None và người dùng vẫn nhận câu trả lời ban đầu.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

import anthropic

from ..config import Settings
from .prompts import CHECK_PROMPT, CHECK_SYSTEM, REVISE_NOTE

log = logging.getLogger(__name__)

SOURCE_TOOLS = {"search_health_knowledge", "lookup_drug_info", "web_search"}
MAX_PASSAGES = 20  # đủ cho vài lần tra; nhiều hơn chỉ làm bước kiểm tra chậm và tốn thêm
TIMEOUT_SECONDS = 60

SUPPORTED, OUTSIDE, NOT_FOUND, CONTRADICTED = "supported", "stated_outside", "not_found", "contradicted"
CHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "passage": {"type": "integer"},
                    "verdict": {"type": "string", "enum": [SUPPORTED, OUTSIDE, NOT_FOUND, CONTRADICTED]},
                    "reason": {"type": "string"},
                },
                "required": ["claim", "passage", "verdict", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["claims"],
    "additionalProperties": False,
}


def passages_of(events: list[dict], sources: list[dict]) -> list[dict]:
    """Những gì trợ lý đọc được trước khi trả lời: đoạn trong kho, kết quả công cụ, đoạn web đã trích dẫn."""
    found: list[dict] = []

    def add(title: str, text: str) -> None:
        if text.strip() and all(p["text"] != text for p in found):
            found.append({"title": title, "text": text})

    for m in events:
        if m["role"] != "user" or not isinstance(m["content"], list):
            continue
        for block in m["content"]:
            if block.get("type") != "tool_result" or block.get("is_error"):
                continue
            if isinstance(block["content"], str):
                add("Kết quả công cụ", block["content"])
                continue
            for r in block["content"]:
                if r.get("type") == "search_result":
                    add(r["title"], "\n".join(c["text"] for c in r["content"]))
                else:
                    add("Kết quả công cụ", r.get("text", ""))
    for s in sources:
        if s["uri"].startswith("http"):
            add(s["title"] or s["uri"], s["text"])
    return found


def _mark_web(answer: str, sources: list[dict]) -> str:
    """Bỏ số trích dẫn của kho để mô hình phải tự đối chiếu; ý lấy từ web thì ghi [web].

    Với trang web, API chỉ trả về đoạn trích ngắn nên không đủ để đối chiếu lại từng ý.
    """

    def swap(m: re.Match) -> str:
        n = int(m[1])
        return "[web]" if 1 <= n <= len(sources) and sources[n - 1]["uri"].startswith("http") else ""

    return re.sub(r"\[(\d{1,2})\]", swap, answer)


async def check_answer(
    client: Any, settings: Settings, question: str, answer: str, sources: list[dict], passages: list[dict], usage: Any
) -> list[dict] | None:
    """Danh sách các ý trong câu trả lời kèm kết luận; None nếu không kiểm tra được."""
    passages = passages[-MAX_PASSAGES:]
    marked = _mark_web(answer, sources)
    prompt = CHECK_PROMPT.format(
        question=question, answer=marked,
        passages="\n\n".join(f"[Đoạn {i}] {p['title']}\n{p['text']}" for i, p in enumerate(passages, 1)),
    )
    kwargs: dict[str, Any] = dict(
        model=settings.answer_check_model or settings.claude_model,
        max_tokens=8000,
        system=CHECK_SYSTEM,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": CHECK_SCHEMA}},
        messages=[{"role": "user", "content": prompt}],
    )
    api = client.messages
    if settings.claude_enable_fallback:
        api = client.beta.messages
        kwargs |= {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    try:
        resp = await asyncio.wait_for(api.create(**kwargs), TIMEOUT_SECONDS)
        usage.add(resp.usage)
        if resp.stop_reason != "end_turn":
            raise ValueError(f"stop_reason = {resp.stop_reason}")
        raw = json.loads("".join(b.text for b in resp.content if b.type == "text"))["claims"]
        claims = []
        for c in raw:
            n, verdict = c["passage"], c["verdict"]
            found = 1 <= n <= len(passages)
            if verdict == SUPPORTED and not found and "[web]" not in marked:
                verdict = NOT_FOUND  # nói có căn cứ mà không chỉ ra được đoạn nào
            claims.append({"claim": c["claim"].replace("[web]", "").strip(), "verdict": verdict, "reason": c["reason"],
                           "source": passages[n - 1]["title"] if found else ""})
        return claims
    except (anthropic.APIError, TimeoutError, ValueError, KeyError, TypeError) as e:
        log.warning("Không kiểm tra lại được câu trả lời: %s", e)
        return None


def problems_in(claims: list[dict]) -> list[dict]:
    return [c for c in claims if c["verdict"] in (NOT_FOUND, CONTRADICTED)]


def revise_note(problems: list[dict]) -> str:
    lines = [
        f"- {'TRÁI TÀI LIỆU' if p['verdict'] == CONTRADICTED else 'KHÔNG THẤY TRONG TÀI LIỆU'}: {p['claim']}"
        + (f" (lý do: {p['reason']})" if p["reason"] else "")
        for p in problems
    ]
    return REVISE_NOTE.format(count=len(problems), problems="\n".join(lines))
