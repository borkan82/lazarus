# The internal engine API (engine.api): rules only, no generated code, no Docker socket.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/engine/.venv

WORKDIR /engine
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

USER nobody
EXPOSE 8000
CMD ["/engine/.venv/bin/uvicorn", "engine.api:app", "--host", "0.0.0.0", "--port", "8000"]
