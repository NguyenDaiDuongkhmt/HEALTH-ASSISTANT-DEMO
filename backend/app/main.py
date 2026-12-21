"""API của Trợ lý Sức khoẻ (FastAPI).

Chạy:  uvicorn app.main:app --reload --port 8000
Tài liệu API tự động: http://localhost:8000/docs
"""

from __future__ import annotations

import json
import logging
import re
from contextlib import asynccontextmanager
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
from .config import BACKEND_DIR, Settings, get_settings
from .memory.store import PROFILE_KEYS, MemoryStore
from .rag.embeddings import build_embedder
from .rag.ingest import SUPPORTED, chunk_document, read_document
from .rag.store import KnowledgeStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("health-assistant")


# ------------------------------------------------------------- request models
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = None


class ProfileUpdate(BaseModel):
    values: dict[str, str]


class Credentials(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    top_k: int = Field(default=5, ge=1, le=20)
    mode: Literal["hybrid", "dense", "sparse"] = "hybrid"


class Services:
    def __init__(self, settings: Settings, client=None, in_memory: bool = False):
        self.settings = settings
        embedder = build_embedder(settings.embedding_backend, settings.embedding_model)
        self.knowledge = KnowledgeStore(
            embedder,
            collection=settings.qdrant_collection,
            qdrant_url=settings.qdrant_url,
            qdrant_path=settings.qdrant_path,
            in_memory=in_memory,
        )
        if self.knowledge.load_from_qdrant() == 0:
            n = self.knowledge.ingest_directory(settings.knowledge_dir, settings.chunk_size, settings.chunk_overlap)
            log.info("Đã lập chỉ mục %d đoạn tài liệu", n)
        self.memory = MemoryStore(":memory:" if in_memory else settings.database_path)
        self.auth = AuthStore(":memory:" if in_memory else settings.database_path, scrypt_n=settings.auth_scrypt_n)
        self.tools = ToolRegistry(self.knowledge, self.memory, top_k=settings.retrieval_top_k)
        self.agent = HealthAgent(settings, self.tools, self.memory, client=client)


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


def create_app(settings: Settings | None = None, client=None, in_memory: bool = False) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.svc = Services(settings, client=client, in_memory=in_memory)
        yield
        app.state.svc.knowledge.close()

    app = FastAPI(title="Trợ lý Sức khoẻ API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def svc(request: Request) -> Services:
        return request.app.state.svc

    def own_session(request: Request, session_id: str, user: User) -> dict:
        s = svc(request).memory.get_session(session_id)
        if not s or s["user_id"] != user.id:  # phiên của người khác cũng báo "không tìm thấy"
            raise HTTPException(404, "Không tìm thấy phiên")
        return s

    # ------------------------------------------------------------------ auth
    def auth_call(fn, *args):
        try:
            return fn(*args)
        except AuthError as e:
            raise HTTPException(e.status, e.message) from None

    @app.post("/api/auth/register", summary="Đăng ký tài khoản", status_code=201)
    def register(body: Credentials, request: Request):
        auth = svc(request).auth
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
    def me(user: CurrentUser):
        return {"username": user.username}

    # ------------------------------------------------------------------ chat
    @app.post("/api/chat", summary="Hỏi đáp (Server-Sent Events)")
    async def chat(req: ChatRequest, request: Request, user: CurrentUser):
        agent = svc(request).agent
        if req.session_id and svc(request).memory.get_session(req.session_id):
            own_session(request, req.session_id, user)

        async def events():
            async for ev in agent.run_turn(req.session_id, req.message, user.id):
                yield f"event: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        )

    # -------------------------------------------------------------- sessions
    @app.get("/api/sessions")
    def list_sessions(request: Request, user: CurrentUser):
        return svc(request).memory.list_sessions(user.id)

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

    # --------------------------------------------------------------- profile
    @app.get("/api/profile")
    def get_profile(request: Request, user: CurrentUser):
        return {"fields": PROFILE_KEYS, "values": svc(request).memory.get_profile(user.id)}

    @app.put("/api/profile")
    def update_profile(body: ProfileUpdate, request: Request, user: CurrentUser):
        mem = svc(request).memory
        unknown = set(body.values) - set(PROFILE_KEYS)
        if unknown:
            raise HTTPException(422, f"Trường không hợp lệ: {', '.join(sorted(unknown))}")
        for k, v in body.values.items():
            mem.set_profile_fact(k, v, user.id)
        return {"values": mem.get_profile(user.id)}

    @app.delete("/api/profile")
    def clear_profile(request: Request, user: CurrentUser):
        svc(request).memory.clear_profile(user.id)
        return {"ok": True}

    # ------------------------------------------------------------- knowledge
    @app.get("/api/knowledge/documents")
    def documents(request: Request, user: CurrentUser):
        kb = svc(request).knowledge
        return {"documents": kb.documents(), "chunks": kb.size, "embedder": kb.embedder.name}

    @app.post("/api/knowledge/search", summary="Thử truy xuất (không gọi LLM)")
    def search(body: SearchRequest, request: Request, user: CurrentUser):
        hits = svc(request).knowledge.search(body.query, body.top_k, body.mode)
        return [{**h.to_dict(), "dense_rank": h.dense_rank, "sparse_rank": h.sparse_rank} for h in hits]

    @app.post("/api/knowledge/upload", summary="Thêm tài liệu (.md, .txt, .pdf)")
    async def upload(request: Request, user: CurrentUser, file: UploadFile = File(...)):
        s = svc(request)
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
        s.knowledge.delete_document(stem)
        chunks = chunk_document(stem, meta, body, s.settings.chunk_size, s.settings.chunk_overlap)
        s.knowledge.index_chunks(chunks)
        return {"doc_id": stem, "chunks": len(chunks)}

    @app.delete("/api/knowledge/documents/{doc_id}")
    def delete_document(doc_id: str, request: Request, user: CurrentUser):
        s = svc(request)
        removed = s.knowledge.delete_document(doc_id)
        for suffix in SUPPORTED:
            p = s.settings.knowledge_dir / f"{doc_id}{suffix}"
            if p.resolve().parent == s.settings.knowledge_dir.resolve() and p.exists():
                p.unlink()
        return {"removed_chunks": removed}

    @app.post("/api/knowledge/reindex", summary="Lập chỉ mục lại toàn bộ thư mục tri thức")
    def reindex(request: Request, user: CurrentUser):
        s = svc(request)
        n = s.knowledge.ingest_directory(s.settings.knowledge_dir, s.settings.chunk_size, s.settings.chunk_overlap)
        return {"chunks": n}

    # ----------------------------------------------------------------- misc
    @app.get("/api/health")
    def health(request: Request):
        s = svc(request)
        return {"status": "ok", "model": s.settings.claude_model, "chunks": s.knowledge.size}

    @app.get("/api/tools")
    def tools():
        return [{"name": t["name"], "description": t["description"]} for t in ToolRegistry.definitions()]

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
