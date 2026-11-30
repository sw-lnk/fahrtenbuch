FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev && useradd --system --uid 1000 app \
    && mkdir -p /data && chown app /data

ENV PATH="/app/.venv/bin:$PATH" FB_DATA_DIR=/data
USER app
EXPOSE 8000
CMD ["uvicorn", "--factory", "fahrtenbuch.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
