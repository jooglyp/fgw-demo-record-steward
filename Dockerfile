# syntax=docker/dockerfile:1.7
# Image for the API, the worker and the scheduled import. One image, three commands.
# It carries the offline profile only: no model file and no model runtime. The optional
# local language model is installed and downloaded on a developer machine, never here.

FROM python:3.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.14 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
# Dependencies first, from the lock file, so this layer is reused when only source changes.
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable

FROM python:3.12-slim-bookworm AS runtime
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
# The service reads fixtures/catalog.json and the two ledger files, which stand in for an
# external system, and the API reads fixtures/identities.json. All of it is synthetic.
COPY fixtures ./fixtures
COPY LICENSE README.md ./
# Traces and the local notification file are the only files the application writes.
RUN mkdir -p /app/var/traces && chown -R app:app /app/var
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    RECORD_STEWARD_HOST=0.0.0.0 \
    RECORD_STEWARD_PORT=8080 \
    RECORD_STEWARD_SOURCE_DIR=/app \
    RECORD_STEWARD_TRACE_DIR=/app/var/traces \
    RECORD_STEWARD_NOTIFY_FILE=/app/var/notifications.jsonl
USER 10001:10001
EXPOSE 8080
# uvicorn and the worker both finish the request or the unit of work in hand on SIGTERM.
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=5 \
  CMD ["python", "-c", "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ['RECORD_STEWARD_PORT']+'/healthz', timeout=2)"]
CMD ["record-steward", "serve"]
