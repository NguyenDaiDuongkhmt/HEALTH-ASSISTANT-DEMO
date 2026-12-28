"""Bộ điều phối agent - vòng lặp mỗi lượt hỏi (per-turn cycle):

    Fetch   : nạp lịch sử phiên (bộ nhớ ngắn hạn) + hồ sơ sức khoẻ (bộ nhớ dài hạn)
    Prepare : guardrail đầu vào, ghép message mới (chỉ THÊM vào cuối, không sửa lịch sử)
    Invoke  : gọi Claude (streaming) -> nếu Claude gọi tool thì thực thi rồi gọi tiếp (ReAct loop)
    Reflect : đối chiếu câu trả lời với tài liệu đã tra, có ý không có căn cứ thì viết lại một lần
    Upload  : lưu message mới vào phiên, lưu lịch sử hiển thị, kiểm tra ngưỡng tóm tắt

Thiết kế ngữ cảnh (context engineering):
- System prompt + danh sách tool cố định -> đặt cache_control để tái sử dụng prompt cache.
- Lịch sử append-only: các khối "thinking" của Claude gắn với tiền tố hội thoại, sửa lịch sử cũ
  sẽ làm chúng mất hiệu lực và làm trượt cache.
- Thông tin động (hồ sơ người dùng, cảnh báo guardrail) được thêm dưới dạng message vai trò
  "system" ngay sau câu hỏi của người dùng, thay vì sửa system prompt.
- Khi ngữ cảnh quá dài: tóm tắt toàn bộ thành một đoạn và bắt đầu ngữ cảnh mới từ bản tóm tắt.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import anthropic

from ..config import Settings
from ..memory.store import MemoryStore, format_profile
from . import verify, web_search
from .guardrails import check_input
from .prompts import COMPACTION_PROMPT, PROFILE_NOTE_TEMPLATE, SUMMARY_INTRO, system_prompt
from .tools import ToolRegistry

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_REVISE_STEPS = 3  # số vòng gọi tool tối đa khi viết lại câu trả lời


class AgentError(Exception):
    """Lỗi trong vòng lặp agent, thông điệp hiển thị được cho người dùng."""


def _dump_content(content: list[Any]) -> list[dict]:
    """Chuyển các khối nội dung trả về thành dict JSON để lưu và gửi lại nguyên vẹn."""
    out = []
    for b in content:
        if isinstance(b, dict):
            out.append(b)
        else:
            block = b.model_dump(mode="json", exclude_none=True, by_alias=True)
            for c in block.get("citations") or []:
                if c.get("type") == "web_search_result_location":
                    c.setdefault("title", None)  # API bắt buộc có trường này, kể cả khi trang không có tiêu đề
            out.append(block)
    return out


def _strip_thinking(messages: list[dict]) -> list[dict]:
    """Phương án khôi phục một lần: bỏ các khối thinking nếu API báo chúng không còn hợp lệ."""
    cleaned = []
    for m in messages:
        if m["role"] == "assistant" and isinstance(m["content"], list):
            blocks = [b for b in m["content"] if b.get("type") not in ("thinking", "redacted_thinking")]
            cleaned.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "(...)"}]})
        else:
            cleaned.append(m)
    return cleaned


@dataclass
class TurnUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    last_context_tokens: int = 0
    api_calls: int = 0
    web_searches: int = 0

    def add(self, usage: Any) -> None:
        self.api_calls += 1
        g = lambda k: getattr(usage, k, 0) or 0  # noqa: E731
        self.input_tokens += g("input_tokens")
        self.output_tokens += g("output_tokens")
        self.cache_read_input_tokens += g("cache_read_input_tokens")
        self.cache_creation_input_tokens += g("cache_creation_input_tokens")
        self.web_searches += getattr(getattr(usage, "server_tool_use", None), "web_search_requests", 0) or 0
        self.last_context_tokens = g("input_tokens") + g("cache_read_input_tokens") + g("cache_creation_input_tokens")


@dataclass
class TurnState:
    answer_parts: list[str] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)  # nguồn đã được trích dẫn, theo thứ tự xuất hiện
    retrieved: dict[str, dict] = field(default_factory=dict)  # source uri -> thông tin đoạn tài liệu
    tools: list[dict] = field(default_factory=list)
    alert: dict | None = None
    web_queries: dict[str, dict] = field(default_factory=dict)  # id lệnh tra web -> tham số
    cut_short: bool = False  # bị từ chối, bị cắt do quá dài hoặc hết số bước
    check: dict | None = None  # kết quả tự kiểm tra câu trả lời

    @property
    def answer(self) -> str:
        return "".join(self.answer_parts).strip()

    def cite_web(self, citation: Any) -> int | None:
        info = web_search.citation_source(citation)
        if info is None:
            return None
        known = self.retrieved.setdefault(info["url"], info)
        n = self.cite(info["url"])
        # Một trang được trích nhiều đoạn: gộp các đoạn vào cùng một nguồn
        shown = self.sources[n - 1]
        if known is not info and info["text"] and info["text"] not in shown["text"]:
            shown["text"] = f"{shown['text']}\n\n{info['text']}".strip()
        return n

    def cite(self, source_uri: str) -> int | None:
        info = self.retrieved.get(source_uri)
        if info is None:
            return None
        for i, s in enumerate(self.sources, 1):
            if s["uri"] == source_uri:
                return i
        self.sources.append({"uri": source_uri, **info})
        return len(self.sources)


class HealthAgent:
    def __init__(self, settings: Settings, tools: ToolRegistry, memory: MemoryStore, client: Any | None = None):
        self.settings = settings
        self.tools = tools
        self.memory = memory
        self.client = client or anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key.strip() or None)
        self._web_domains = web_search.parse_domains(settings.web_search_domains)
        self._configure_web_search(settings.web_search_enabled and settings.web_search_max_uses > 0)

    def _configure_web_search(self, enabled: bool) -> None:
        self.web_enabled = enabled and bool(self._web_domains)
        kb = self.settings.knowledge_base_enabled
        self._tool_defs = ToolRegistry.definitions(kb)
        prompt = system_prompt(kb, self._web_domains if self.web_enabled else [])
        if self.web_enabled:
            self._tool_defs.append(web_search.tool_definition(self._web_domains, self.settings.web_search_max_uses))
        self._system = [{"type": "text", "text": prompt, "cache_control": {"type": "ephemeral"}}]

    def _recover_web_search(self, error: str) -> bool:
        """Tài khoản chưa bật tra web, hoặc có trang bị chặn: chỉnh cấu hình để vẫn trả lời được."""
        if not self.web_enabled:
            return False
        text = error.lower()
        if "domain" in text:
            allowed = [d for d in self._web_domains if d not in text]
            if len(allowed) == len(self._web_domains):
                return False
            log.warning("Bỏ các trang không tra được: %s", set(self._web_domains) - set(allowed))
            self._web_domains = allowed
            self._configure_web_search(True)
            return True
        if "web search" in text and "not enabled" in text:
            log.warning("Tài khoản Claude chưa bật tra cứu web (Console > Settings > Capabilities); tạm tắt.")
            self._configure_web_search(False)
            return True
        return False

    # ---------------------------------------------------------------- request
    def _request_kwargs(self, messages: list[dict]) -> dict:
        kwargs: dict[str, Any] = dict(
            model=self.settings.claude_model,
            max_tokens=self.settings.claude_max_tokens,
            system=self._system,
            tools=self._tool_defs,
            messages=messages,
            thinking={"type": "adaptive"},
            output_config={"effort": self.settings.claude_effort},
            cache_control={"type": "ephemeral"},  # tự cache phần lịch sử đến block cuối
        )
        if self.settings.claude_enable_fallback:
            # Nếu bộ lọc an toàn từ chối nhầm, API tự chạy lại yêu cầu trên model dự phòng phù hợp
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        return kwargs

    def _stream(self, messages: list[dict]):
        kwargs = self._request_kwargs(messages)
        if "betas" in kwargs:
            return self.client.beta.messages.stream(**kwargs)
        return self.client.messages.stream(**kwargs)

    # ------------------------------------------------------------------- turn
    async def run_turn(
        self, session_id: str | None, question: str, user_id: str = "default", subject: str = ""
    ) -> AsyncIterator[dict]:
        """Xử lý một câu hỏi, phát ra các sự kiện cho giao diện (stream).

        user_id: id hồ sơ đang được tư vấn; subject: câu mô tả hồ sơ đó là của ai.
        """
        question = question.strip()
        is_new = session_id is None or self.memory.get_session(session_id) is None
        session_id = self.memory.create_session(user_id, session_id)
        if is_new:
            self.memory.rename_session(session_id, question[:60] + ("…" if len(question) > 60 else ""))
        yield {"type": "session", "session_id": session_id}

        # ---- Fetch
        state = self.memory.get_state(session_id)
        if state.get("needs_compaction"):
            yield {"type": "status", "message": "Đang tóm tắt cuộc trò chuyện để tiết kiệm ngữ cảnh…"}
            await self._compact(session_id)
            state = self.memory.get_state(session_id)
        history = self.memory.get_events(session_id, start=state.get("context_start", 0))
        profile = self.memory.get_profile(user_id)

        # ---- Prepare
        turn = TurnState()
        guard = check_input(question)
        if guard.triggered:
            turn.alert = guard.user_alert()
            yield {"type": "alert", **turn.alert}

        user_text = question
        if state.get("pending_summary"):
            user_text = SUMMARY_INTRO.format(summary=state["pending_summary"], question=question)
        new_messages: list[dict] = [{"role": "user", "content": [{"type": "text", "text": user_text}]}]

        notes = []
        profile_hash = hashlib.md5(json.dumps([subject, profile], sort_keys=True).encode()).hexdigest()
        if not history or state.get("profile_hash") != profile_hash:
            notes.append(PROFILE_NOTE_TEMPLATE.format(subject=subject or "Hồ sơ đang được tư vấn:", profile=format_profile(profile)).strip())
        if guard.model_note():
            notes.append(guard.model_note())
        if notes:
            new_messages.append({"role": "system", "content": "\n\n".join(notes)})

        # ---- Invoke (vòng lặp agent)
        usage = TurnUsage()
        yield {"type": "status", "message": "Đang suy nghĩ…"}
        try:
            async for ev in self._agent_loop(history, new_messages, turn, usage, user_id):
                yield ev
        except anthropic.APIError as e:
            log.exception("Lỗi gọi Claude API")
            yield {"type": "error", "message": _friendly_error(e)}
            return
        except AgentError as e:
            yield {"type": "error", "message": str(e)}
            return
        except Exception as e:  # lỗi ngoài dự kiến: vẫn báo cho giao diện thay vì cắt stream
            log.exception("Lỗi không mong đợi trong lượt hỏi")
            if "authentication" in str(e).lower():
                msg = ("Máy chủ chưa có thông tin xác thực Claude API. Hãy chạy `ant auth login` "
                       "hoặc đặt ANTHROPIC_API_KEY rồi khởi động lại backend.")
            else:
                msg = "Đã xảy ra lỗi nội bộ khi xử lý câu hỏi, vui lòng thử lại."
            yield {"type": "error", "message": msg}
            return

        # ---- Reflect, rồi Upload. Người dùng bấm Dừng lúc đang kiểm tra thì câu trả lời ban đầu vẫn được lưu.
        check_usage = TurnUsage()
        try:
            if self._should_check(turn):
                async for ev in self._reflect(history, new_messages, turn, usage, check_usage, user_id, question):
                    yield ev
        finally:
            self._save_turn(session_id, question, new_messages, turn, usage, profile_hash)
        yield {
            "type": "done",
            "session_id": session_id,
            "answer": turn.answer,
            "sources": turn.sources,
            "check": turn.check,
            "usage": usage.__dict__,
            "check_usage": check_usage.__dict__,
        }

    def _save_turn(
        self, session_id: str, question: str, new_messages: list[dict], turn: TurnState, usage: TurnUsage, profile_hash: str
    ) -> None:
        web_search.drop_unfinished(new_messages)
        self.memory.append_events(session_id, new_messages)
        self.memory.add_turn(
            session_id, question, turn.answer,
            {"sources": turn.sources, "tools": turn.tools, "alert": turn.alert, "check": turn.check},
        )
        changes: dict[str, Any] = {
            "profile_hash": profile_hash if "save_user_profile" not in {t["name"] for t in turn.tools} else None,
            "last_context_tokens": usage.last_context_tokens,
            "pending_summary": None,
        }
        if usage.last_context_tokens > self.settings.compaction_threshold_tokens:
            changes["needs_compaction"] = True
        self.memory.update_state(session_id, **changes)

    # ------------------------------------------------------------- reflection
    def _should_check(self, turn: TurnState) -> bool:
        """Chỉ kiểm tra khi có tài liệu để đối chiếu. Tình huống cấp cứu thì không để người dùng phải chờ thêm."""
        used_sources = any(t["name"] in verify.SOURCE_TOOLS and not t["is_error"] for t in turn.tools)
        return bool(self.settings.answer_check_enabled and used_sources and turn.answer
                    and not turn.cut_short and not turn.alert)

    async def _reflect(
        self, history: list[dict], new_messages: list[dict], turn: TurnState, usage: TurnUsage,
        check_usage: TurnUsage, user_id: str, question: str,
    ) -> AsyncIterator[dict]:
        """Action -> Reflection -> Correction: bản viết lại chỉ được dùng khi có ít ý sai hơn bản đầu."""

        async def check() -> list[dict] | None:
            passages = verify.passages_of(history + new_messages, turn.sources)
            return await verify.check_answer(
                self.client, self.settings, question, turn.answer, turn.sources, passages, check_usage)

        yield {"type": "checking", "answer": turn.answer, "sources": turn.sources, "usage": dict(usage.__dict__)}
        claims = await check()
        if not claims:
            return
        turn.check = {"claims": claims, "revised": False, "fixed": []}
        problems = verify.problems_in(claims)
        if not problems:
            return

        yield {"type": "status", "message": f"Đang sửa lại {len(problems)} ý chưa khớp với tài liệu…"}
        draft = (turn.answer_parts, turn.sources, len(new_messages))
        turn.answer_parts, turn.sources = [], []
        accepted = False
        try:
            new_messages.append({"role": "user", "content": [{"type": "text", "text": verify.revise_note(problems)}]})
            async for ev in self._agent_loop(history, new_messages, turn, usage, user_id, MAX_REVISE_STEPS):
                if ev["type"] == "tool_start":
                    turn.answer_parts, turn.sources = [], []  # bỏ câu dẫn trước khi tra thêm
                if ev["type"] not in ("text", "sources"):
                    yield ev
            if turn.answer and not turn.cut_short:
                yield {"type": "status", "message": "Đang đối chiếu lại bản đã sửa…"}
                again = await check()
                if again and len(verify.problems_in(again)) < len(problems):
                    turn.check = {"claims": again, "revised": True, "fixed": problems}
                    accepted = True
        except Exception:  # viết lại không được thì người dùng vẫn có câu trả lời ban đầu
            log.exception("Không viết lại được câu trả lời, giữ bản đầu")
        finally:
            if not accepted:
                turn.answer_parts, turn.sources = draft[:2]
                del new_messages[draft[2]:]

    async def _agent_loop(
        self, history: list[dict], new_messages: list[dict], turn: TurnState, usage: TurnUsage, user_id: str,
        max_steps: int | None = None,
    ) -> AsyncIterator[dict]:
        stripped = False
        for _step in range(max_steps or self.settings.max_agent_steps):
            messages = history + new_messages
            if stripped:
                messages = _strip_thinking(messages)
            try:
                final = None
                async for ev in self._stream_once(messages, turn):
                    if ev.get("type") == "_final":
                        final = ev["message"]
                    else:
                        yield ev
            except anthropic.BadRequestError as e:
                # Lịch sử bị thay đổi khiến khối thinking cũ không còn hợp lệ -> bỏ thinking, thử lại 1 lần
                if not stripped and "different conversation" in str(e):
                    log.warning("Khối thinking không hợp lệ, bỏ thinking và thử lại")
                    stripped = True
                    continue
                if self._recover_web_search(str(e)):
                    continue
                raise
            usage.add(final.usage)
            new_messages.append({"role": "assistant", "content": _dump_content(final.content)})

            if final.stop_reason == "refusal":
                msg = ("\n\nXin lỗi, tôi không thể hỗ trợ yêu cầu này. Nếu bạn đang gặp vấn đề sức khoẻ khẩn cấp, "
                       "hãy gọi 115 hoặc đến cơ sở y tế gần nhất.")
                turn.answer_parts.append(msg)
                turn.cut_short = True
                yield {"type": "text", "delta": msg}
                return

            tool_uses = [b for b in final.content if getattr(b, "type", None) == "tool_use"]
            if final.stop_reason == "pause_turn":
                continue
            if not tool_uses:
                if final.stop_reason == "max_tokens":
                    note = "\n\n_(Câu trả lời bị cắt do quá dài - bạn có thể hỏi tiếp để xem phần còn lại.)_"
                    turn.answer_parts.append(note)
                    turn.cut_short = True
                    yield {"type": "text", "delta": note}
                return
            if final.stop_reason == "max_tokens":
                # tham số tool có thể bị cắt dở - không thực thi
                raise AgentError("Phản hồi bị cắt khi đang gọi công cụ, vui lòng hỏi lại ngắn gọn hơn.")

            # Thực thi tool (song song) rồi trả kết quả trong MỘT message user
            async def run(block: Any) -> tuple[Any, Any]:
                offset = len(turn.retrieved)
                out = await asyncio.to_thread(self.tools.execute, block.name, block.input, offset, user_id)
                return block, out

            results = await asyncio.gather(*(run(b) for b in tool_uses))
            tool_results = []
            for block, out in results:
                for s in out.sources:
                    uri = f"kb://{s['doc_id']}#{s['chunk_id'][:8]}"
                    turn.retrieved[uri] = {k: s[k] for k in ("doc_id", "title", "section", "text", "source", "score")}
                record = {"name": block.name, "input": block.input, "summary": out.summary, "is_error": out.is_error}
                turn.tools.append(record)
                yield {"type": "tool_end", "id": block.id, **record,
                       "retrieved": [{k: s[k] for k in ("title", "section", "score")} for s in out.sources]}
                result: dict[str, Any] = {"type": "tool_result", "tool_use_id": block.id, "content": out.content}
                if out.is_error:
                    result["is_error"] = True
                tool_results.append(result)
            new_messages.append({"role": "user", "content": tool_results})
            yield {"type": "status", "message": "Đang tổng hợp câu trả lời…"}

        msg = "\n\n_(Đã đạt giới hạn số bước xử lý cho câu hỏi này.)_"
        turn.answer_parts.append(msg)
        turn.cut_short = True
        yield {"type": "text", "delta": msg}

    async def _stream_once(self, messages: list[dict], turn: TurnState) -> AsyncIterator[dict]:
        """Một lần gọi API dạng stream; chuyển tiếp chữ, trích dẫn và tên tool ra giao diện."""
        json_retries = 0
        while True:
            try:
                async with self._stream(messages) as stream:
                    pending_cites: list[int] = []
                    async for event in stream:
                        et = event.type
                        if et == "text":
                            turn.answer_parts.append(event.text)
                            yield {"type": "text", "delta": event.text}
                        elif et == "citation":
                            if event.citation.type == "web_search_result_location":
                                n = turn.cite_web(event.citation)
                            else:
                                n = turn.cite(getattr(event.citation, "source", ""))
                            if n is not None and n not in pending_cites:
                                pending_cites.append(n)
                        elif et == "content_block_start":
                            block = event.content_block
                            if block.type == "tool_use":
                                yield {"type": "tool_start", "id": block.id, "name": block.name}
                            elif block.type == "server_tool_use" and block.name == web_search.TOOL_NAME:
                                yield {"type": "tool_start", "id": block.id, "name": block.name}
                                yield {"type": "status", "message": "Đang tra cứu các trang y tế…"}
                            elif block.type == "web_search_tool_result":
                                summary, is_error = web_search.result_summary(block.content)
                                record = {"name": web_search.TOOL_NAME, "summary": summary, "is_error": is_error,
                                          "input": turn.web_queries.get(block.tool_use_id, {})}
                                turn.tools.append(record)
                                yield {"type": "tool_end", "id": block.tool_use_id, **record, "retrieved": []}
                        elif et == "content_block_stop" and event.content_block.type == "server_tool_use":
                            # Tham số chỉ đầy đủ khi khối kết thúc; kết quả có thể về ở lần gọi API sau
                            turn.web_queries[event.content_block.id] = event.content_block.input
                        elif et == "content_block_stop" and pending_cites:
                            marker = "".join(f"[{n}]" for n in pending_cites)
                            pending_cites = []
                            turn.answer_parts.append(marker)
                            yield {"type": "text", "delta": marker}
                            yield {"type": "sources", "sources": turn.sources}
                    final = await stream.get_final_message()
                yield {"type": "_final", "message": final}
                return
            except ValueError:
                # JSON tham số tool không phân tích được (eager streaming) -> gọi lại lượt này
                json_retries += 1
                if json_retries > 2:
                    raise
                log.warning("Tham số tool hỏng, thử lại lần %d", json_retries)

    # -------------------------------------------------------------- compaction
    async def _compact(self, session_id: str) -> None:
        """Tóm tắt đơn giản (simple compaction): thay toàn bộ ngữ cảnh bằng một bản tóm tắt."""
        turns = self.memory.get_turns(session_id)
        state = self.memory.get_state(session_id)
        start_turn = state.get("context_start_turn", 0)
        transcript = "\n\n".join(
            f"Người dùng: {t['question']}\nTrợ lý: {t['answer']}" for t in turns[start_turn:]
        )
        if state.get("summary"):
            transcript = f"(Tóm tắt trước đó)\n{state['summary']}\n\n{transcript}"
        resp = await self.client.messages.create(
            model=self.settings.claude_model,
            max_tokens=4000,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": COMPACTION_PROMPT.format(transcript=transcript)}],
        )
        summary = "".join(b.text for b in resp.content if b.type == "text").strip()
        self.memory.update_state(
            session_id,
            summary=summary,
            pending_summary=summary,
            context_start=self.memory.count_events(session_id),
            context_start_turn=len(turns),
            needs_compaction=False,
            profile_hash=None,
            compacted_at=time.time(),
        )


def _friendly_error(e: anthropic.APIError) -> str:
    if isinstance(e, anthropic.AuthenticationError):
        return "Chưa cấu hình đúng khoá Claude API (ANTHROPIC_API_KEY) trên máy chủ."
    if isinstance(e, anthropic.RateLimitError):
        return "Hệ thống đang quá tải, vui lòng thử lại sau ít phút."
    if isinstance(e, anthropic.APIConnectionError):
        return "Không kết nối được tới dịch vụ AI. Vui lòng kiểm tra mạng và thử lại."
    if isinstance(e, anthropic.APIStatusError) and e.status_code >= 500:
        return "Dịch vụ AI đang gặp sự cố tạm thời, vui lòng thử lại."
    return f"Đã xảy ra lỗi khi xử lý câu hỏi: {getattr(e, 'message', str(e))}"
