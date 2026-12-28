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
    # Trả lời xong thì đối chiếu từng ý với tài liệu, có ý sai hoặc không có căn cứ thì viết lại một lần.
    # Tốn thêm 1 lần gọi Claude mỗi câu có tra tài liệu, khoảng 3 lần trở lên nếu phải viết lại.
    answer_check_enabled: bool = True
    answer_check_model: str = ""  # để trống = dùng claude_model

    # --- Kho tài liệu nội bộ (RAG) ---
    # True: tra kho trước, web bổ sung. False: không dùng kho tài liệu và bảng thuốc soạn sẵn; kiến thức y khoa chỉ lấy từ trang web bên dưới.
    knowledge_base_enabled: bool = True
    knowledge_dir: Path = BACKEND_DIR.parent / "data" / "knowledge"
    qdrant_url: str = ""
    qdrant_path: Path = BACKEND_DIR / "storage" / "qdrant"
    qdrant_collection: str = "health_knowledge"
    embedding_backend: str = "hashing"
    embedding_model: str = "intfloat/multilingual-e5-small"
    chunk_size: int = 900  # ký tự
    chunk_overlap: int = 150
    retrieval_top_k: int = 5

    # --- Tra cứu web (chỉ trong trang liệt kê dưới đây; nhiều trang thì cách nhau bằng dấu phẩy) ---
    # Anthropic tính phí riêng cho mỗi lần tra, cộng với token của nội dung tìm được.
    web_search_enabled: bool = True
    web_search_max_uses: int = 3  # số lần tra web tối đa cho một câu hỏi
    # Mặc định: Cẩm nang MSD, sách tra cứu y khoa có bản tiếng Việt
    web_search_domains: str = "msdmanuals.com"

    # --- Memory ---
    database_path: Path = BACKEND_DIR / "storage" / "health_assistant.db"
    compaction_threshold_tokens: int = 120_000

    # --- Đăng nhập ---
    # Độ khó scrypt khi băm mật khẩu (luỹ thừa của 2; càng lớn càng chậm và khó dò)
    auth_scrypt_n: int = 2**17
    # Tài khoản quản trị (tạo sẵn lúc khởi động): chỉ tài khoản này được quản lý kho tri thức.
    # Để trống thì không có quản trị viên; người đăng ký qua web không bao giờ thành quản trị viên.
    admin_username: str = ""
    admin_password: str = ""

    # --- Bảo vệ khi đưa lên Internet ---
    # Mã mời: khác rỗng thì phải nhập đúng mã này mới đăng ký được (chỉ người bạn đưa mã mới vào được).
    signup_code: str = ""
    # Số lượt gọi AI tối đa mỗi tài khoản mỗi ngày (câu hỏi chat + đọc lời kể lần khám). 0 = không giới hạn.
    daily_ai_limit: int = 0

    # --- Email nhắc lịch (SMTP) ---
    # Gmail: smtp.gmail.com, cổng 587, SMTP_USERNAME là địa chỉ Gmail, SMTP_PASSWORD là
    # "Mật khẩu ứng dụng" 16 ký tự (không phải mật khẩu Gmail). Để trống SMTP_USERNAME thì
    # chạy chế độ thử: email không gửi đi mà in ra cửa sổ chạy backend.
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""  # mặc định = SMTP_USERNAME
    smtp_from_name: str = "OCEAN"
    reminders_enabled: bool = True
    timezone: str = "Asia/Ho_Chi_Minh"  # giờ uống thuốc / tái khám tính theo múi giờ này
    app_url: str = "http://localhost:5173"  # đường dẫn trong email nhắc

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
