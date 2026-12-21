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

        r = http.post("/api/chat", json={"message": "Xin chào"})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        events = parse_sse(r.text)
        assert events[-1]["type"] == "done"
        sid = events[-1]["session_id"]

        sessions = http.get("/api/sessions").json()
        assert sessions[0]["id"] == sid and sessions[0]["title"] == "Xin chào"
        detail = http.get(f"/api/sessions/{sid}").json()
        assert detail["turns"][0]["answer"].startswith("Chào bạn")

        # Hồ sơ sức khoẻ
        assert http.put("/api/profile", json={"values": {"age": "35", "allergies": "tôm"}}).status_code == 200
        assert http.get("/api/profile").json()["values"] == {"age": "35", "allergies": "tôm"}
        assert http.put("/api/profile", json={"values": {"age": ""}}).json()["values"] == {"allergies": "tôm"}
        assert http.put("/api/profile", json={"values": {"hack": "x"}}).status_code == 422
        http.delete("/api/profile")
        assert http.get("/api/profile").json()["values"] == {}

        # Kho tri thức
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

        http.delete(f"/api/sessions/{sid}")
        assert http.get(f"/api/sessions/{sid}").status_code == 404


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
        assert http.get("/api/auth/me", headers=h).json() == {"username": "binh"}

        # dữ liệu tách biệt giữa người dùng
        http.put("/api/profile", json={"values": {"age": "40"}}, headers=h)
        other = http.post("/api/auth/register", json={"username": "chi", "password": "bimat456"}).json()["token"]
        h2 = {"Authorization": f"Bearer {other}"}
        assert http.get("/api/profile", headers=h2).json()["values"] == {}
        sid = http.app.state.svc.memory.create_session(http.app.state.svc.auth.user_for_token(ok.json()["token"]).id)
        assert http.get(f"/api/sessions/{sid}", headers=h2).status_code == 404
        assert http.post("/api/chat", json={"message": "hi", "session_id": sid}, headers=h2).status_code == 404

        http.post("/api/auth/logout", headers=h)
        assert http.get("/api/auth/me", headers=h).status_code == 401

        # sai quá nhiều lần -> tạm khoá
        for _ in range(5):
            http.post("/api/auth/login", json={"username": "chi", "password": "sai"})
        locked = http.post("/api/auth/login", json={"username": "chi", "password": "bimat456"})
        assert locked.status_code == 429
