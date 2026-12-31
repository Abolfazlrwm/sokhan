# TinyASR's library for ENGINE=tinyasr. scripts/build_tinyasr.sh pins the
# source commit and the Rust toolchain; rustup's installer is checked against
# the checksum published for this version. Built on the runtime base image,
# so the library links against the same C library.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS tinyasr
ARG RUSTUP_VERSION=1.29.4
ARG RUSTUP_SHA256_X86_64=dd881cd289f588cae10e098b675fe77e2dc66cba7246a2ef2381f33a0f363c13
ARG RUSTUP_SHA256_AARCH64=62688ed6e38d7331725d3d7d6029811188350be85d74f07f6edf22929a8a9125
ENV RUSTUP_HOME=/opt/rustup CARGO_HOME=/opt/cargo PATH=/opt/cargo/bin:$PATH
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gcc git libc6-dev \
    && rm -rf /var/lib/apt/lists/*
RUN arch="$(uname -m)" \
    && case "$arch" in \
        x86_64) checksum="$RUSTUP_SHA256_X86_64" ;; \
        aarch64) checksum="$RUSTUP_SHA256_AARCH64" ;; \
        *) echo "no rustup checksum for $arch" >&2; exit 1 ;; \
    esac \
    && curl --proto '=https' --tlsv1.2 -sSfo /tmp/rustup-init \
        "https://static.rust-lang.org/rustup/archive/${RUSTUP_VERSION}/${arch}-unknown-linux-gnu/rustup-init" \
    && echo "${checksum}  /tmp/rustup-init" | sha256sum -c - \
    && chmod +x /tmp/rustup-init \
    && /tmp/rustup-init -y --no-modify-path --profile minimal --default-toolchain none \
    && rm /tmp/rustup-init
COPY scripts/build_tinyasr.sh /tmp/build_tinyasr.sh
RUN sh /tmp/build_tinyasr.sh /src

# Pinned by digest (refreshed weekly by Dependabot); tag kept for readability.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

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

COPY --from=tinyasr /src/target/release/libtinyasr.so /usr/local/lib/libtinyasr.so
COPY --from=tinyasr /src/LICENSE /usr/share/licenses/tinyasr/LICENSE
ENV TINYASR_LIBRARY=/usr/local/lib/libtinyasr.so

RUN useradd --system --uid 1000 --create-home appuser \
    && mkdir -p /data/audio \
    && chown -R appuser:appuser /data
USER appuser

EXPOSE 8000

CMD ["uvicorn", "sokhan.main:app", "--host", "0.0.0.0", "--port", "8000"]
