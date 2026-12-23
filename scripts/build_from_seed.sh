#!/usr/bin/env bash
# build_from_seed.sh — Build the Mapanare compiler from source, no Python.
#
#   1. The seed (checked-in LLVM IR of the compiler) is compiled and linked
#      with the runtime in this tree.
#   2. The seed compiles mapanare/self      → stage 1
#   3. Stage 1 compiles the same source     → stage 2, installed as ./mnc
#
# See bootstrap/seed/README.md. scripts/verify_fixed_point.py is the stricter
# check: it requires stage 2 to reproduce itself exactly.
#
# Requirements: clang, gcc (or CC), gzip; llvm-as for --verify. No Python.
#
# Usage:
#   bash scripts/build_from_seed.sh              # build ./mnc
#   bash scripts/build_from_seed.sh --verify     # build + check every golden
#   bash scripts/build_from_seed.sh --keep       # keep intermediate files
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SELF_DIR="${ROOT}/mapanare/self"
NATIVE_DIR="${ROOT}/runtime/native"
SEED_DIR="${ROOT}/bootstrap/seed"
SEED="mnc-sysv.ll.gz"
SOURCE="${SELF_DIR}/mnc_all.mn"
OUTPUT="${ROOT}/mnc"
CC="${CC:-gcc}"
VERSION="$(tr -d '[:space:]' < "${ROOT}/VERSION")"
KEEP="${KEEP:-}"
VERIFY=""
for arg in "$@"; do
    case "${arg}" in
        --keep) KEEP=1 ;;
        --verify) VERIFY=1 ;;
        *) echo "error: unknown option ${arg}" >&2; exit 2 ;;
    esac
done

case "$(uname -s)" in
    Linux) LINK_FLAGS=(-no-pie -rdynamic -lm -lpthread -ldl) ;;
    Darwin) LINK_FLAGS=(-lm -lpthread -Wl,-stack_size,0x4000000) ;;
    *)
        echo "error: this script supports Linux and macOS" >&2
        echo "Use python scripts/build_stage1.py instead." >&2
        exit 1
        ;;
esac

# Self-compilation needs a large stack (recursive descent parser + lowering)
ulimit -s unlimited 2>/dev/null || ulimit -s 262144 2>/dev/null || true

echo "=== Mapanare: bootstrap from seed (no Python) ==="

# --- Validate seed ---
[ -f "${SEED_DIR}/${SEED}" ] || { echo "error: seed not found: ${SEED_DIR}/${SEED}" >&2; exit 1; }
[ -f "${SOURCE}" ] || { echo "error: source not found: ${SOURCE}" >&2; exit 1; }
if command -v sha256sum >/dev/null 2>&1; then
    SHA256=(sha256sum)
else
    SHA256=(shasum -a 256)
fi
EXPECTED="$(awk -v name="${SEED}" '$2 == name {print $1}' "${SEED_DIR}/SHA256SUMS")"
ACTUAL="$("${SHA256[@]}" "${SEED_DIR}/${SEED}" | awk '{print $1}')"
if [ -z "${EXPECTED}" ] || [ "${EXPECTED}" != "${ACTUAL}" ]; then
    echo "error: ${SEED} does not match bootstrap/seed/SHA256SUMS" >&2
    exit 1
fi
echo "  Seed checksum: OK"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/mapanare-seed.XXXXXXXX")"
echo "  Intermediate files: ${WORK}"

# link IR OUTPUT — compile a compiler's IR and link it with the runtime
link() {
    clang -c -O2 -Wno-override-module "$1" -o "$2.o"
    "${CC}" "${WORK}/main.o" "$2.o" "${WORK}/core.o" "${WORK}/runtime.o" "${LINK_FLAGS[@]}" -o "$2"
}

echo ""
echo "[1/4] Building the runtime and the seed compiler"
CFLAGS=(-c -O2 -Wall -Wextra "-DMAPANARE_VERSION=\"${VERSION}\"" -I "${NATIVE_DIR}")
"${CC}" "${CFLAGS[@]}" "${NATIVE_DIR}/mapanare_core.c" -o "${WORK}/core.o"
"${CC}" "${CFLAGS[@]}" "${NATIVE_DIR}/mapanare_runtime.c" -o "${WORK}/runtime.o"
"${CC}" "${CFLAGS[@]}" "${SELF_DIR}/mnc_main.c" -o "${WORK}/main.o"
gzip -dc "${SEED_DIR}/${SEED}" > "${WORK}/seed.ll"
link "${WORK}/seed.ll" "${WORK}/mnc-seed"

echo "[2/4] Seed compiles mapanare/self → stage 1"
"${WORK}/mnc-seed" emit-llvm "${SOURCE}" > "${WORK}/stage1.ll" || {
    status=$?
    echo "error: the seed could not compile ${SOURCE}" >&2
    echo "Check the diagnostics above. If the source now needs a feature the seed lacks, land that" >&2
    echo "feature first and refresh the seed: python scripts/verify_fixed_point.py --update-seed" >&2
    exit "${status}"
}
test -s "${WORK}/stage1.ll" || { echo "error: seed emitted empty stage 1 IR" >&2; exit 1; }
link "${WORK}/stage1.ll" "${WORK}/mnc-stage1"

echo "[3/4] Stage 1 compiles mapanare/self → stage 2"
"${WORK}/mnc-stage1" emit-llvm "${SOURCE}" > "${WORK}/stage2.ll"
test -s "${WORK}/stage2.ll" || { echo "error: stage 1 emitted empty stage 2 IR" >&2; exit 1; }
link "${WORK}/stage2.ll" "${WORK}/mnc"

echo "[4/4] Checking the result"
"${WORK}/mnc" emit-llvm "${ROOT}/tests/golden/01_hello.mn" > "${WORK}/hello.ll"
grep -q "^define" "${WORK}/hello.ll" || { echo "error: the new compiler emits no code" >&2; exit 1; }
if [ -n "${VERIFY}" ]; then
    command -v llvm-as >/dev/null 2>&1 || { echo "error: --verify needs llvm-as" >&2; exit 1; }
    PASS=0; FAIL=0
    for mn in "${ROOT}"/tests/golden/*.mn; do
        if "${WORK}/mnc" emit-llvm "${mn}" > "${WORK}/golden.ll" 2>"${WORK}/golden.err" \
            && llvm-as "${WORK}/golden.ll" -o /dev/null 2>>"${WORK}/golden.err"; then
            PASS=$((PASS + 1))
        else
            FAIL=$((FAIL + 1))
            echo "  FAIL: $(basename "${mn}")" >&2
            head -3 "${WORK}/golden.err" >&2
        fi
    done
    echo "  Goldens: ${PASS} pass, ${FAIL} fail"
    [ "${FAIL}" -eq 0 ] || exit 1
fi

mv "${WORK}/mnc" "${OUTPUT}"
if [ -z "${KEEP}" ]; then
    rm -rf "${WORK}"
fi

echo ""
echo "=== Success: ${OUTPUT} ==="
echo "  Usage: ./mnc <file.mn>           (compile and run, default)"
echo "         ./mnc emit-llvm <file.mn> (compile to LLVM IR)"
