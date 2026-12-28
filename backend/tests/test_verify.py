"""Kiểm thử bước tự kiểm tra câu trả lời (Reflection) bằng Claude giả lập."""

import asyncio
import json

import anthropic
import httpx

from app.agent import verify
from app.agent.orchestrator import HealthAgent
from app.agent.tools import ToolRegistry
from app.config import Settings

from .fakes import FakeClient, message

QUESTION = "Phòng sốt xuất huyết thế nào?"
SEARCH = message([{"type": "tool_use", "id": "t1", "name": "search_health_knowledge",
                   "input": {"query": "phòng sốt xuất huyết"}}], "tool_use")


def text(t):
    return message([{"type": "text", "text": t}])


def claims(*verdicts):
    return json.dumps({"claims": [{"claim": f"ý {i}", "passage": 0 if v == "not_found" else 1, "verdict": v, "reason": ""}
                                  for i, v in enumerate(verdicts, 1)]})


def setup(knowledge, memory, script, replies, **kw):
    client = FakeClient(script)
    client.create_replies = replies
    settings = Settings(_env_file=None, **{"knowledge_base_enabled": True, **kw})
    return HealthAgent(settings, ToolRegistry(knowledge, memory), memory, client=client), client


def ask(agent, question=QUESTION):
    async def go():
        return [ev async for ev in agent.run_turn(None, question)]

    return asyncio.run(go())


def test_supported_answer_is_kept(knowledge, memory):
    agent, client = setup(knowledge, memory, [SEARCH, text("Diệt lăng quăng.")], [claims("supported", "stated_outside")])
    events = ask(agent)
    done = events[-1]
    assert done["answer"] == "Diệt lăng quăng." and not done["check"]["revised"]
    assert done["check"]["claims"][0]["source"]  # chỉ ra được tài liệu làm căn cứ
    assert len(client.requests) == 2 and len(client.created) == 1
    prompt = client.created[0]["messages"][0]["content"]
    assert "[Đoạn 1]" in prompt and "Diệt lăng quăng." in prompt
    assert client.created[0]["output_config"]["format"]["type"] == "json_schema"
    assert memory.get_turns(done["session_id"])[0]["check"] == done["check"]
    assert done["usage"]["api_calls"] == 2 and done["check_usage"]["api_calls"] == 1


def test_unsupported_claim_is_rewritten(knowledge, memory):
    again = message([{"type": "text", "text": "Để tôi tra thêm. "},
                     {"type": "tool_use", "id": "t2", "name": "search_health_knowledge", "input": {"query": "muỗi vằn"}}], "tool_use")
    agent, client = setup(knowledge, memory, [SEARCH, text("Uống trà xanh."), again, text("Ngủ màn.")],
                          [claims("supported", "not_found"), claims("supported")])
    events = ask(agent)
    done = events[-1]
    assert done["answer"] == "Ngủ màn." and done["check"]["revised"]
    assert [p["claim"] for p in done["check"]["fixed"]] == ["ý 2"]
    # Bản nháp hiện dần trên màn hình; bản sửa chỉ thay vào khi đã kiểm tra xong
    assert "".join(e["delta"] for e in events if e["type"] == "text") == "Uống trà xanh."
    assert next(e for e in events if e["type"] == "checking")["answer"] == "Uống trà xanh."
    note = client.requests[2]["messages"][-1]
    assert note["role"] == "user" and "KHÔNG THẤY TRONG TÀI LIỆU: ý 2" in note["content"][0]["text"]
    # Lịch sử vẫn chỉ thêm vào cuối
    assert client.requests[2]["messages"][: len(client.requests[1]["messages"])] == client.requests[1]["messages"]
    assert memory.get_turns(done["session_id"])[0]["answer"] == "Ngủ màn."


def test_rewrite_that_is_not_better_is_dropped(knowledge, memory):
    agent, _ = setup(knowledge, memory, [SEARCH, text("Bản đầu."), text("Bản sửa.")],
                     [claims("supported", "contradicted"), claims("not_found")])
    done = ask(agent)[-1]
    assert done["answer"] == "Bản đầu." and not done["check"]["revised"]
    assert [c["verdict"] for c in done["check"]["claims"]] == ["supported", "contradicted"]
    assert memory.get_events(done["session_id"])[-1]["content"][0]["text"] == "Bản đầu."


def test_failures_never_lose_the_answer(knowledge, memory):
    agent, _ = setup(knowledge, memory, [SEARCH, text("Bản đầu.")], ["không phải JSON"])
    done = ask(agent)[-1]
    assert done["type"] == "done" and done["answer"] == "Bản đầu." and done["check"] is None

    agent, client = setup(knowledge, memory, [SEARCH, text("Bản đầu.")], [claims("not_found")])
    plain = client.beta.messages.stream

    def stream(**kw):
        if not client.script:
            raise anthropic.APIConnectionError(request=httpx.Request("POST", "http://x"))
        return plain(**kw)

    client.beta.messages.stream = stream
    done = ask(agent)[-1]
    assert done["type"] == "done" and done["answer"] == "Bản đầu." and not done["check"]["revised"]


def test_stopping_during_the_check_still_saves_the_answer(knowledge, memory):
    agent, _ = setup(knowledge, memory, [SEARCH, text("Bản đầu.")], [claims("supported")])

    async def stop_early():
        gen = agent.run_turn(None, QUESTION)
        async for ev in gen:
            if ev["type"] == "session":
                sid = ev["session_id"]
            if ev["type"] == "checking":
                await gen.aclose()
                return sid

    sid = asyncio.run(stop_early())
    assert memory.get_turns(sid)[0]["answer"] == "Bản đầu."


def test_check_is_skipped_when_it_cannot_help(knowledge, memory):
    cases = [
        ("Chào bạn", [text("Chào bạn!")], {}),  # không tra tài liệu
        ("Bố tôi méo miệng, nói ngọng", [SEARCH, text("Gọi 115 ngay.")], {}),  # cấp cứu: không bắt chờ thêm
        (QUESTION, [SEARCH, text("Ngủ màn.")], {"answer_check_enabled": False}),
    ]
    for question, script, kw in cases:
        agent, client = setup(knowledge, memory, script, [], **kw)
        assert ask(agent, question)[-1]["check"] is None and client.created == []


def test_claim_needs_a_real_passage_unless_it_came_from_the_web(memory):
    client, settings = FakeClient([]), Settings(_env_file=None)
    reply = json.dumps({"claims": [{"claim": "a", "passage": 9, "verdict": "supported", "reason": ""}]})
    kb, web = {"uri": "kb://x#1"}, {"uri": "https://www.msdmanuals.com/a"}

    class Usage:
        def add(self, _):
            pass

    async def verdict(sources):
        client.create_replies = [reply]
        out = await verify.check_answer(client, settings, "q", "A.[1]", sources, [{"title": "t", "text": "x"}], Usage())
        return out[0]["verdict"], client.created[-1]["messages"][0]["content"]

    v, prompt = asyncio.run(verdict([kb]))
    assert v == "not_found" and "A.[1]" not in prompt
    v, prompt = asyncio.run(verdict([web]))
    assert v == "supported" and "A.[web]" in prompt
