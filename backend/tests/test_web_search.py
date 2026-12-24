"""Tra cứu web trong các trang y tế được chọn (Claude giả lập, không gọi mạng)."""

import anthropic
import httpx2 as httpx
from fastapi.testclient import TestClient

from app.agent.orchestrator import HealthAgent
from app.agent.tools import ToolRegistry
from app.agent.web_search import parse_domains
from app.config import Settings
from app.main import create_app

from .fakes import FakeClient, message
from .test_agent import make_agent, run, tool_use

MANY = "moh.gov.vn,who.int,mayoclinic.org"
URL = "https://www.who.int/vietnam/vi/dengue"


def search_call(id_="srvtoolu_1", query="sốt xuất huyết 2026"):
    return {"type": "server_tool_use", "id": id_, "name": "web_search", "input": {"query": query}}


def search_result(id_="srvtoolu_1", url=URL):
    return {"type": "web_search_tool_result", "tool_use_id": id_, "content": [
        {"type": "web_search_result", "url": url, "title": "Sốt xuất huyết", "encrypted_content": "enc", "page_age": None}]}


def cited(text, quote, url=URL, title="Sốt xuất huyết"):
    return {"type": "text", "text": text, "citations": [
        {"type": "web_search_result_location", "url": url, "title": title, "cited_text": quote, "encrypted_index": "idx"}]}


def test_web_result_becomes_linked_source(knowledge, memory):
    script = [message([search_call(), search_result(), cited("Ý một.", "Đoạn A"), cited(" Ý hai.", "Đoạn B")])]
    agent, client = make_agent(knowledge, memory, script, web_search_domains=MANY)
    events = run(agent, None, "Tình hình sốt xuất huyết năm nay?")
    done = events[-1]
    assert done["type"] == "done" and done["answer"] == "Ý một.[1] Ý hai.[1]"
    assert len(done["sources"]) == 1
    src = done["sources"][0]
    assert src["url"] == URL and src["source"] == "who.int"
    assert "Đoạn A" in src["text"] and "Đoạn B" in src["text"]
    end = next(e for e in events if e["type"] == "tool_end")
    assert end["input"] == {"query": "sốt xuất huyết 2026"} and "who.int" in end["summary"]
    tool = client.requests[0]["tools"][-1]
    assert tool["name"] == "web_search" and tool["max_uses"] == 3 and "moh.gov.vn" in tool["allowed_domains"]
    assert "web_search" in client.requests[0]["system"][0]["text"]


def test_search_deferred_until_own_tool_finishes(knowledge, memory):
    """Claude gọi tool nội bộ và tra web cùng lúc: kết quả web về ở lần gọi API sau."""
    script = [
        message([search_call(), tool_use("calculate_bmi", {"weight_kg": 60, "height_cm": 170})], "tool_use"),
        message([search_result(), cited("Xong.", "Đoạn A")]),
    ]
    agent, client = make_agent(knowledge, memory, script)
    events = run(agent, None, "BMI và sốt xuất huyết?")
    follow_up = client.requests[1]["messages"][-1]
    assert follow_up["role"] == "user" and [b["type"] for b in follow_up["content"]] == ["tool_result"]
    ends = [e for e in events if e["type"] == "tool_end"]
    assert ends[-1]["name"] == "web_search" and ends[-1]["input"]["query"] == "sốt xuất huyết 2026"
    types = [b["type"] for m in memory.get_events(events[0]["session_id"]) for b in m["content"] if isinstance(b, dict)]
    assert "server_tool_use" in types and "web_search_tool_result" in types


def test_history_sent_back_intact_and_unsafe_link_ignored(knowledge, memory):
    script = [
        message([search_call(), search_result(), cited("Ý.", "Đoạn", title=None), cited(" Xấu.", "x", url="javascript:alert(1)")]),
        message([{"type": "text", "text": "Ok."}]),
    ]
    agent, client = make_agent(knowledge, memory, script)
    done = run(agent, None, "Hỏi")[-1]
    assert [s["url"] for s in done["sources"]] == [URL] and done["sources"][0]["title"] == "who.int"
    run(agent, done["session_id"], "Hỏi tiếp")
    blocks = next(m for m in client.requests[1]["messages"] if m["role"] == "assistant")["content"]
    assert blocks[1]["content"][0]["encrypted_content"] == "enc"
    assert blocks[2]["citations"][0]["encrypted_index"] == "idx" and blocks[2]["citations"][0]["title"] is None


def test_search_error_and_unfinished_search(knowledge, memory):
    error = {"type": "web_search_tool_result", "tool_use_id": "srvtoolu_1",
             "content": {"type": "web_search_tool_result_error", "error_code": "max_uses_exceeded"}}
    script = [message([search_call(), error, {"type": "text", "text": "Trả lời dở"}, search_call("srvtoolu_2")], "max_tokens")]
    agent, _ = make_agent(knowledge, memory, script)
    events = run(agent, None, "Hỏi")
    assert next(e for e in events if e["type"] == "tool_end")["is_error"] is True
    ids = [b.get("id") for m in memory.get_events(events[0]["session_id"]) if m["role"] == "assistant" for b in m["content"]]
    assert "srvtoolu_1" in ids and "srvtoolu_2" not in ids


