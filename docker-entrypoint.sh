#!/bin/sh
# Khởi động ứng dụng trong container (máy chủ thật hoặc docker compose).
# Mọi dữ liệu cần giữ lại (tài khoản, hồ sơ, sổ khám, chỉ mục tìm kiếm, tài liệu tải lên) nằm trong
# DATA_DIR (mặc định /data). Trên máy chủ, gắn một ổ đĩa (volume) vào /data để cập nhật app không mất dữ liệu.
set -e

DATA_DIR="${DATA_DIR:-/data}"
export DATABASE_PATH="${DATABASE_PATH:-$DATA_DIR/health_assistant.db}"
export QDRANT_PATH="${QDRANT_PATH:-$DATA_DIR/qdrant}"
export KNOWLEDGE_DIR="${KNOWLEDGE_DIR:-$DATA_DIR/knowledge}"
mkdir -p "$DATA_DIR" "$KNOWLEDGE_DIR"

# Lần chạy đầu: chép bộ tài liệu mẫu vào ổ dữ liệu (sau đó quản trị viên thêm/xoá ở mục Kho tri thức)
if [ -z "$(ls -A "$KNOWLEDGE_DIR" 2>/dev/null)" ]; then
  cp -r /app/data/knowledge/. "$KNOWLEDGE_DIR/"
  echo "Đã chép tài liệu mẫu vào $KNOWLEDGE_DIR"
fi

# Một tiến trình duy nhất: SQLite, Qdrant cục bộ và bộ nhắc lịch không được chạy song song nhiều bản.
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1 \
  --proxy-headers --forwarded-allow-ips '*'
