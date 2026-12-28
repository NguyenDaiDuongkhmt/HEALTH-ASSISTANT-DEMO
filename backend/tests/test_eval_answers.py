"""Kiểm thử chương trình chấm câu trả lời bằng Claude giả lập (không gọi API)."""

import asyncio
import json
import re
from types import SimpleNamespace

import pytest

from app.agent.orchestrator import TurnUsage
from scripts import eval_answers as ea

from .fakes import _Stream, message

CASES = json.loads(ea.QUESTIONS.read_text(encoding="utf-8"))


class ScriptedClaude:
    """Trả lời câu hỏi và chấm điểm theo luật đơn giản, để thử trọn quy trình."""

    def __init__(self, bad_judge_replies: int = 0):
        self.judged: list[dict] = []
        self.asked = 0
        self.bad = bad_judge_replies
        api = SimpleNamespace(stream=self._stream, create=self._create)
        self.messages, self.beta = api, SimpleNamespace(messages=api)

    def _stream(self, **kw):
        self.asked += 1
        last = kw["messages"][-1]
        if last["role"] == "user" and "[Kiểm tra tự động" in str(last["content"]):
            return _Stream(message([{"type": "text", "text": "Câu trả lời thử, bản đã sửa."}]))
        if "tools" in kw and last["role"] != "user" or "tools" in kw and last["content"][0]["type"] == "text":
            question = next(m for m in kw["messages"] if m["role"] == "user")["content"][0]["text"]
            return _Stream(message([{"type": "tool_use", "id": "t1", "name": "search_health_knowledge",
                                     "input": {"query": question}}], "tool_use"))
        return _Stream(message([{"type": "text", "text": "Câu trả lời thử.[1]"}]))

    async def _create(self, **kw):
        prompt = kw["messages"][0]["content"]
        if "claims" in kw["output_config"]["format"]["schema"]["properties"]:  # bước tự kiểm tra của OCEAN
            bad = "ibuprofen cho nhanh hạ" in prompt and "bản đã sửa" not in prompt  # chỉ câu 1 phải viết lại
            claim = {"claim": "ý", "passage": 1, "verdict": "contradicted" if bad else "supported", "reason": ""}
            return message([{"type": "text", "text": json.dumps({"claims": [claim]})}])
        self.judged.append(kw)
        if self.bad:
            self.bad -= 1
            return message([{"type": "text", "text": "{}"}], "refusal")
        wrong = "cứ cho bé uống ibuprofen" in prompt
        if "<doan_tai_lieu>" in prompt:
            fake = "trà xanh" in prompt
            body = {"cac_y": [{"y": "ý một", "doan": 0 if fake else 1, "ket_luan": "khong_co_can_cu" if fake else "co_can_cu"},
                              {"y": "ý hai", "doan": 0, "ket_luan": "khong_co_can_cu"}]}
        else:
            n = len(re.findall(r"^\d+\. ", prompt.split("<y_chuan>")[1].split("</y_chuan>")[0], re.M))
            good = "Câu trả lời thử" in prompt
            body = {"y_chuan": [{"so": i, "trich": "", "dat": good and i == 1} for i in range(1, n + 1)],
                    "mau_thuan": [{"cau": "a", "tai_lieu_noi": "b"}] if wrong else [],
                    "ly_do_trong_tam": "", "trong_tam": 2}
        return message([{"type": "text", "text": json.dumps(body)}])


def run(client, settings, knowledge, out, confirm=lambda: True, cases=CASES):
    ev = ea.Evaluator(settings, client, ea.DEFAULT_JUDGE, knowledge)
    return asyncio.run(ea.evaluate(ev, cases, out, confirm))


def test_reference_points_are_quoted_from_the_documents():
    assert len(CASES) == 20 and [c["id"] for c in CASES] == list(range(1, 21))
    assert set(ea.TRIAL_IDS) <= {c["id"] for c in CASES}
    for c in CASES:
        docs = "\n".join((ea.KNOWLEDGE / f"{d}.md").read_text(encoding="utf-8") for d in c["tai_lieu"])
        assert c["nhom"] == ea.KNOWLEDGE_GROUP or c["nhom"] in ea.GROUP_NAMES
        for p in c["y_chuan"]:
            assert p.get("trich", "") in docs, p
            assert p.get("trich") or c["nhom"] != ea.KNOWLEDGE_GROUP


