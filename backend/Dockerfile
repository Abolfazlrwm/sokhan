# Pinned by digest (refreshed weekly by Dependabot); tag kept for readability.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml alembic.ini ./
COPY sokhan ./sokhan

RUN pip install --no-cache-dir .

RUN useradd --system --uid 1000 --create-home appuser \
    && mkdir -p /data/audio \
    && chown -R appuser:appuser /data
USER appuser

EXPOSE 8000

CMD ["uvicorn", "sokhan.main:app", "--host", "0.0.0.0", "--port", "8000"]
