FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev && useradd --system --uid 1000 app \
    && mkdir -p /data && chown app /data

# The container port is not published; only the proxy in the compose network reaches it,
# so trusting forwarded headers from any address is acceptable here.
ENV PATH="/app/.venv/bin:$PATH" FB_DATA_DIR=/data FB_HOST=0.0.0.0 FB_FORWARDED_ALLOW_IPS="*"
USER app
EXPOSE 8000
CMD ["fahrtenbuch-serve"]
