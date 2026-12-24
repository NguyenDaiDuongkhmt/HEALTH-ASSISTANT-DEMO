import json

from fastapi.testclient import TestClient

from app.main import create_app

from .fakes import FakeClient, message


def parse_sse(text: str) -> list[dict]:
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


def test_api_end_to_end(settings):
    client = FakeClient([message([{"type": "text", "text": "Chào bạn, tôi có thể giúp gì?"}])])
    app = create_app(settings, client=client)
    with TestClient(app) as http:
        assert http.get("/api/health").json()["chunks"] > 100
        assert http.get("/api/sessions").status_code == 401  # chưa đăng nhập
        token = http.post("/api/auth/register", json={"username": "an_nguyen", "password": "matkhau1"}).json()["token"]
        http.headers["Authorization"] = f"Bearer {token}"
        assert http.get("/api/auth/me").json()["is_admin"] is False  # đăng ký qua web: người dùng thường

        # Tạo hồ sơ (như sau khi hoàn tất các câu hỏi khi tạo hồ sơ)
        assert http.get("/api/patients").json()["patients"] == []
        r = http.post("/api/patients", json={"name": "Bé Na", "relation": "child",
                                              "values": {"sex": "Nữ", "birth_date": "2023-05-10"}})
        assert r.status_code == 201
        pid = r.json()["id"]
        assert http.post("/api/patients", json={"name": "X", "relation": "self", "values": {"birth_date": "2999-01-01"}}).status_code == 422
        assert http.post("/api/patients", json={"name": "X", "relation": "boss"}).status_code == 422

        r = http.post("/api/chat", json={"message": "Xin chào", "patient_id": pid})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        events = parse_sse(r.text)
        assert events[-1]["type"] == "done"
        sid = events[-1]["session_id"]

        sessions = http.get("/api/sessions", params={"patient_id": pid}).json()
        assert sessions[0]["id"] == sid and sessions[0]["title"] == "Xin chào"
        detail = http.get(f"/api/sessions/{sid}").json()
        assert detail["turns"][0]["answer"].startswith("Chào bạn")

        # Claude được cho biết đang tư vấn cho ai
        sys_notes = [m["content"] for m in client.requests[0]["messages"] if m["role"] == "system"]
        assert "Bé Na (con của người dùng)" in sys_notes[0] and "Tuổi hiện tại" in sys_notes[0]

        # Thông tin sức khoẻ của hồ sơ
        prof = f"/api/patients/{pid}/profile"
        assert http.put(prof, json={"values": {"allergies": "tôm"}}).status_code == 200
        assert http.get(prof).json()["values"] == {"sex": "Nữ", "birth_date": "2023-05-10", "allergies": "tôm"}
        assert http.put(prof, json={"values": {"allergies": ""}}).json()["values"] == {"sex": "Nữ", "birth_date": "2023-05-10"}
        assert http.put(prof, json={"values": {"hack": "x"}}).status_code == 422
        http.delete(prof)
        assert http.get(prof).json()["values"] == {}
        assert http.patch(f"/api/patients/{pid}", json={"name": "Na"}).json()["name"] == "Na"

        # Kho tri thức: chỉ tài khoản quản trị tạo sẵn (ADMIN_USERNAME/ADMIN_PASSWORD) mới quản lý được
        assert http.get("/api/knowledge/documents").status_code == 403
        user_auth = http.headers["Authorization"]
        admin = http.post("/api/auth/login", json={"username": "quantri", "password": "matkhau-quantri"}).json()
        http.headers["Authorization"] = f"Bearer {admin['token']}"
        assert http.get("/api/auth/me").json() == {"username": "quantri", "is_admin": True, "knowledge_base": True}
        docs = http.get("/api/knowledge/documents").json()
        assert len(docs["documents"]) == 20
        hits = http.post("/api/knowledge/search", json={"query": "hen phế quản", "mode": "hybrid"}).json()
        assert hits[0]["doc_id"] == "hen-phe-quan"

        md = "---\ntitle: Viêm kết mạc\ncategory: chung\n---\n# Viêm kết mạc\n## Triệu chứng\nĐau mắt đỏ, nhiều ghèn.\n"
        up = http.post("/api/knowledge/upload", files={"file": ("viem ket mac.md", md.encode(), "text/markdown")})
        assert up.status_code == 200 and up.json()["doc_id"] == "viem-ket-mac"
        hits = http.post("/api/knowledge/search", json={"query": "đau mắt đỏ ghèn"}).json()
        assert hits[0]["doc_id"] == "viem-ket-mac"
        assert http.post("/api/knowledge/upload", files={"file": ("x.exe", b"x")}).status_code == 415
        assert http.delete("/api/knowledge/documents/viem-ket-mac").json()["removed_chunks"] == 1
        assert not (settings.knowledge_dir / "viem-ket-mac.md").exists()
        http.headers["Authorization"] = user_auth

        http.delete(f"/api/sessions/{sid}")
        assert http.get(f"/api/sessions/{sid}").status_code == 404

        # Xoá hồ sơ xoá luôn lịch sử
        http.post("/api/chat", json={"message": "Chào lần nữa", "patient_id": pid})
        assert http.delete(f"/api/patients/{pid}").status_code == 200
        assert http.get("/api/patients").json()["patients"] == []
        assert http.get("/api/sessions", params={"patient_id": pid}).status_code == 404


