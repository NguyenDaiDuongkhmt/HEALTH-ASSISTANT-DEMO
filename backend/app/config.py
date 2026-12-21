"""Cấu hình ứng dụng, đọc từ biến môi trường hoặc file .env."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # --- Claude ---
    # Đọc từ .env; để trống thì SDK tự tìm biến môi trường hoặc thông tin `ant auth login`.
    anthropic_api_key: str = ""
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "medium"
    claude_max_tokens: int = 16000
    claude_enable_fallback: bool = True
    max_agent_steps: int = 8  # số vòng gọi tool tối đa trong một lượt hỏi

    # --- RAG ---
    knowledge_dir: Path = BACKEND_DIR.parent / "data" / "knowledge"
    qdrant_url: str = ""
    qdrant_path: Path = BACKEND_DIR / "storage" / "qdrant"
    qdrant_collection: str = "health_knowledge"
    embedding_backend: str = "hashing"
    embedding_model: str = "intfloat/multilingual-e5-small"
    chunk_size: int = 900  # ký tự
    chunk_overlap: int = 150
    retrieval_top_k: int = 5

    # --- Memory ---
    database_path: Path = BACKEND_DIR / "storage" / "health_assistant.db"
    compaction_threshold_tokens: int = 120_000

    # --- Đăng nhập ---
    # Độ khó scrypt khi băm mật khẩu (luỹ thừa của 2; càng lớn càng chậm và khó dò)
    auth_scrypt_n: int = 2**17
    # Tài khoản quản trị (cách nhau bởi dấu phẩy): chỉ những tài khoản này được quản lý kho tri thức
    admin_usernames: str = ""

    def is_admin(self, username: str) -> bool:
        admins = {u.strip().lower() for u in self.admin_usernames.split(",") if u.strip()}
        return username.strip().lower() in admins

    cors_origins: str = "http://localhost:5173"

    def resolve(self) -> "Settings":
        """Đường dẫn tương đối được hiểu theo thư mục backend/."""
        for name in ("knowledge_dir", "qdrant_path", "database_path"):
            p: Path = getattr(self, name)
            if not p.is_absolute():
                setattr(self, name, (BACKEND_DIR / p).resolve())
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings().resolve()
