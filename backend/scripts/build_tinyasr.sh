#!/bin/sh
# Builds TinyASR's shared library with its C API (ENGINE=tinyasr) from a
# pinned commit of github.com/dkaraush/tinyasr (Apache-2.0) with a pinned
# Rust toolchain. Only the sources are fetched: that repository also keeps
# every language pack, over 1 GB. Used by the API image and by CI.
#
#   sh scripts/build_tinyasr.sh DIRECTORY
#   -> DIRECTORY/target/release/libtinyasr.so and DIRECTORY/LICENSE
set -eu

TINYASR_COMMIT=c2e03f26442ab2e4b9e14c3919a85eede2f86d84
RUST_TOOLCHAIN=1.101.0

mkdir -p "$1"
cd "$1"
git init --quiet .
git remote add origin https://github.com/dkaraush/tinyasr.git
git sparse-checkout set --no-cone /Cargo.toml /LICENSE /src/ /include/
git fetch --quiet --depth 1 --filter=blob:none origin "$TINYASR_COMMIT"
git checkout --quiet FETCH_HEAD
rustup toolchain install "$RUST_TOOLCHAIN" --profile minimal
cargo "+$RUST_TOOLCHAIN" rustc --release --lib --features c-api --crate-type cdylib