def test_index_persists_between_restarts(settings):
    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        n = http.get("/api/health").json()["chunks"]
    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        assert http.get("/api/health").json()["chunks"] == n


def test_auth_flow(settings):
    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        r = http.post("/api/auth/register", json={"username": "binh", "password": "bimat123"})
        assert r.status_code == 201
        token = r.json()["token"]

        # trùng tên (không phân biệt hoa thường) -> 409, yêu cầu chọn tên khác
        dup = http.post("/api/auth/register", json={"username": "BINH", "password": "khac1234"})
        assert dup.status_code == 409 and "đã tồn tại" in dup.json()["detail"]
        assert http.get("/api/auth/check-username", params={"username": "Binh"}).json() == {"available": False}
        assert http.get("/api/auth/check-username", params={"username": "chi"}).json() == {"available": True}

        assert http.post("/api/auth/register", json={"username": "a b", "password": "bimat123"}).status_code == 422
        assert http.post("/api/auth/register", json={"username": "chi", "password": "123"}).status_code == 422

        # mật khẩu chỉ được lưu dưới dạng băm scrypt có salt
        app_db = http.app.state.svc.auth._conn
        stored = app_db.execute("SELECT password_hash FROM users WHERE username='binh'").fetchone()[0]
        assert "bimat123" not in stored and stored.startswith("scrypt$")
        assert app_db.execute("SELECT count(*) FROM auth_tokens WHERE token_hash=?", (token,)).fetchone()[0] == 0

        assert http.post("/api/auth/login", json={"username": "binh", "password": "sai"}).status_code == 401
        assert http.post("/api/auth/login", json={"username": "khongco", "password": "x"}).status_code == 401
        ok = http.post("/api/auth/login", json={"username": "binh", "password": "bimat123"})
        assert ok.status_code == 200
        h = {"Authorization": f"Bearer {ok.json()['token']}"}
        assert http.get("/api/auth/me", headers=h).json() == {"username": "binh", "is_admin": False, "knowledge_base": True}

        # người dùng thường không quản lý được kho tri thức
        assert http.get("/api/knowledge/documents", headers=h).status_code == 403
        assert http.post("/api/knowledge/search", json={"query": "sốt"}, headers=h).status_code == 403
        assert http.post("/api/knowledge/upload", files={"file": ("a.md", b"# A")}, headers=h).status_code == 403
        assert http.delete("/api/knowledge/documents/hen-phe-quan", headers=h).status_code == 403
        assert http.post("/api/knowledge/reindex", headers=h).status_code == 403

        # dữ liệu tách biệt giữa các tài khoản
        pid = http.post("/api/patients", json={"name": "Bình", "relation": "self"}, headers=h).json()["id"]
        other = http.post("/api/auth/register", json={"username": "chi", "password": "bimat456"}).json()["token"]
        h2 = {"Authorization": f"Bearer {other}"}
        assert http.get("/api/patients", headers=h2).json()["patients"] == []
        assert http.get(f"/api/patients/{pid}/profile", headers=h2).status_code == 404
        assert http.delete(f"/api/patients/{pid}", headers=h2).status_code == 404
        assert http.post("/api/chat", json={"message": "hi", "patient_id": pid}, headers=h2).status_code == 404
        sid = http.app.state.svc.memory.create_session(pid)
        assert http.get(f"/api/sessions/{sid}", headers=h2).status_code == 404
        pid2 = http.post("/api/patients", json={"name": "Chi", "relation": "self"}, headers=h2).json()["id"]
        assert http.post("/api/chat", json={"message": "hi", "patient_id": pid2, "session_id": sid}, headers=h2).status_code == 404

        http.post("/api/auth/logout", headers=h)
        assert http.get("/api/auth/me", headers=h).status_code == 401

        # sai quá nhiều lần -> tạm khoá
        for _ in range(5):
            http.post("/api/auth/login", json={"username": "chi", "password": "sai"})
        locked = http.post("/api/auth/login", json={"username": "chi", "password": "bimat456"})
        assert locked.status_code == 429


