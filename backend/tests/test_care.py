"""Sổ khám bệnh, trích thông tin từ câu nói, xác minh email và bộ nhắc lịch qua email."""

import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from app.main import create_app

from .fakes import FakeClient

TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def login(http, name="an_nguyen"):
    token = http.post("/api/auth/register", json={"username": name, "password": "matkhau1"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


VISIT = {
    "visit_date": "2026-12-21",
    "place": "BV Nhi Đồng 1",
    "reason": "Viêm họng",
    "followup_date": "2026-12-30",
    "medications": [
        {"name": "Amoxicillin", "dose": "1 viên", "times": ["19:00", "7:00"], "meal": "Sau ăn", "days": 7},
        {"name": "", "dose": "5 viên/ngày", "times": []},
    ],
}


def test_visits_crud_and_ownership(settings):
    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        h = login(http)
        pid = http.post("/api/patients", json={"name": "Bé Na", "relation": "child"}, headers=h).json()["id"]
        r = http.post(f"/api/patients/{pid}/visits", json=VISIT, headers=h)
        assert r.status_code == 201, r.text
        v = r.json()
        amox = v["medications"][0]
        assert amox["times"] == ["07:00", "19:00"]  # chuẩn hoá và sắp xếp giờ
        assert amox["start_date"] == "2026-12-21" and amox["end_date"] == "2026-12-27"
        assert v["medications"][1]["end_date"] == ""  # không ghi số ngày

        # dữ liệu sai
        bad = {**VISIT, "followup_date": "2026-12-01"}
        assert http.post(f"/api/patients/{pid}/visits", json=bad, headers=h).status_code == 422
        bad = {**VISIT, "medications": [{"name": "X", "times": ["25:00"]}]}
        assert http.post(f"/api/patients/{pid}/visits", json=bad, headers=h).status_code == 422

        # sửa: thay toàn bộ đơn thuốc
        upd = {**VISIT, "medications": [{"name": "Paracetamol", "dose": "1 viên", "times": ["08:00"], "days": 3}]}
        assert [m["name"] for m in http.put(f"/api/visits/{v['id']}", json=upd, headers=h).json()["medications"]] == ["Paracetamol"]
        assert len(http.get(f"/api/patients/{pid}/visits", headers=h).json()["visits"]) == 1

        # người khác không xem / sửa / xoá được
        h2 = login(http, "chi_tran")
        assert http.get(f"/api/patients/{pid}/visits", headers=h2).status_code == 404
        assert http.put(f"/api/visits/{v['id']}", json=VISIT, headers=h2).status_code == 404
        assert http.delete(f"/api/visits/{v['id']}", headers=h2).status_code == 404

        # xoá hồ sơ -> xoá luôn sổ khám
        http.delete(f"/api/patients/{pid}", headers=h)
        assert http.app.state.svc.memory.get_visit(v["id"]) is None


def test_parse_visit_text_returns_clean_draft(settings):
    client = FakeClient([])
    client.create_replies.append(json.dumps({
        "visit_date": "2026-12-21", "place": "", "reason": "", "notes": "",
        "followup_date": "2026-12-30", "followup_time": "9h",  # giờ sai định dạng -> bỏ
        "medications": [{"name": "", "dose": "5 viên/ngày", "times": [], "meal": "", "days": 0, "note": ""},
                        {"name": "", "dose": "", "times": [], "meal": "", "days": 0, "note": ""}],  # rỗng -> bỏ
        "questions": ["Uống 5 viên chia vào những giờ nào?"],
    }))
    with TestClient(create_app(settings, client=client)) as http:
        h = login(http)
        pid = http.post("/api/patients", json={"name": "Dương", "relation": "self"}, headers=h).json()["id"]
        text = "ngày 21/12 khám bệnh, lịch uống thuốc mỗi ngày 5 viên, hẹn tái khám vào ngày 30/12"
        r = http.post(f"/api/patients/{pid}/visits/parse", json={"text": text}, headers=h)
        assert r.status_code == 200, r.text
        d = r.json()["draft"]
        assert d["visit_date"] == "2026-12-21" and d["followup_date"] == "2026-12-30" and d["followup_time"] == ""
        assert [m["dose"] for m in d["medications"]] == ["5 viên/ngày"]
        assert d["questions"]

        req = client.created[-1]
        assert req["output_config"]["format"]["type"] == "json_schema"
        assert text in req["messages"][0]["content"] and "Dương" in req["messages"][0]["content"]
        assert http.get("/api/patients/" + pid + "/visits", headers=h).json()["visits"] == []  # chưa lưu gì


def test_email_verification(settings):
    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        h = login(http)
        svc = http.app.state.svc
        assert http.get("/api/account/notifications", headers=h).json()["email"] == ""
        assert http.post("/api/account/email", json={"email": "khong-hop-le"}, headers=h).status_code == 422

        r = http.post("/api/account/email", json={"email": "an@gmail.com"}, headers=h)
        assert r.status_code == 200 and r.json()["pending_email"] == "an@gmail.com"
        mail = svc.mailer.outbox[-1]
        code = mail.subject.split(": ")[1]
        assert mail.to == "an@gmail.com" and code.isdigit() and len(code) == 6
        assert code in mail.body and code in mail.html
        assert 0 < r.json()["resend_after"] <= 60
        # gửi lại ngay -> phải đợi
        assert http.post("/api/account/email", json={"email": "an@gmail.com"}, headers=h).status_code == 429
        # chưa xác minh thì chưa dùng để nhắc
        assert svc.auth.notify_targets() == {}

        wrong = "000000" if code != "000000" else "111111"
        assert http.post("/api/account/email/verify", json={"code": wrong}, headers=h).status_code == 422
        r = http.post("/api/account/email/verify", json={"code": code}, headers=h)
        assert r.status_code == 200 and r.json()["email"] == "an@gmail.com" and r.json()["pending_email"] == ""
        assert http.post("/api/account/email/verify", json={"code": code}, headers=h).status_code == 410  # dùng 1 lần

        r = http.put("/api/account/notifications", json={"notify_meds": False, "notify_followups": True}, headers=h)
        assert r.json()["notify_meds"] is False
        assert http.post("/api/account/notifications/test", headers=h).status_code == 200
        assert http.delete("/api/account/email", headers=h).json()["email"] == ""


def test_otp_sending_is_limited(settings, monkeypatch):
    """Link web là công khai: không để ai lợi dụng Gmail của chủ web gửi thư hàng loạt."""
    from app import auth as auth_module

    clock = [1_800_000_000.0]
    monkeypatch.setattr(auth_module.time, "time", lambda: clock[0])
    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        h = login(http)
        send = lambda: http.post("/api/account/email", json={"email": "an@gmail.com"}, headers=h).status_code  # noqa: E731
        assert send() == 200
        http.delete("/api/account/email", headers=h)
        assert send() == 429  # gỡ email không làm mất thời gian chờ
        for _ in range(auth_module.EMAIL_CODES_PER_DAY - 1):
            clock[0] += 61
            assert send() == 200
        clock[0] += 61
        assert send() == 429  # hết lượt trong ngày
        clock[0] += 24 * 3600
        assert send() == 200


def test_setup_gmail_saves_only_after_a_successful_send(tmp_path, monkeypatch):
    from app.notify import Mailer, MailError
    from scripts import setup_gmail

    env = tmp_path / ".env"
    env.write_text("\ufeffANTHROPIC_API_KEY=khoa\r\nSMTP_USERNAME=\r\nSMTP_PASSWORD=\r\n# ghi chú\r\n", encoding="utf-8", newline="")
    before = env.read_bytes()
    monkeypatch.setattr(setup_gmail, "ENV_FILE", env)
    monkeypatch.setattr("builtins.input", lambda _="": "gui@gmail.com")
    passwords = iter(["sai", "aaaa bbbb cccc dddd", "abcd efgh ijkl mnop"])
    monkeypatch.setattr(setup_gmail, "getpass", lambda _="": next(passwords))

    async def send(self, to, subject, body, html=""):
        if self._password() == "aaaabbbbccccdddd":
            assert env.read_bytes() == before
            raise MailError("Gmail từ chối đăng nhập.")

    monkeypatch.setattr(Mailer, "send", send)
    assert setup_gmail.main() == 0
    lines = env.read_text(encoding="utf-8").splitlines()
    assert lines[:4] == ["ANTHROPIC_API_KEY=khoa", "SMTP_USERNAME=gui@gmail.com", "SMTP_PASSWORD=abcdefghijklmnop", "# ghi chú"]
    assert "SMTP_HOST=smtp.gmail.com" in lines


def test_reminders_are_sent_once_at_the_right_time(settings):
    import asyncio

    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        h = login(http)
        svc = http.app.state.svc
        uid = svc.auth.user_for_token(h["Authorization"][7:]).id
        _, code = svc.auth.start_email_verification(uid, "an@gmail.com")
        svc.auth.verify_email(uid, code)
        pid = http.post("/api/patients", json={"name": "Bé Na", "relation": "child"}, headers=h).json()["id"]
        pid2 = http.post("/api/patients", json={"name": "Bố", "relation": "parent"}, headers=h).json()["id"]
        http.post(f"/api/patients/{pid}/visits", json=VISIT, headers=h)
        http.post(f"/api/patients/{pid2}/visits", json={
            "visit_date": "2026-12-20", "medications": [{"name": "Amlodipine", "dose": "5 mg", "times": ["07:00"]}],
        }, headers=h)
        # tài khoản khác chưa có email -> không nhận gì
        h2 = login(http, "chi_tran")
        p3 = http.post("/api/patients", json={"name": "Chi", "relation": "self"}, headers=h2).json()["id"]
        http.post(f"/api/patients/{p3}/visits", json=VISIT, headers=h2)

        tick = lambda *dt: asyncio.run(svc.reminders.tick(datetime(*dt, tzinfo=TZ)))  # noqa: E731
        box = svc.mailer.outbox
        svc.mailer.outbox.clear()

        assert tick(2026, 12, 22, 6, 59) == 0
        assert tick(2026, 12, 22, 7, 0) == 1  # một email gom cả Bé Na và Bố
        assert "Amoxicillin" in box[-1].body and "Amlodipine" in box[-1].body and box[-1].to == "an@gmail.com"
        assert tick(2026, 12, 22, 7, 5) == 0  # không gửi trùng
        assert tick(2026, 12, 22, 19, 40) == 0  # trễ quá 30 phút thì bỏ qua
        assert tick(2026, 12, 28, 7, 0) == 1 and "Amoxicillin" not in box[-1].body  # hết 7 ngày uống

        # tái khám 30/12: ngày 29 lúc 8:00 và sáng ngày 30
        assert tick(2026, 12, 29, 7, 10) == 1 and "Amlodipine" in box[-1].body  # chưa tới giờ nhắc tái khám
        assert tick(2026, 12, 29, 8, 0) == 1 and "Ngày mai" in box[-1].body and "Bé Na" in box[-1].subject
        assert tick(2026, 12, 29, 20, 0) == 0
        assert tick(2026, 12, 30, 6, 30) == 1 and "Hôm nay" in box[-1].body

        # tắt nhắc thuốc
        svc.auth.set_notify_prefs(uid, False, True)
        assert tick(2027, 1, 2, 7, 0) == 0


def test_chat_tool_reads_care_records(settings):
    from app.agent.tools import ToolRegistry

    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        h = login(http)
        pid = http.post("/api/patients", json={"name": "Bé Na", "relation": "child"}, headers=h).json()["id"]
        tools: ToolRegistry = http.app.state.svc.tools
        assert "chưa có" in tools.execute("get_care_records", {}, user_id=pid).content
        today = date.today().isoformat()
        http.post(f"/api/patients/{pid}/visits", json={
            "visit_date": today, "followup_date": "2099-01-01",
            "medications": [{"name": "Siro ho", "dose": "5 ml", "times": ["08:00"], "days": 5}],
        }, headers=h)
        out = tools.execute("get_care_records", {}, user_id=pid)
        data = json.loads(out.content)
        assert data["thuoc_dang_dung"][0]["name"] == "Siro ho"
        assert data["tai_kham_sap_toi"][0]["date"] == "2099-01-01"


def test_smtp_errors_are_explained(settings, monkeypatch):
    import smtplib

    settings.smtp_username, settings.smtp_password = "gui@gmail.com", "sai-mat-khau"
    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        h = login(http)

        class RejectLogin:
            def __init__(self, *a, **k): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def starttls(self, **k): pass
            def login(self, u, p): raise smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")

        monkeypatch.setattr(smtplib, "SMTP", RejectLogin)
        r = http.post("/api/account/email", json={"email": "an@gmail.com"}, headers=h)
        assert r.status_code == 502 and "Mật khẩu ứng dụng" in r.json()["detail"]
        assert http.get("/api/account/notifications", headers=h).json()["pending_email"] == ""  # mã bị huỷ

        class NoNetwork(RejectLogin):
            def __init__(self, *a, **k): raise TimeoutError("timed out")

        monkeypatch.setattr(smtplib, "SMTP", NoNetwork)
        r = http.post("/api/account/email", json={"email": "an@gmail.com"}, headers=h)
        assert r.status_code == 502 and "Không kết nối được tới smtp.gmail.com" in r.json()["detail"]


def test_parse_without_api_key_gives_clear_error(settings):
    """Không có khoá API: SDK ném TypeError lúc gửi request; API phải báo lỗi rõ ràng thay vì 500."""

    class NoKeyClient(FakeClient):
        def __init__(self):
            super().__init__([])

            async def create(**kwargs):
                raise TypeError('"Could not resolve authentication method. Expected one of api_key, auth_token"')

            self.beta.messages.create = create
            self.messages.create = create

    with TestClient(create_app(settings, client=NoKeyClient())) as http:
        h = login(http)
        pid = http.post("/api/patients", json={"name": "An", "relation": "self"}, headers=h).json()["id"]
        r = http.post(f"/api/patients/{pid}/visits/parse", json={"text": "ngày 21/12 đi khám"}, headers=h)
        assert r.status_code == 502 and "ANTHROPIC_API_KEY" in r.json()["detail"]


def test_invite_code_and_daily_ai_limit(settings):
    settings.signup_code, settings.daily_ai_limit = "UIT2026", 2
    client = FakeClient([])
    client.create_replies.extend(['{"visit_date": "", "medications": [], "questions": []}'] * 3)
    with TestClient(create_app(settings, client=client)) as http:
        assert http.get("/api/auth/config").json() == {"invite_required": True}
        body = {"username": "an_nguyen", "password": "matkhau1"}
        assert http.post("/api/auth/register", json=body).status_code == 403
        assert http.post("/api/auth/register", json={**body, "invite_code": "sai"}).status_code == 403
        r = http.post("/api/auth/register", json={**body, "invite_code": "UIT2026"})
        assert r.status_code == 201
        h = {"Authorization": f"Bearer {r.json()['token']}"}
        pid = http.post("/api/patients", json={"name": "An", "relation": "self"}, headers=h).json()["id"]
        codes = [http.post(f"/api/patients/{pid}/visits/parse", json={"text": "ngày 21/12 đi khám"}, headers=h).status_code
                 for _ in range(3)]
        assert codes == [200, 200, 429]
        r = http.post("/api/chat", json={"message": "chào", "patient_id": pid}, headers=h)
        assert r.status_code == 429 and "hết 2 lượt" in r.json()["detail"]
