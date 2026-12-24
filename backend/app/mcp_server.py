"""MCP server: đưa các công cụ sức khoẻ ra ngoài theo chuẩn Model Context Protocol.

Nhờ đó các ứng dụng hỗ trợ MCP (Claude Desktop, Claude Code, IDE...) dùng lại được
kho tri thức và công cụ của đồ án mà không cần qua API riêng.

Chạy (stdio):  python -m app.mcp_server
Khai báo trong Claude Desktop (claude_desktop_config.json):
    {"mcpServers": {"health": {"command": "<đường dẫn>/backend/.venv/bin/python",
                               "args": ["-m", "app.mcp_server"],
                               "cwd": "<đường dẫn>/backend"}}}
"""

from __future__ import annotations

import json
import logging

from mcp.server.mcpserver import MCPServer

from .agent.drug_db import DRUGS
from .agent.tools import BMIInput, SymptomInput, assess_urgency, bmi, drug_info
from .config import get_settings
from .rag.embeddings import build_embedder
from .rag.store import KnowledgeStore

logger = logging.getLogger(__name__)

mcp = MCPServer(
    "health-assistant",
    version="0.1.0",
    instructions="Công cụ sức khoẻ tiếng Việt: phân loại mức độ khẩn cấp của triệu chứng, tính BMI, và tra cứu "
    "tài liệu, thuốc khi kho tài liệu được bật. Thông tin chỉ mang tính tham khảo.",
)

_store: KnowledgeStore | None = None
KB_ENABLED = get_settings().knowledge_base_enabled


def when_kb(decorator):
    """Chỉ đăng ký khi KNOWLEDGE_BASE_ENABLED=true."""
    return decorator if KB_ENABLED else (lambda fn: fn)


def knowledge() -> KnowledgeStore:
    """Chỉ mục trong bộ nhớ (tránh tranh chấp khoá thư mục Qdrant với tiến trình API)."""
    global _store
    if _store is None:
        s = get_settings()
        _store = KnowledgeStore(build_embedder(s.embedding_backend, s.embedding_model), in_memory=True)
        _store.ingest_directory(s.knowledge_dir, s.chunk_size, s.chunk_overlap)
    return _store


# ==================================================
# TOOLS
# ==================================================
@when_kb(mcp.tool())
def search_health_knowledge(query: str, top_k: int = 5) -> str:
    """Tìm kiếm trong cơ sở tri thức sức khoẻ tiếng Việt (hybrid: ngữ nghĩa + từ khoá)."""
    hits = knowledge().search(query, top_k=max(1, min(top_k, 10)))
    if not hits:
        return "Không tìm thấy tài liệu liên quan."
    return "\n\n".join(
        f"[{i}] {h.chunk.title} — {h.chunk.section}\n{h.chunk.text}" for i, h in enumerate(hits, 1)
    )


@mcp.tool()
def calculate_bmi(weight_kg: float, height_cm: float) -> str:
    """Tính BMI và phân loại theo ngưỡng cho người châu Á."""
    a = BMIInput(weight_kg=weight_kg, height_cm=height_cm)
    return json.dumps(bmi(a.weight_kg, a.height_cm), ensure_ascii=False, indent=2)


@mcp.tool()
def assess_symptom_urgency(
    symptoms: list[str], age_years: float | None = None, duration_days: float | None = None,
    temperature_c: float | None = None, pregnant: bool | None = None,
) -> str:
    """Phân loại mức độ khẩn cấp của triệu chứng: cấp cứu / khám sớm / theo dõi tại nhà."""
    inp = SymptomInput(symptoms=symptoms, age_years=age_years, duration_days=duration_days,
                       temperature_c=temperature_c, pregnant=pregnant)
    return json.dumps(assess_urgency(inp), ensure_ascii=False, indent=2)


@when_kb(mcp.tool())
def lookup_drug_info(drug_name: str) -> str:
    """Tra cứu thông tin chung về một thuốc thông dụng."""
    r = drug_info(drug_name)
    if r is None:
        return f"Không có '{drug_name}' trong cơ sở dữ liệu. Hiện có: {', '.join(DRUGS)}."
    return json.dumps(r, ensure_ascii=False, indent=2)


# ==================================================
# RESOURCES
# ==================================================
@when_kb(mcp.resource("health://documents"))
def list_documents() -> str:
    """Danh sách tài liệu trong cơ sở tri thức."""
    return json.dumps(knowledge().documents(), ensure_ascii=False, indent=2)


# ==================================================
# PROMPTS
# ==================================================
@mcp.prompt()
def symptom_consultation(symptoms: str, age: str = "không rõ") -> str:
    """Mẫu prompt tư vấn triệu chứng an toàn."""
    return (
        f"Người dùng {age} tuổi mô tả triệu chứng: {symptoms}.\n"
        "1. Gọi assess_symptom_urgency để phân loại mức độ khẩn cấp.\n"
        + ("2. Gọi search_health_knowledge để tìm thông tin liên quan.\n" if KB_ENABLED else
           "2. Tìm thông tin liên quan trong nguồn y khoa uy tín và ghi rõ nguồn.\n")
        + "3. Trả lời bằng tiếng Việt: nguyên nhân thường gặp, cách chăm sóc tại nhà an toàn, "
        "dấu hiệu cần đi khám/cấp cứu. Không chẩn đoán xác định, không kê đơn."
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    mcp.run()


if __name__ == "__main__":
    main()
