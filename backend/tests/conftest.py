from pathlib import Path

import pytest

from app.config import Settings
from app.memory.store import MemoryStore
from app.rag.embeddings import HashingEmbedder
from app.rag.store import KnowledgeStore

KNOWLEDGE = Path(__file__).resolve().parents[2] / "data" / "knowledge"


@pytest.fixture(scope="session")
def knowledge() -> KnowledgeStore:
    store = KnowledgeStore(HashingEmbedder(), in_memory=True)
    store.ingest_directory(KNOWLEDGE, 900, 150)
    return store


@pytest.fixture
def memory() -> MemoryStore:
    return MemoryStore(":memory:")


@pytest.fixture
def settings(tmp_path) -> Settings:
    kdir = tmp_path / "knowledge"
    kdir.mkdir()
    for p in KNOWLEDGE.glob("*.md"):
        (kdir / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    return Settings(
        _env_file=None,
        knowledge_base_enabled=True,
        knowledge_dir=kdir,
        qdrant_path=tmp_path / "qdrant",
        database_path=tmp_path / "db.sqlite",
        embedding_backend="hashing",
        auth_scrypt_n=2**10,  # băm nhanh cho test
        admin_username="quantri",
        admin_password="matkhau-quantri",
    )
