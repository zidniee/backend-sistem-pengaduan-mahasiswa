# syntax=docker/dockerfile:1

FROM python:3.12-slim AS builder-prod

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements-lock.txt /build/requirements-lock.txt
RUN pip install --upgrade pip \
    && pip install -r /build/requirements-lock.txt


FROM python:3.12-slim AS runtime-base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    APP_HOST="0.0.0.0" \
    APP_PORT="8000" \
    UPLOAD_DIR="/app/uploads"

WORKDIR /app

RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid 10001 --create-home --home-dir /home/appuser --shell /sbin/nologin appuser \
    && mkdir -p /app/uploads/reports /app/uploads/aspirations \
    && chown -R appuser:appuser /app/uploads

COPY --from=builder-prod /opt/venv /opt/venv
COPY --chown=appuser:appuser alembic.ini /app/alembic.ini
COPY --chown=appuser:appuser alembic /app/alembic
COPY --chown=appuser:appuser app /app/app


FROM runtime-base AS test

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory /app

COPY requirements-test.txt /tmp/requirements-test.txt
RUN pip install --no-cache-dir --disable-pip-version-check -r /tmp/requirements-test.txt \
    && rm -f /tmp/requirements-test.txt

COPY --chown=appuser:appuser pytest.ini /app/pytest.ini
COPY --chown=appuser:appuser test /app/test

USER appuser

CMD ["pytest", "-v", "-o", "cache_dir=/tmp/pytest_cache"]


FROM runtime-base AS runtime

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, sys, urllib.request; port = os.getenv('APP_PORT', '8000'); sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=3).status == 200 else 1)"]

CMD ["sh", "-c", "exec uvicorn app.main:app --host \"${APP_HOST:-0.0.0.0}\" --port \"${APP_PORT:-8000}\" --proxy-headers --forwarded-allow-ips \"*\""]
