FROM python:3.11-slim as base
COPY --from=ghcr.io/astral-sh/uv:0.12.15 /uv /bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev

CMD ["/app/.venv/bin/uvicorn", "ai_knowledge_assistant.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base as with-ocr
RUN apt-get update \
    && apt-get install -y --no-install-recommends ocrmypdf tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

FROM base AS runtime