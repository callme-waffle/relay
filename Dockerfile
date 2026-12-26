FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.6 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project && mkdir /data && chown 10001 /data
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1 PATH="/app/.venv/bin:$PATH" COLLECTOR_DB=/data/collector.sqlite3
COPY src/ src/
USER 10001
ENTRYPOINT ["python", "-m", "notification_collector"]
