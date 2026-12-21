import json

from app.agent.guardrails import check_input
from app.agent.tools import SymptomInput, ToolRegistry, assess_urgency, bmi, energy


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
