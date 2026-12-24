"""API của OCEAN (FastAPI).

Chạy:  uvicorn app.main:app --reload --port 8000
Tài liệu API tự động: http://localhost:8000/docs
"""

from __future__ import annotations

import hmac
import json
import logging
import re
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent.orchestrator import HealthAgent
from .agent.tools import ToolRegistry
from .auth import AuthError, AuthStore, User
from .care import ParseError, VisitIn, parse_visit_text
from .config import BACKEND_DIR, Settings, get_settings
from .memory.store import PROFILE_KEYS, MemoryStore
from .notify import Mailer, MailError, ReminderService
from .rag.embeddings import build_embedder
from .rag.ingest import SUPPORTED, chunk_document, read_document
from .rag.store import KnowledgeStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("health-assistant")


# ------------------------------------------------------------- request models
RELATIONS = {
    "self": "Bản thân",
    "child": "Con",
    "parent": "Bố/Mẹ",
    "spouse": "Vợ/Chồng",
    "grandparent": "Ông/Bà",
    "sibling": "Anh/Chị/Em",
    "other": "Người thân khác",
}
Relation = Literal["self", "child", "parent", "spouse", "grandparent", "sibling", "other"]
MAX_PATIENTS = 20


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    patient_id: str
    session_id: str | None = None


class PatientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    relation: Relation
    values: dict[str, str] = {}


class PatientUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    relation: Relation | None = None


class ProfileUpdate(BaseModel):
    values: dict[str, str]


