"""Xử lý văn bản tiếng Việt: chuẩn hoá, tách từ cho BM25 và chia đoạn (chunking)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

_WORD_RE = re.compile(r"\w+", re.UNICODE)

# Hư từ tiếng Việt rất phổ biến, ít mang nghĩa khi tìm kiếm từ khoá
STOPWORDS = {
    "và", "là", "của", "có", "các", "những", "được", "cho", "trong", "với", "một",
    "khi", "thì", "này", "đó", "như", "để", "về", "từ", "hay", "hoặc", "nên", "không",
    "bị", "do", "ra", "vào", "lại", "cũng", "nếu", "tôi", "mình", "bạn", "em", "anh",
    "chị", "ạ", "à", "ơi", "nhé", "gì", "sao", "nào", "thế", "vậy", "rồi", "đã", "đang",
    "sẽ", "ở", "tại", "theo", "người", "bao", "nhiêu", "làm",
}


def normalize(text: str) -> str:
    """Chuẩn hoá Unicode (NFC) để chữ có dấu gõ theo nhiều kiểu vẫn khớp nhau."""
    return unicodedata.normalize("NFC", text).lower().strip()


def strip_accents(text: str) -> str:
    """Bỏ dấu tiếng Việt: 'sốt xuất huyết' -> 'sot xuat huyet'."""
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return text.replace("đ", "d").replace("Đ", "D")


def tokenize(text: str) -> list[str]:
    """Tách token cho BM25.

    Tiếng Việt là ngôn ngữ đơn lập: một từ thường gồm nhiều âm tiết ("huyết áp").
    Ta dùng cả âm tiết đơn (unigram) và cặp âm tiết liền kề (bigram) để bắt được
    từ ghép mà không cần bộ tách từ chuyên dụng. Thêm bản không dấu để người dùng
    gõ không dấu vẫn tìm được.
    """
    words = [w for w in _WORD_RE.findall(normalize(text))]
    tokens: list[str] = []
    for w in words:
        if w not in STOPWORDS:
            tokens.append(w)
    for a, b in zip(words, words[1:]):
        if a in STOPWORDS and b in STOPWORDS:
            continue
        tokens.append(f"{a}_{b}")
    tokens += [strip_accents(t) for t in tokens if strip_accents(t) != t]
    return tokens


@dataclass
class Chunk:
    """Một đoạn văn bản đã chia, kèm metadata để trích dẫn nguồn."""

    id: str
    doc_id: str
    title: str
    section: str
    text: str
    metadata: dict = field(default_factory=dict)

    def embedding_text(self) -> str:
        # Thêm tiêu đề + mục vào nội dung nhúng giúp đoạn văn "tự đủ nghĩa" (contextual chunk)
        return f"{self.title} — {self.section}\n{self.text}"


_HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")


def split_markdown_sections(markdown: str) -> list[tuple[str, str]]:
    """Chia markdown theo tiêu đề. Trả về danh sách (đường dẫn mục, nội dung)."""
    sections: list[tuple[str, str]] = []
    stack: list[tuple[int, str]] = []
    buf: list[str] = []

    def flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            path = " > ".join(h for _, h in stack[1:]) or (stack[0][1] if stack else "")
            sections.append((path, body))
        buf.clear()

    for line in markdown.splitlines():
        m = _HEADING_RE.match(line)
        if m:
            flush()
            level = len(m.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, m.group(2).strip()))
        else:
            buf.append(line)
    flush()
    return sections


def split_text(text: str, size: int, overlap: int) -> list[str]:
    """Chia văn bản dài thành các đoạn ~size ký tự, ưu tiên cắt ở ranh giới đoạn/câu."""
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pieces: list[str] = []
    for p in paragraphs:
        if len(p) <= size:
            pieces.append(p)
        else:  # đoạn quá dài -> cắt theo câu
            pieces.extend(s.strip() for s in re.split(r"(?<=[.!?;])\s+", p) if s.strip())

    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if current and len(current) + len(piece) + 1 > size:
            chunks.append(current)
            tail = current[-overlap:] if overlap else ""
            # bắt đầu đoạn mới bằng phần đuôi đoạn cũ (overlap) để không mất ngữ cảnh
            current = (tail.split(" ", 1)[-1] + "\n" + piece) if tail else piece
        else:
            current = f"{current}\n{piece}" if current else piece
        while len(current) > size * 1.5:  # câu đơn quá dài
            chunks.append(current[:size])
            current = current[size - overlap:]
    if current:
        chunks.append(current)
    return chunks