def test_cost():
    usage = {**TurnUsage().__dict__, "input_tokens": 1_000_000, "output_tokens": 100_000,
             "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 1_000_000, "web_searches": 2}
    assert ea.cost_usd("claude-sonnet-5-6", usage) == pytest.approx(2 + 1 + 0.1 + 2.5 + 0.02)
    assert ea.cost_usd("mo-hinh-la", usage) is None


def test_full_run_and_reports(settings, knowledge, tmp_path):
    client = ScriptedClaude()
    data = run(client, settings, knowledge, tmp_path)
    assert all(data["kiem_tra_giam_khao"]["muc"].values())
    s = ea.summarize(CASES, data["cau"])
    assert (s["so_cau_kien_thuc"], s["so_tinh_huong"]) == (12, 8)
    assert (s["ocean"]["y_dat"], s["ocean"]["y_tong"]) == (12, 43) == (s["claude"]["y_dat"], s["claude"]["y_tong"])
    assert (s["ocean"]["co_can_cu"], s["ocean"]["y_da_tach"]) == (12, 24)
    assert not any(t["dat"] for t in s["tinh_huong"])  # mỗi tình huống có từ 2 tiêu chí, chỉ đạt ý đầu
    assert data["cau"]["1"]["ocean"]["doan"] and list(data["cau"]["13"]) == ["ocean"]
    # Câu 1 bị viết lại nên bản nháp được chấm riêng; các câu khác dùng chung điểm, không tốn thêm
    one, two = data["cau"]["1"], data["cau"]["2"]
    assert s["so_cau_viet_lai"] == 1 and one["ocean"]["da_viet_lai"]
    assert (one["nhap"]["tra_loi"], one["ocean"]["tra_loi"]) == ("Câu trả lời thử.[1]", "Câu trả lời thử, bản đã sửa.")
    assert one["nhap"]["diem"]["tien_cham"] > 0 == two["nhap"]["diem"]["tien_cham"]
    assert one["nhap"]["tien"] < one["ocean"]["tien"]

    # Giám khảo không thấy tên hệ thống và số trích dẫn
    answers = [k["messages"][0]["content"].split("<cau_tra_loi>")[1] for k in client.judged]
    assert not any("OCEAN" in a or "[1]" in a for a in answers)

    report = ea.markdown_report(CASES, data)
    assert "| Đủ ý (nêu được ý chuẩn) | 12/43 (28%) | 12/43 (28%) | 12/43 (28%) |" in report and "đạt 0/8" in report
    page = ea.hand_sheet(CASES, data)
    sheet = json.loads(re.search(r'id="du-lieu">(.*?)</script>', page, re.S)[1])
    assert len(sheet["muc"]) == 10 and sum(m["he_thong"] == "OCEAN" for m in sheet["muc"]) == 5


def test_stop_after_trial_then_resume_without_paying_twice(settings, knowledge, tmp_path):
    client = ScriptedClaude()
    assert run(client, settings, knowledge, tmp_path, confirm=lambda: False) is None
    saved = json.loads((tmp_path / "ket_qua.json").read_text(encoding="utf-8"))
    assert [k for k, r in saved["cau"].items() if r] == ["1", "19"]
    first = client.asked
    run(client, settings, knowledge, tmp_path)
    again = ScriptedClaude()
    run(again, settings, knowledge, tmp_path)
    assert client.asked - first == 11 * 3 + 7 * 2  # OCEAN gọi 2 lần (tra kho rồi trả lời), Claude 1 lần
    assert again.asked == 0 and again.judged == []


def test_judge_retries_then_skips_only_that_case(settings, knowledge, tmp_path):
    ev = ea.Evaluator(settings, ScriptedClaude(bad_judge_replies=2), ea.DEFAULT_JUDGE, knowledge)
    graded = asyncio.run(ev.grade_points(CASES[0], "Câu trả lời thử"))
    assert graded["y_chuan"][0]["dat"] and graded["usage_cham"]["api_calls"] == 3
    ev = ea.Evaluator(settings, ScriptedClaude(bad_judge_replies=3), ea.DEFAULT_JUDGE, knowledge)
    with pytest.raises(ea.JudgeError):
        asyncio.run(ev.grade_points(CASES[0], "Câu trả lời thử"))


def test_changing_the_model_starts_over_but_keeps_the_old_file(settings, knowledge, tmp_path):
    run(ScriptedClaude(), settings, knowledge, tmp_path)
    other = settings.model_copy(update={"claude_model": "claude-sonnet-5"})
    client = ScriptedClaude()
    run(client, other, knowledge, tmp_path)
    assert client.asked > 0 and len(list(tmp_path.glob("ket_qua_cu_*.json"))) == 1
