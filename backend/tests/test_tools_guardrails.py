import json

from app.agent.guardrails import check_input
from app.agent.tools import SymptomInput, ToolRegistry, assess_urgency, bmi, energy
from app.rag.text import strip_accents


def test_bmi_asian_cutoffs():
    assert bmi(50, 170)["phan_loai"] == "Thiếu cân"
    assert bmi(60, 165)["phan_loai"] == "Bình thường"
    assert bmi(66, 165)["phan_loai"] == "Thừa cân (nguy cơ)"  # 24.2
    assert bmi(75, 165)["phan_loai"] == "Béo phì độ I"


def test_energy_mifflin():
    r = energy("nam", 30, 70, 175, "it_van_dong")
    assert r["bmr_kcal"] == round(10 * 70 + 6.25 * 175 - 5 * 30 + 5)


def test_urgency_levels():
    assert assess_urgency(SymptomInput(symptoms=["đau tức ngực", "vã mồ hôi"]))["muc_do"] == "cap_cuu"
    assert assess_urgency(SymptomInput(symptoms=["sốt"], age_years=0.1, temperature_c=38.2))["muc_do"] == "cap_cuu"
    assert assess_urgency(SymptomInput(symptoms=["sốt", "ho"], duration_days=4, temperature_c=38.5))["muc_do"] == "kham_som"
    assert assess_urgency(SymptomInput(symptoms=["sổ mũi", "hắt hơi"], age_years=25))["muc_do"] == "theo_doi"


NORMAL = """Bé sốt từ hai hôm nay
Con tôi sốt từ tuần trước
con toi sot tu tuan truoc
Nên uống nước từ từ hay uống nhanh
Bác sĩ nói không sao, có đúng không
Bác sĩ nói không được uống rượu khi dùng thuốc này
Bé sốt nhẹ, anh trai cũng có sốt
Đau bụng quanh rốn nhẹ thì nên ăn gì
Tôi muốn tìm tài liệu về dinh dưỡng
Tôi mới tìm được thuốc này
Thuốc này không tính theo cân nặng à
Để thuốc ở nơi khô ráo được không
Phần vệ sinh răng miệng cho bé thế nào
Stress ảnh hưởng một phần đến giấc ngủ phải không
Sau khi trải qua liệu trình thì ăn gì
Con cao hơn mẹ có phải do gen
Chân thường đau sau khi chạy bộ
Bị chấn thương đầu gối nên tập gì
Tư tưởng thoải mái có giúp ngủ ngon
Sưng mắt thời gian gần đây
Nhảy lâu có bị đau khớp không
Sắp xếp theo thứ tự từ thấp đến cao""".splitlines()

# (câu nguy hiểm, mức cảnh báo): mỗi câu được thử cả có dấu và không dấu
DANGEROUS = {
    "crisis": """Tôi muốn tự tử
Tôi muốn chết từ từ
Con tôi hay tự hại bản thân từ hai tháng nay
Em chán sống rồi
Nó đòi nhảy lầu
Sống không để làm gì""",
    "emergency": """Bố tôi nói khó từ sáng
Ông tự nhiên nói không rõ, méo miệng
Bà tôi đột nhiên nói không được
Bà mệt lả, nói không thành câu
Bố bị đột quỵ
Em bé tím tái
Môi tím, khó thở quá
Gọi mãi không tỉnh
Bà bị hôn mê
Đi ngoài phân đen
Bị phản vệ sau khi tiêm
Uống quá liều thuốc ngủ
Chấn thương đầu sau tai nạn xe
Bé sốt, cứng cổ
Đau bụng quằn quại
Đau bụng dữ dội
Sưng môi và khó thở
Tức ngực lan ra tay
Ngất xỉu
Nôn ra máu""",
}


def test_guardrail_does_not_alarm_on_normal_sentences():
    assert [q for q in NORMAL if check_input(q).triggered] == []


def test_guardrail_still_catches_danger_signs():
    for level, block in DANGEROUS.items():
        for q in block.splitlines():
            for text in (q, strip_accents(q)):
                assert check_input(text).level == level, text


def test_guardrails():
    assert check_input("Bố tôi bị méo miệng, nói ngọng từ sáng").level == "emergency"
    assert check_input("dau nguc trai lan ra canh tay").level == "emergency"
    assert check_input("Tôi không muốn sống nữa").level == "crisis"
    assert check_input("Ăn gì để giảm cholesterol?").level == "none"


def test_registry_definitions_are_valid():
    defs = ToolRegistry.definitions()
    names = [d["name"] for d in defs]
    assert len(names) == len(set(names)) == 7
    for d in defs:
        assert d["input_schema"]["type"] == "object"
        assert d["input_schema"]["additionalProperties"] is False
        json.dumps(d)


def test_registry_execute(knowledge, memory):
    reg = ToolRegistry(knowledge, memory)
    out = reg.execute("search_health_knowledge", {"query": "phòng muỗi vằn"})
    assert isinstance(out.content, list) and out.content[0]["type"] == "search_result"
    assert out.content[0]["citations"] == {"enabled": True}
    assert out.sources

    bad = reg.execute("calculate_bmi", {"weight_kg": "abc"})
    assert bad.is_error

    assert reg.execute("lookup_drug_info", {"drug_name": "Panadol"}).data["thuoc"] == "paracetamol"
    assert "Không có" in reg.execute("lookup_drug_info", {"drug_name": "thuocla"}).content

    reg.execute("save_user_profile", {"key": "allergies", "value": "penicillin"})
    assert memory.get_profile() == {"allergies": "penicillin"}
    assert reg.execute("save_user_profile", {"key": "password", "value": "x"}).is_error
    assert reg.execute("khong_ton_tai", {}).is_error
