#!/bin/sh
# Builds TinyASR's WebAssembly for the browser demo from the commit and the
# Rust toolchain backend/scripts/build_tinyasr.sh pins for the server: one
# thread with SIMD128, and the same with relaxed SIMD, which the page loads
# where the browser has it (TinyASR gives the same results with both). Only
# the sources are fetched, as for the server library.
#
#   sh space/build_tinyasr_wasm.sh DIRECTORY
#   -> DIRECTORY/tinyasr.wasm, DIRECTORY/tinyasr-relaxed.wasm, DIRECTORY/LICENSE
set -eu

pins="$(cd "$(dirname "$0")/.." && pwd)/backend/scripts/build_tinyasr.sh"
TINYASR_COMMIT=$(sed -n 's/^TINYASR_COMMIT=//p' "$pins")
RUST_TOOLCHAIN=$(sed -n 's/^RUST_TOOLCHAIN=//p' "$pins")
mkdir -p "$1"
out=$(cd "$1" && pwd)
source=$(mktemp -d)
trap 'rm -rf "$source"' EXIT

cd "$source"
git init --quiet .
git remote add origin https://github.com/dkaraush/tinyasr.git
git sparse-checkout set --no-cone /Cargo.toml /LICENSE /src/ /include/ /web/wasm/
git fetch --quiet --depth 1 --filter=blob:none origin "$TINYASR_COMMIT"
git checkout --quiet FETCH_HEAD
rustup toolchain install "$RUST_TOOLCHAIN" --profile minimal --target wasm32-unknown-unknown

cd web/wasm
RUSTFLAGS="-C target-feature=+simd128" \
  cargo "+$RUST_TOOLCHAIN" build --release --target wasm32-unknown-unknown
cp target/wasm32-unknown-unknown/release/tinyasr_web.wasm "$out/tinyasr.wasm"
RUSTFLAGS="-C target-feature=+simd128,+relaxed-simd" \
  cargo "+$RUST_TOOLCHAIN" build --release --target wasm32-unknown-unknown --target-dir target/relaxed
cp target/relaxed/wasm32-unknown-unknown/release/tinyasr_web.wasm "$out/tinyasr-relaxed.wasm"
cp "$source/LICENSE" "$out/LICENSE"
echo "TinyASR $TINYASR_COMMIT, rustc $(rustc "+$RUST_TOOLCHAIN" --version)"
sha256sum "$out/tinyasr.wasm" "$out/tinyasr-relaxed.wasm"
