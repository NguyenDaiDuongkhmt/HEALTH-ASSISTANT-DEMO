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
