# Pinned by digest (refreshed weekly by Dependabot); tag kept for readability.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# Debian security fixes published after the base digest was pinned (the
# digest itself is refreshed weekly by Dependabot). Without this step the
# image shipped OpenSSL 3.5.9 although 3.5.10 fixed 13 CVEs in it.
# OS_PACKAGES_REFRESH is referenced below, so a new value (CI passes the date)
# rebuilds this layer instead of restoring a stale one from the build cache.
ARG OS_PACKAGES_REFRESH=local
RUN echo "OS package refresh: ${OS_PACKAGES_REFRESH}" \
    && apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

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
# pyproject.toml gained a dependency the lock does not provide. pip itself
# is not needed at runtime (and carried known CVEs), so it leaves the image.
RUN pip install --no-cache-dir --no-deps . && pip check \
    && pip uninstall --yes pip

RUN useradd --system --uid 1000 --create-home appuser \
    && mkdir -p /data/audio \
    && chown -R appuser:appuser /data
USER appuser

EXPOSE 8000

CMD ["uvicorn", "sokhan.main:app", "--host", "0.0.0.0", "--port", "8000"]