def _reject_once(client, text):
    original, calls = client.beta.messages.stream, []

    def stream(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            resp = httpx.Response(400, request=httpx.Request("POST", "https://api.anthropic.com"))
            raise anthropic.BadRequestError(text, response=resp, body=None)
        return original(**kwargs)

    client.beta.messages.stream = stream


def test_account_without_web_search_still_answers(knowledge, memory):
    agent, client = make_agent(knowledge, memory, [message([{"type": "text", "text": "Vẫn trả lời."}])])
    _reject_once(client, "Web search is not enabled for this organization")
    assert run(agent, None, "Hỏi")[-1]["answer"] == "Vẫn trả lời."
    assert all(t["name"] != "web_search" for t in client.requests[0]["tools"])


def test_blocked_site_is_dropped(knowledge, memory):
    agent, client = make_agent(knowledge, memory, [message([{"type": "text", "text": "Ok."}])], web_search_domains=MANY)
    _reject_once(client, "The following domains are not accessible: ['mayoclinic.org']")
    assert run(agent, None, "Hỏi")[-1]["type"] == "done"
    domains = client.requests[0]["tools"][-1]["allowed_domains"]
    assert "mayoclinic.org" not in domains and "who.int" in domains


def test_can_be_turned_off(knowledge, memory):
    agent, client = make_agent(knowledge, memory, [message([{"type": "text", "text": "Ok."}])], web_search_enabled=False)
    run(agent, None, "Hỏi")
    assert all(t["name"] != "web_search" for t in client.requests[0]["tools"])
    assert "web_search" not in client.requests[0]["system"][0]["text"]


def test_parse_domains():
    assert parse_domains(" https://WHO.int/ , moh.gov.vn,, who.int") == ["who.int", "moh.gov.vn"]


def _web_only(memory, settings_kw=None):
    client = FakeClient([message([{"type": "text", "text": "Ok."}])])
    settings = Settings(_env_file=None, **{"knowledge_base_enabled": False, **(settings_kw or {})})
    return HealthAgent(settings, ToolRegistry(None, memory), memory, client=client), client


def test_default_uses_knowledge_base_then_website(knowledge, memory):
    """Mặc định: tra kho trước, Cẩm nang MSD bổ sung."""
    client = FakeClient([message([{"type": "text", "text": "Ok."}])])
    agent = HealthAgent(Settings(_env_file=None), ToolRegistry(knowledge, memory), memory, client=client)
    run(agent, None, "Triệu chứng bệnh sởi?")
    req = client.requests[0]
    names = [t["name"] for t in req["tools"]]
    assert "search_health_knowledge" in names and "lookup_drug_info" in names
    assert names[-1] == "web_search" and req["tools"][-1]["allowed_domains"] == ["msdmanuals.com"]
    prompt = req["system"][0]["text"]
    assert "Tra search_health_knowledge trước" in prompt and "chỉ tìm trong Cẩm nang MSD (msdmanuals.com)" in prompt
    assert "lịch tiêm chủng nước ngoài" in prompt and "{" not in prompt


def test_web_only_uses_one_medical_website(memory):
    """Tắt kho: không kho tài liệu, không bảng thuốc soạn sẵn; chỉ tra trong một trang web."""
    agent, client = _web_only(memory)
    assert run(agent, None, "Triệu chứng bệnh sởi?")[-1]["type"] == "done"
    req = client.requests[0]
    names = [t["name"] for t in req["tools"]]
    assert "search_health_knowledge" not in names and "lookup_drug_info" not in names
    assert names[-1] == "web_search" and req["tools"][-1]["allowed_domains"] == ["msdmanuals.com"]
    prompt = req["system"][0]["text"]
    assert "Cẩm nang MSD (msdmanuals.com)" in prompt and "{" not in prompt
    assert "search_health_knowledge" not in prompt and "lookup_drug_info" not in prompt
    assert ToolRegistry(None, memory).execute("search_health_knowledge", {"query": "sởi"}).is_error


def test_no_source_is_admitted(memory):
    agent, client = _web_only(memory, {"web_search_enabled": False})
    run(agent, None, "Hỏi")
    prompt = client.requests[0]["system"][0]["text"]
    assert "không có nguồn tài liệu nào" in prompt and "web_search" not in prompt


def test_api_without_knowledge_base(settings):
    app = create_app(settings.model_copy(update={"knowledge_base_enabled": False}), client=FakeClient([]))
    with TestClient(app) as http:
        assert http.get("/api/health").json()["chunks"] == 0
        assert "search_health_knowledge" not in [t["name"] for t in http.get("/api/tools").json()]
        login = http.post("/api/auth/login", json={"username": "quantri", "password": "matkhau-quantri"}).json()
        http.headers["Authorization"] = f"Bearer {login['token']}"
        assert http.get("/api/auth/me").json()["knowledge_base"] is False
        assert http.get("/api/knowledge/documents").status_code == 404