def test_concurrent_requests_do_not_mix_results(settings):
    """Trình duyệt gọi nhiều API cùng lúc; kết quả truy vấn SQLite không được lẫn vào nhau."""
    from concurrent.futures import ThreadPoolExecutor

    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        token = http.post("/api/auth/register", json={"username": "an_nguyen", "password": "matkhau1"}).json()["token"]
        h = {"Authorization": f"Bearer {token}"}
        pid = http.post("/api/patients", json={"name": "An", "relation": "self"}, headers=h).json()["id"]
        calls = [("/api/auth/me", None), ("/api/patients", None), ("/api/sessions", {"patient_id": pid}),
                 (f"/api/patients/{pid}/profile", None)] * 50
        with ThreadPoolExecutor(16) as pool:
            codes = list(pool.map(lambda c: http.get(c[0], params=c[1], headers=h).status_code, calls))
        assert set(codes) == {200}


def test_admin_account_is_precreated_and_cannot_be_claimed(settings):
    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        # không ai đăng ký được tên quản trị viên (kể cả khác hoa thường)
        for name in ("quantri", "QuanTri"):
            r = http.post("/api/auth/register", json={"username": name, "password": "doanbua123"})
            assert r.status_code == 409
        assert http.post("/api/auth/login", json={"username": "quantri", "password": "doanbua123"}).status_code == 401
        db = http.app.state.svc.auth._conn
        assert db.execute("SELECT count(*) FROM users WHERE is_admin=1").fetchone()[0] == 1

    # đổi mật khẩu trong .env rồi khởi động lại -> mật khẩu cũ hết hiệu lực
    settings.admin_password = "matkhau-moi-123"
    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        assert http.post("/api/auth/login", json={"username": "quantri", "password": "matkhau-quantri"}).status_code == 401
        assert http.post("/api/auth/login", json={"username": "quantri", "password": "matkhau-moi-123"}).status_code == 200

    # bỏ cấu hình quản trị -> không còn ai có quyền
    settings.admin_username, settings.admin_password = "", ""
    with TestClient(create_app(settings, client=FakeClient([]))) as http:
        tok = http.post("/api/auth/login", json={"username": "quantri", "password": "matkhau-moi-123"}).json()["token"]
        h = {"Authorization": f"Bearer {tok}"}
        assert http.get("/api/auth/me", headers=h).json()["is_admin"] is False
        assert http.get("/api/knowledge/documents", headers=h).status_code == 403