class Credentials(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class Registration(Credentials):
    invite_code: str = Field(default="", max_length=128)


class ParseRequest(BaseModel):
    text: str = Field(min_length=3, max_length=2000)


class EmailRequest(BaseModel):
    email: str = Field(max_length=254)


class CodeRequest(BaseModel):
    code: str = Field(max_length=12)


class NotifyPrefs(BaseModel):
    notify_meds: bool
    notify_followups: bool


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    top_k: int = Field(default=5, ge=1, le=20)
    mode: Literal["hybrid", "dense", "sparse"] = "hybrid"


class Services:
    def __init__(self, settings: Settings, client=None, in_memory: bool = False):
        self.settings = settings
        self.knowledge = self._open_knowledge(settings, in_memory) if settings.knowledge_base_enabled else None
        self.memory = MemoryStore(":memory:" if in_memory else settings.database_path)
        self.auth = AuthStore(":memory:" if in_memory else settings.database_path, scrypt_n=settings.auth_scrypt_n)
        if not self.auth.ensure_admin(settings.admin_username, settings.admin_password):
            log.info("Chưa cấu hình ADMIN_USERNAME/ADMIN_PASSWORD: không có tài khoản quản trị kho tri thức")
        self.tools = ToolRegistry(self.knowledge, self.memory, top_k=settings.retrieval_top_k,
                                  timezone=settings.timezone)
        self.agent = HealthAgent(settings, self.tools, self.memory, client=client)
        self.mailer = Mailer(settings)
        self.reminders = ReminderService(settings, self.memory, self.auth, self.mailer)
        if not self.mailer.configured:
            log.info("Chưa cấu hình SMTP_USERNAME/SMTP_PASSWORD: email chạy chế độ thử (in ra log, không gửi đi)")

    @staticmethod
    def _open_knowledge(settings: Settings, in_memory: bool) -> KnowledgeStore:
        store = KnowledgeStore(
            build_embedder(settings.embedding_backend, settings.embedding_model),
            collection=settings.qdrant_collection,
            qdrant_url=settings.qdrant_url,
            qdrant_path=settings.qdrant_path,
            in_memory=in_memory,
        )
        if store.load_from_qdrant() == 0:
            n = store.ingest_directory(settings.knowledge_dir, settings.chunk_size, settings.chunk_overlap)
            log.info("Đã lập chỉ mục %d đoạn tài liệu", n)
        return store


def bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


def current_user(request: Request) -> User:
    """Dependency: lấy người dùng từ header 'Authorization: Bearer <token>', không có -> 401."""
    token = bearer_token(request)
    user = request.app.state.svc.auth.user_for_token(token) if token else None
    if user is None:
        raise HTTPException(401, "Vui lòng đăng nhập", headers={"WWW-Authenticate": "Bearer"})
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def admin_user(request: Request, user: CurrentUser) -> User:
    """Dependency: chỉ tài khoản quản trị (ADMIN_USERNAME trong .env) mới qua được."""
    if not user.is_admin:
        raise HTTPException(403, "Chỉ quản trị viên mới được quản lý kho tri thức")
    return user


AdminUser = Annotated[User, Depends(admin_user)]


def describe_patient(patient: dict) -> str:
    """Câu cho Claude biết hồ sơ đang trò chuyện là của ai."""
    name, rel = patient["name"], patient["relation"]
    if rel == "self":
        return f"Hồ sơ đang được tư vấn: chính người dùng, tên {name}."
    return (
        f"Hồ sơ đang được tư vấn: {name} ({RELATIONS.get(rel, 'người thân').lower()} của người dùng). "
        f"Người dùng đang hỏi thay cho {name}; thông tin sức khoẻ dưới đây là của {name}, không phải của người dùng."
    )


def check_profile_values(values: dict[str, str]) -> None:
    unknown = set(values) - set(PROFILE_KEYS)
    if unknown:
        raise HTTPException(422, f"Trường không hợp lệ: {', '.join(sorted(unknown))}")
    born = values.get("birth_date", "").strip()
    if born:
        try:
            ok = date(1900, 1, 1) <= date.fromisoformat(born) <= date.today()
        except ValueError:
            ok = False
        if not ok:
            raise HTTPException(422, "Ngày sinh không hợp lệ (định dạng YYYY-MM-DD, không ở tương lai)")


def create_app(settings: Settings | None = None, client=None, in_memory: bool = False) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.svc = Services(settings, client=client, in_memory=in_memory)
        app.state.svc.reminders.start()
        yield
        await app.state.svc.reminders.stop()
        if app.state.svc.knowledge:
            app.state.svc.knowledge.close()

    app = FastAPI(title="OCEAN API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def svc(request: Request) -> Services:
        return request.app.state.svc

    def own_patient(request: Request, patient_id: str, user: User) -> dict:
        p = svc(request).memory.get_patient(patient_id)
        if not p or p["account_id"] != user.id:  # hồ sơ của người khác cũng báo "không tìm thấy"
            raise HTTPException(404, "Không tìm thấy hồ sơ")
        return p

    def own_session(request: Request, session_id: str, user: User) -> dict:
        s = svc(request).memory.get_session(session_id)
        p = svc(request).memory.get_patient(s["user_id"]) if s else None
        if not s or not p or p["account_id"] != user.id:
            raise HTTPException(404, "Không tìm thấy phiên")
        return s

    def own_visit(request: Request, visit_id: str, user: User) -> dict:
        v = svc(request).memory.get_visit(visit_id)
        if not v:
            raise HTTPException(404, "Không tìm thấy lần khám")
        try:
            own_patient(request, v["patient_id"], user)
        except HTTPException:
            raise HTTPException(404, "Không tìm thấy lần khám") from None
        return v

    def today(request: Request) -> date:
        return svc(request).reminders.now().date()

    def use_ai(request: Request, user: User) -> None:
        """Chặn khi tài khoản đã dùng hết lượt gọi AI trong ngày (DAILY_AI_LIMIT) - giữ chi phí API."""
        s = svc(request)
        if not s.memory.use_ai_quota(user.id, today(request).isoformat(), s.settings.daily_ai_limit):
            raise HTTPException(
                429, f"Bạn đã dùng hết {s.settings.daily_ai_limit} lượt hỏi AI hôm nay. Vui lòng quay lại vào ngày mai."
            )

    # ------------------------------------------------------------------ auth
    def auth_call(fn, *args):
        try:
            return fn(*args)
        except AuthError as e:
            raise HTTPException(e.status, e.message) from None

    @app.get("/api/auth/config", summary="Đăng ký có cần mã mời không")
    def auth_config(request: Request):
        return {"invite_required": bool(svc(request).settings.signup_code.strip())}

    @app.post("/api/auth/register", summary="Đăng ký tài khoản", status_code=201)
    def register(body: Registration, request: Request):
        auth = svc(request).auth
        code = svc(request).settings.signup_code.strip()
        if code and not hmac.compare_digest(body.invite_code.strip().encode(), code.encode()):
            raise HTTPException(403, "Mã mời không đúng. Hỏi người quản lý ứng dụng để lấy mã.")
        user = auth_call(auth.register, body.username, body.password)
        return {"token": auth.issue_token(user.id), "username": user.username}

    @app.get("/api/auth/check-username", summary="Kiểm tra tên đăng nhập đã có người dùng chưa")
    def check_username(username: str, request: Request):
        return {"available": not svc(request).auth.username_taken(username)}

    @app.post("/api/auth/login", summary="Đăng nhập")
    def login(body: Credentials, request: Request):
        user, token = auth_call(svc(request).auth.login, body.username, body.password)
        return {"token": token, "username": user.username}

    @app.post("/api/auth/logout", summary="Đăng xuất")
    def logout(request: Request):
        token = bearer_token(request)
        if token:
            svc(request).auth.logout(token)
        return {"ok": True}

    @app.get("/api/auth/me", summary="Người dùng hiện tại")
    def me(request: Request, user: CurrentUser):
        return {"username": user.username, "is_admin": user.is_admin,
                "knowledge_base": svc(request).knowledge is not None}

    # ------------------------------------------------------------------ chat
    @app.post("/api/chat", summary="Hỏi đáp (Server-Sent Events)")
    async def chat(req: ChatRequest, request: Request, user: CurrentUser):
        agent = svc(request).agent
        patient = own_patient(request, req.patient_id, user)
        if req.session_id and svc(request).memory.get_session(req.session_id):
            if own_session(request, req.session_id, user)["user_id"] != patient["id"]:
                raise HTTPException(404, "Không tìm thấy phiên")
        subject = describe_patient(patient)
        use_ai(request, user)

        async def events():
            async for ev in agent.run_turn(req.session_id, req.message, patient["id"], subject):
                yield f"event: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        )

    # -------------------------------------------------------------- sessions
    @app.get("/api/sessions")
    def list_sessions(patient_id: str, request: Request, user: CurrentUser):
        own_patient(request, patient_id, user)
        return svc(request).memory.list_sessions(patient_id)

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str, request: Request, user: CurrentUser):
        mem = svc(request).memory
        s = own_session(request, session_id, user)
        return {"id": s["id"], "title": s["title"], "turns": mem.get_turns(session_id),
                "summary": s["state"].get("summary")}

    @app.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str, request: Request, user: CurrentUser):
        own_session(request, session_id, user)
        svc(request).memory.delete_session(session_id)
        return {"ok": True}

    # -------------------------------------------------------------- patients
    @app.get("/api/patients", summary="Danh sách hồ sơ của tài khoản")
    def list_patients(request: Request, user: CurrentUser):
        return {"relations": RELATIONS, "patients": svc(request).memory.list_patients(user.id)}

    @app.post("/api/patients", summary="Tạo hồ sơ mới (kèm thông tin sức khoẻ ban đầu)", status_code=201)
    def create_patient(body: PatientCreate, request: Request, user: CurrentUser):
        mem = svc(request).memory
        check_profile_values(body.values)
        if len(mem.list_patients(user.id)) >= MAX_PATIENTS:
            raise HTTPException(409, f"Mỗi tài khoản tối đa {MAX_PATIENTS} hồ sơ")
        if not body.name.strip():
            raise HTTPException(422, "Tên hồ sơ không được để trống")
        patient = mem.create_patient(user.id, body.name, body.relation)
        for k, v in body.values.items():
            mem.set_profile_fact(k, v, patient["id"])
        return patient

    @app.patch("/api/patients/{patient_id}", summary="Đổi tên / quan hệ của hồ sơ")
    def update_patient(patient_id: str, body: PatientUpdate, request: Request, user: CurrentUser):
        own_patient(request, patient_id, user)
        if body.name is not None and not body.name.strip():
            raise HTTPException(422, "Tên hồ sơ không được để trống")
        svc(request).memory.update_patient(patient_id, body.name, body.relation)
        p = svc(request).memory.get_patient(patient_id)
        return {k: p[k] for k in ("id", "name", "relation", "created_at")}

    @app.delete("/api/patients/{patient_id}", summary="Xoá hồ sơ cùng lịch sử trò chuyện")
    def delete_patient(patient_id: str, request: Request, user: CurrentUser):
        own_patient(request, patient_id, user)
        svc(request).memory.delete_patient(patient_id)
        return {"ok": True}

    @app.get("/api/patients/{patient_id}/profile")
    def get_profile(patient_id: str, request: Request, user: CurrentUser):
        own_patient(request, patient_id, user)
        return {"fields": PROFILE_KEYS, "values": svc(request).memory.get_profile(patient_id)}

    @app.put("/api/patients/{patient_id}/profile")
    def update_profile(patient_id: str, body: ProfileUpdate, request: Request, user: CurrentUser):
        own_patient(request, patient_id, user)
        check_profile_values(body.values)
        mem = svc(request).memory
        for k, v in body.values.items():
            mem.set_profile_fact(k, v, patient_id)
        return {"values": mem.get_profile(patient_id)}

    @app.delete("/api/patients/{patient_id}/profile")
    def clear_profile(patient_id: str, request: Request, user: CurrentUser):
        own_patient(request, patient_id, user)
        svc(request).memory.clear_profile(patient_id)
        return {"ok": True}

    # ---------------------------------------------------------- sổ khám bệnh
    @app.get("/api/patients/{patient_id}/visits", summary="Các lần khám của hồ sơ (kèm đơn thuốc)")
    def list_visits(patient_id: str, request: Request, user: CurrentUser):
        own_patient(request, patient_id, user)
        return {"today": today(request).isoformat(), "visits": svc(request).memory.list_visits(patient_id)}

    @app.post("/api/patients/{patient_id}/visits", summary="Thêm lần khám", status_code=201)
    def add_visit(patient_id: str, body: VisitIn, request: Request, user: CurrentUser):
        own_patient(request, patient_id, user)
        return svc(request).memory.add_visit(patient_id, body.store_dict())

    @app.put("/api/visits/{visit_id}", summary="Sửa lần khám (thay toàn bộ đơn thuốc)")
    def update_visit(visit_id: str, body: VisitIn, request: Request, user: CurrentUser):
        own_visit(request, visit_id, user)
        return svc(request).memory.update_visit(visit_id, body.store_dict())

    @app.delete("/api/visits/{visit_id}", summary="Xoá lần khám")
    def delete_visit(visit_id: str, request: Request, user: CurrentUser):
        own_visit(request, visit_id, user)
        svc(request).memory.delete_visit(visit_id)
        return {"ok": True}

    @app.post("/api/patients/{patient_id}/visits/parse",
              summary="Trích thông tin lần khám từ câu nói / câu gõ tự do (chỉ trả bản nháp, chưa lưu)")
    async def parse_visit(patient_id: str, body: ParseRequest, request: Request, user: CurrentUser):
        patient = own_patient(request, patient_id, user)
        use_ai(request, user)
        s = svc(request)
        try:
            draft = await parse_visit_text(s.agent.client, s.settings, body.text, patient["name"], today(request))
        except ParseError as e:
            raise HTTPException(502, str(e)) from None
        return {"draft": draft}

    # ------------------------------------------------------ email nhắc lịch
    @app.get("/api/account/notifications", summary="Email và cài đặt nhắc lịch của tài khoản")
    def get_notifications(request: Request, user: CurrentUser):
        s = svc(request)
        return {**s.auth.contact(user.id), "mail_configured": s.mailer.configured, "timezone": s.settings.timezone}

    @app.put("/api/account/notifications", summary="Bật/tắt nhắc uống thuốc, nhắc tái khám")
    def set_notifications(body: NotifyPrefs, request: Request, user: CurrentUser):
        svc(request).auth.set_notify_prefs(user.id, body.notify_meds, body.notify_followups)
        return get_notifications(request, user)

    @app.post("/api/account/email", summary="Gửi mã xác minh tới email mới")
    async def start_email(body: EmailRequest, request: Request, user: CurrentUser):
        s = svc(request)
        email, code = auth_call(s.auth.start_email_verification, user.id, body.email)
        try:
            await s.mailer.send(
                email, f"Mã xác minh: {code}",
                f"Xin chào {user.username},\n\nMã xác minh email của bạn trong OCEAN là: {code}\n"
                "Mã có hiệu lực trong 10 phút.\n\nNếu bạn không yêu cầu, hãy bỏ qua email này.",
            )
        except MailError as e:
            s.auth.cancel_email_verification(user.id)
            raise HTTPException(502, f"Không gửi được email. {e}") from None
        return {"pending_email": email, "mail_configured": s.mailer.configured}

    @app.post("/api/account/email/verify", summary="Nhập mã xác minh")
    def verify_email(body: CodeRequest, request: Request, user: CurrentUser):
        auth_call(svc(request).auth.verify_email, user.id, body.code)
        return get_notifications(request, user)

    @app.delete("/api/account/email", summary="Gỡ email (ngừng nhận nhắc lịch)")
    def remove_email(request: Request, user: CurrentUser):
        svc(request).auth.remove_email(user.id)
        return get_notifications(request, user)

    @app.post("/api/account/notifications/test", summary="Gửi một email thử")
    async def test_email(request: Request, user: CurrentUser):
        s = svc(request)
        email = s.auth.contact(user.id)["email"]
        if not email:
            raise HTTPException(409, "Bạn chưa xác minh email")
        try:
            await s.mailer.send(email, "Email thử từ OCEAN",
                                "Bạn sẽ nhận nhắc uống thuốc và nhắc tái khám tại địa chỉ này.")
        except MailError as e:
            raise HTTPException(502, f"Không gửi được email. {e}") from None
        return {"ok": True, "mail_configured": s.mailer.configured}

    # ------------------------------------------------------------- knowledge
    def kb(request: Request) -> KnowledgeStore:
        store = svc(request).knowledge
        if store is None:
            raise HTTPException(404, "Kho tài liệu đang tắt (KNOWLEDGE_BASE_ENABLED=false)")
        return store

    @app.get("/api/knowledge/documents")
    def documents(request: Request, user: AdminUser):
        store = kb(request)
        return {"documents": store.documents(), "chunks": store.size, "embedder": store.embedder.name}

    @app.post("/api/knowledge/search", summary="Thử truy xuất (không gọi LLM)")
    def search(body: SearchRequest, request: Request, user: AdminUser):
        hits = kb(request).search(body.query, body.top_k, body.mode)
        return [{**h.to_dict(), "dense_rank": h.dense_rank, "sparse_rank": h.sparse_rank} for h in hits]

    @app.post("/api/knowledge/upload", summary="Thêm tài liệu (.md, .txt, .pdf)")
    async def upload(request: Request, user: AdminUser, file: UploadFile = File(...)):
        s, store = svc(request), kb(request)
        name = Path(file.filename or "").name
        suffix = Path(name).suffix.lower()
        if suffix not in SUPPORTED:
            raise HTTPException(415, f"Chỉ hỗ trợ: {', '.join(sorted(SUPPORTED))}")
        stem = re.sub(r"[^\w\-]+", "-", Path(name).stem, flags=re.UNICODE).strip("-") or "tai-lieu"
        data = await file.read()
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(413, "Tệp quá lớn (tối đa 10 MB)")
        target = s.settings.knowledge_dir / f"{stem}{suffix}"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        meta, body = read_document(target)
        if not body.strip():
            target.unlink()
            raise HTTPException(422, "Không đọc được nội dung văn bản từ tệp")
        store.delete_document(stem)
        chunks = chunk_document(stem, meta, body, s.settings.chunk_size, s.settings.chunk_overlap)
        store.index_chunks(chunks)
        return {"doc_id": stem, "chunks": len(chunks)}

    @app.delete("/api/knowledge/documents/{doc_id}")
    def delete_document(doc_id: str, request: Request, user: AdminUser):
        s = svc(request)
        removed = kb(request).delete_document(doc_id)
        for suffix in SUPPORTED:
            p = s.settings.knowledge_dir / f"{doc_id}{suffix}"
            if p.resolve().parent == s.settings.knowledge_dir.resolve() and p.exists():
                p.unlink()
        return {"removed_chunks": removed}

    @app.post("/api/knowledge/reindex", summary="Lập chỉ mục lại toàn bộ thư mục tri thức")
    def reindex(request: Request, user: AdminUser):
        s = svc(request)
        n = kb(request).ingest_directory(s.settings.knowledge_dir, s.settings.chunk_size, s.settings.chunk_overlap)
        return {"chunks": n}

    # ----------------------------------------------------------------- misc
    @app.get("/api/health")
    def health(request: Request):
        s = svc(request)
        return {"status": "ok", "model": s.settings.claude_model, "chunks": s.knowledge.size if s.knowledge else 0}

    @app.get("/api/tools")
    def tools(request: Request):
        defs = ToolRegistry.definitions(svc(request).knowledge is not None)
        return [{"name": t["name"], "description": t["description"]} for t in defs]

    # Phục vụ giao diện đã build (frontend/dist) nếu có - triển khai một container duy nhất
    dist = BACKEND_DIR.parent / "frontend" / "dist"
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            f = (dist / path).resolve()
            if path and f.is_file() and f.is_relative_to(dist.resolve()):
                return FileResponse(f)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
