FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.6 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project && mkdir /data && chown 10001 /data
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1 PATH="/app/.venv/bin:$PATH" COLLECTOR_DB=/data/collector.sqlite3
COPY src/ src/
ARG VERSION=dev
ARG REVISION=local
RUN python -c 'import os; from notification_collector.version import VERSION; assert os.environ["VERSION"] in ("dev", VERSION)'
LABEL org.opencontainers.image.source="https://github.com/callme-waffle/relay" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"
USER 10001
ENTRYPOINT ["python", "-m", "notification_collector"]
