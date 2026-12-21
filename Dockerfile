# ---------- 1. Build giao diện React ----------
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---------- 2. Backend FastAPI + phục vụ giao diện đã build ----------
FROM python:3.12-slim
WORKDIR /app/backend
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY backend/pyproject.toml ./
COPY backend/app ./app
COPY backend/scripts ./scripts
RUN pip install .
COPY data /app/data
COPY --from=web /web/dist /app/frontend/dist
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh
# Dữ liệu (CSDL, chỉ mục, tài liệu) nằm ở /data: gắn ổ đĩa (volume) của nhà cung cấp máy chủ vào
# đây để không mất khi cập nhật. (Không dùng lệnh VOLUME: một số nền tảng như Railway không cho phép.)
ENV DATA_DIR=/data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/api/health', timeout=4)"
CMD ["docker-entrypoint.sh"]
