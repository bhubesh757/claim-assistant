# Claim assistant backend. One image for both processes:
#   API:    default CMD (uvicorn, 1 worker, port ${PORT:-8700})
#   worker: docker run ... python -m app.worker
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PORT=8700 \
    STORAGE_DIR=/app/storage

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --extra claude --no-install-project

COPY . .
RUN useradd --system --uid 10001 app && mkdir -p /app/storage && chown app /app/storage
USER app

EXPOSE 8700
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8700} --workers 1 --proxy-headers"]
