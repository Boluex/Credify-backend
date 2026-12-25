FROM python:3.13-slim@sha256:8d9d0b8bcf6506481eae4907c18f5e3e7902e629f5f6d684f9e7c32e85e3ddf0

COPY --from=ghcr.io/astral-sh/uv:0.11.16 /uv /uvx /bin/

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV UV_NO_DEV=1 \
    UV_COMPILE_BYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY app ./app
COPY migrations ./migrations
COPY scripts/init_liveness_model.py ./scripts/init_liveness_model.py
COPY alembic.ini ./alembic.ini

RUN mkdir -p /app/.local/liveness \
    && chown -R 10001:10001 /app/.local
USER 10001:10001

CMD ["sh", "-c", "alembic upgrade head && python -m scripts.init_liveness_model && exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --no-access-log"]
