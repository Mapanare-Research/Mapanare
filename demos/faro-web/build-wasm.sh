#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
mkdir -p "$here/build"
cd "$repo"
MAPANARE_RELEASE=1 MAPANARE_FORCE_PYTHON=1 PYTHONDONTWRITEBYTECODE=1 \
  .venv/bin/python -m mapanare emit-llvm --target wasm32 "$here/policy.mn" -o "$here/build/policy.ll"
clang-18 --target=wasm32 -O2 -c "$here/build/policy.ll" -o "$here/build/policy.o"
linker=$(command -v wasm-ld || find "$(rustc --print sysroot)/lib/rustlib" -name wasm-ld -type f -print -quit)
"$linker" --no-entry --export=transfer_action --gc-sections "$here/build/policy.o" -o "$here/build/policy.wasm"
