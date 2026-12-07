# Pinned by digest (refreshed weekly by Dependabot); tag kept for readability.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Exact, hash-verified dependency versions (requirements.txt is generated
# from pyproject.toml by uv, see the header there): every build of a commit
# installs the same artifacts, and a replaced or tampered file fails the
# build. Installed before the source is copied, so code changes reuse the
# dependency layer.
COPY pyproject.toml requirements.txt alembic.ini ./
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

COPY sokhan ./sokhan
# --no-deps: everything comes from the lock; `pip check` fails the build when
# pyproject.toml gained a dependency the lock does not provide.
RUN pip install --no-cache-dir --no-deps . && pip check

RUN useradd --system --uid 1000 --create-home appuser \
    && mkdir -p /data/audio \
    && chown -R appuser:appuser /data
USER appuser

EXPOSE 8000

CMD ["uvicorn", "sokhan.main:app", "--host", "0.0.0.0", "--port", "8000"]
