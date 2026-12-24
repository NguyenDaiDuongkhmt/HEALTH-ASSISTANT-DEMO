import asyncio

from app.agent.orchestrator import HealthAgent
from app.agent.tools import ToolRegistry
from app.config import Settings

from .fakes import FakeClient, message


def run(agent, session_id, question):
    async def collect():
        return [ev async for ev in agent.run_turn(session_id, question)]

    return asyncio.run(collect())


def make_agent(knowledge, memory, script, **settings_kw):
    client = FakeClient(script)
    settings = Settings(_env_file=None, **{"knowledge_base_enabled": True, **settings_kw})
    agent = HealthAgent(settings, ToolRegistry(knowledge, memory), memory, client=client)
    return agent, client


def tool_use(name, inp, id_="toolu_1"):
    return {"type": "tool_use", "id": id_, "name": name, "input": inp}


def test_rag_turn_with_citation_and_persistence(knowledge, memory):
    # Lấy uri của đoạn đầu tiên mà tool search sẽ trả về để dựng citation hợp lệ
    hit = knowledge.search("phòng chống sốt xuất huyết", top_k=5)[0].to_dict()
    uri = f"kb://{hit['doc_id']}#{hit['chunk_id'][:8]}"
    script = [
        message([{"type": "thinking", "thinking": "", "signature": "sig1"},
                 tool_use("search_health_knowledge", {"query": "phòng chống sốt xuất huyết"})], "tool_use"),
        message([
            {"type": "text", "text": "Bạn nên diệt lăng quăng và ngủ màn.",
             "citations": [{"type": "search_result_location", "source": uri, "title": hit["title"],
                            "cited_text": "...", "search_result_index": 0, "start_block_index": 0,
                            "end_block_index": 1}]},
            {"type": "text", "text": " Thông tin chỉ mang tính tham khảo."},
        ]),
    ]
    agent, client = make_agent(knowledge, memory, script)
    events = run(agent, None, "Làm sao phòng sốt xuất huyết?")
    types = [e["type"] for e in events]
    assert types[0] == "session" and types[-1] == "done"
    assert "tool_start" in types and "tool_end" in types
    done = events[-1]
    assert "[1]" in done["answer"]
    assert done["sources"][0]["doc_id"] == hit["doc_id"]

    # Request đầu: system cố định có cache_control, có tool, có fallback và hồ sơ được gửi dạng system message
    req = client.requests[0]
    assert req["model"] == "claude-opus-5-5"
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert req["fallbacks"] == "default" and req["betas"]
    assert req["thinking"] == {"type": "adaptive"}
    assert [m["role"] for m in req["messages"]] == ["user", "system"]
    # Request thứ hai = request đầu + assistant(tool_use) + user(tool_result) -> append-only
    req2 = client.requests[1]
    assert req2["messages"][:2] == req["messages"]
    assert req2["messages"][2]["content"][0]["signature"] == "sig1"  # khối thinking giữ nguyên
    tr = req2["messages"][3]["content"][0]
    assert tr["type"] == "tool_result" and tr["content"][0]["type"] == "search_result"

    sid = done["session_id"]
    turns = memory.get_turns(sid)
    assert len(turns) == 1 and turns[0]["sources"]
    assert len(memory.get_events(sid)) == 5


def test_second_turn_is_append_only_and_profile_not_resent(knowledge, memory):
    script = [message([{"type": "text", "text": "Chào bạn!"}]), message([{"type": "text", "text": "Ok."}])]
    agent, client = make_agent(knowledge, memory, script)
    sid = run(agent, None, "Xin chào")[-1]["session_id"]
    run(agent, sid, "Cảm ơn")
    first, second = client.requests
    assert second["messages"][: len(first["messages"]) + 1] == first["messages"] + [
        {"role": "assistant", "content": [{"type": "text", "text": "Chào bạn!"}]}
    ]
    # hồ sơ không đổi -> không thêm system message ở lượt 2
    assert second["messages"][-1]["role"] == "user"


def test_profile_saved_by_tool_then_injected(knowledge, memory):
    script = [
        message([tool_use("save_user_profile", {"key": "conditions", "value": "tăng huyết áp"})], "tool_use"),
        message([{"type": "text", "text": "Tôi đã ghi nhớ."}]),
        message([{"type": "text", "text": "Ok."}]),
    ]
    agent, client = make_agent(knowledge, memory, script)
    sid = run(agent, None, "Tôi bị tăng huyết áp")[-1]["session_id"]
    assert memory.get_profile() == {"conditions": "tăng huyết áp"}
    run(agent, sid, "Tôi nên ăn gì?")
    last = client.requests[-1]["messages"]
    assert last[-1]["role"] == "system" and "tăng huyết áp" in last[-1]["content"]


def test_emergency_alert_and_note(knowledge, memory):
    agent, client = make_agent(knowledge, memory, [message([{"type": "text", "text": "Gọi 115 ngay."}])])
    events = run(agent, None, "Mẹ tôi đột nhiên méo miệng và yếu nửa người")
    alert = next(e for e in events if e["type"] == "alert")
    assert alert["level"] == "emergency"
    note = client.requests[0]["messages"][-1]
    assert note["role"] == "system" and "115" in note["content"]


def test_invalid_tool_input_returns_error_result(knowledge, memory):
    script = [
        message([tool_use("calculate_bmi", {"weight_kg": -5, "height_cm": 170})], "tool_use"),
        message([{"type": "text", "text": "Bạn kiểm tra lại cân nặng nhé."}]),
    ]
    agent, client = make_agent(knowledge, memory, script)
    run(agent, None, "BMI của tôi?")
    tr = client.requests[1]["messages"][-1]["content"][0]
    assert tr["is_error"] is True


def test_compaction(knowledge, memory):
    script = [message([{"type": "text", "text": "Trả lời 1"}], input_tokens=200_000),
              message([{"type": "text", "text": "Trả lời 2"}])]
    agent, client = make_agent(knowledge, memory, script)
    sid = run(agent, None, "Câu hỏi dài về sốt")[-1]["session_id"]
    assert memory.get_state(sid)["needs_compaction"] is True
    events = run(agent, sid, "Câu hỏi tiếp")
    assert any(e["type"] == "status" and "tóm tắt" in e["message"] for e in events)
    req = client.requests[-1]["messages"]
    # Ngữ cảnh mới chỉ gồm bản tóm tắt + câu hỏi mới (không phát lại lịch sử cũ)
    assert req[0]["role"] == "user" and "Tóm tắt" in req[0]["content"][0]["text"]
    assert "Câu hỏi tiếp" in req[0]["content"][0]["text"]
    assert len(client.created) == 1


def test_api_error_is_reported(knowledge, memory):
    import anthropic
    import httpx2 as httpx

    class Boom(FakeClient):
        pass

    client = Boom([])

    def fail(**kwargs):
        raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))

    client.beta.messages.stream = fail
    agent = HealthAgent(Settings(_env_file=None), ToolRegistry(knowledge, memory), memory, client=client)
    events = run(agent, None, "Xin chào")
    assert events[-1]["type"] == "error" and "kết nối" in events[-1]["message"]
    assert memory.get_turns(events[0]["session_id"]) == []
