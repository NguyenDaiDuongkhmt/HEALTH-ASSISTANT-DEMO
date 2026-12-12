"""Nạp tài liệu tri thức (markdown / txt / pdf) và chia thành các chunk có metadata.

Tài liệu markdown có thể có phần front-matter ở đầu để khai báo metadata:

    ---
    title: Tăng huyết áp
    category: tim-mach
    source: Bộ Y tế; WHO
    ---
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .text import Chunk, split_markdown_sections, split_text

SUPPORTED = {".md", ".markdown", ".txt", ".pdf"}
_FRONT_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


def parse_front_matter(raw: str) -> tuple[dict, str]:
    m = _FRONT_RE.match(raw)
    if not m:
        return {}, raw
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, raw[m.end():]


def read_document(path: Path) -> tuple[dict, str]:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        text = "\n\n".join((p.extract_text() or "") for p in reader.pages)
        return {}, text
    return parse_front_matter(path.read_text(encoding="utf-8"))


def chunk_document(doc_id: str, meta: dict, body: str, size: int, overlap: int) -> list[Chunk]:
    title = meta.get("title") or doc_id.replace("-", " ").replace("_", " ").title()
    sections = split_markdown_sections(body) or [(title, body)]
    chunks: list[Chunk] = []
    for section, content in sections:
        if section == title:
            section = "Tổng quan"
        for i, piece in enumerate(split_text(content, size, overlap)):
            cid = hashlib.md5(f"{doc_id}|{section}|{i}|{piece[:50]}".encode()).hexdigest()
            chunks.append(
                Chunk(
                    id=cid,
                    doc_id=doc_id,
                    title=title,
                    section=section,
                    text=piece,
                    metadata={
                        "category": meta.get("category", "chung"),
                        "source": meta.get("source", ""),
                        "updated": meta.get("updated", ""),
                    },
                )
            )
    return chunks


def load_directory(directory: Path, size: int = 900, overlap: int = 150) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(directory.rglob("*")):
        if path.is_file() and path.suffix.lower() in SUPPORTED and not path.name.startswith(("_", ".")):
            meta, body = read_document(path)
            chunks.extend(chunk_document(path.stem, meta, body, size, overlap))
    return chunks
