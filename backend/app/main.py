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
from typing import Literal

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent.orchestrator import HealthAgent
from .agent.tools import ToolRegistry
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
    user_id: str = "default"


class ProfileUpdate(BaseModel):
    values: dict[str, str]
    user_id: str = "default"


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
        self.tools = ToolRegistry(self.knowledge, self.memory, top_k=settings.retrieval_top_k)
        self.agent = HealthAgent(settings, self.tools, self.memory, client=client)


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

    # ------------------------------------------------------------------ chat
    @app.post("/api/chat", summary="Hỏi đáp (Server-Sent Events)")
    async def chat(req: ChatRequest, request: Request):
        agent = svc(request).agent

        async def events():
            async for ev in agent.run_turn(req.session_id, req.message, req.user_id):
                yield f"event: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        )

    # -------------------------------------------------------------- sessions
    @app.get("/api/sessions")
    def list_sessions(request: Request, user_id: str = "default"):
        return svc(request).memory.list_sessions(user_id)

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str, request: Request):
        mem = svc(request).memory
        s = mem.get_session(session_id)
        if not s:
            raise HTTPException(404, "Không tìm thấy phiên")
        return {"id": s["id"], "title": s["title"], "turns": mem.get_turns(session_id),
                "summary": s["state"].get("summary")}

    @app.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str, request: Request):
        svc(request).memory.delete_session(session_id)
        return {"ok": True}

    # --------------------------------------------------------------- profile
    @app.get("/api/profile")
    def get_profile(request: Request, user_id: str = "default"):
        return {"fields": PROFILE_KEYS, "values": svc(request).memory.get_profile(user_id)}

    @app.put("/api/profile")
    def update_profile(body: ProfileUpdate, request: Request):
        mem = svc(request).memory
        unknown = set(body.values) - set(PROFILE_KEYS)
        if unknown:
            raise HTTPException(422, f"Trường không hợp lệ: {', '.join(sorted(unknown))}")
        for k, v in body.values.items():
            mem.set_profile_fact(k, v, body.user_id)
        return {"values": mem.get_profile(body.user_id)}

    @app.delete("/api/profile")
    def clear_profile(request: Request, user_id: str = "default"):
        svc(request).memory.clear_profile(user_id)
        return {"ok": True}

    # ------------------------------------------------------------- knowledge
    @app.get("/api/knowledge/documents")
    def documents(request: Request):
        kb = svc(request).knowledge
        return {"documents": kb.documents(), "chunks": kb.size, "embedder": kb.embedder.name}

    @app.post("/api/knowledge/search", summary="Thử truy xuất (không gọi LLM)")
    def search(body: SearchRequest, request: Request):
        hits = svc(request).knowledge.search(body.query, body.top_k, body.mode)
        return [{**h.to_dict(), "dense_rank": h.dense_rank, "sparse_rank": h.sparse_rank} for h in hits]

    @app.post("/api/knowledge/upload", summary="Thêm tài liệu (.md, .txt, .pdf)")
    async def upload(request: Request, file: UploadFile = File(...)):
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
    def delete_document(doc_id: str, request: Request):
        s = svc(request)
        removed = s.knowledge.delete_document(doc_id)
        for suffix in SUPPORTED:
            p = s.settings.knowledge_dir / f"{doc_id}{suffix}"
            if p.resolve().parent == s.settings.knowledge_dir.resolve() and p.exists():
                p.unlink()
        return {"removed_chunks": removed}

    @app.post("/api/knowledge/reindex", summary="Lập chỉ mục lại toàn bộ thư mục tri thức")
    def reindex(request: Request):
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
