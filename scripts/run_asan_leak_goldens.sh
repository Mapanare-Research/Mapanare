#!/usr/bin/env bash
# Compile, link and run every golden under LeakSanitizer and record one row
# each. This checks the COMPILED output. scripts/run_asan_goldens.sh checks the
# compiler itself. scripts/check_leak_summary.py turns the rows into a verdict;
# this script only fails when it cannot run at all.
#
# Per golden, unoptimized where that is possible:
#   mnc-stage1 emit-llvm t.mn        -> t.ll
#   llvm-as t.ll                        verify
#   llc t.ll                         -> t.o     (route "llc")
#   clang -O0 -c t.ll                -> t.o     (route "coro")
#   clang -fsanitize=address t.o rt  -> t.exe
#   ./t.exe under LSan, stdout compared as bytes with the recorded output
#
# llc cannot select calls to coroutine intrinsics. They must be split by the
# coroutine passes, which clang runs at every level, -O0 included.
#
# Classes:
#   CLEAN            exit 0, no finding, output not contradicted
#   LEAK             LSan reported leaks beyond the suppressions
#   EMIT_FAIL        the compiler failed or printed nothing
#   VERIFY_FAIL      llvm-as rejected the module
#   LOWER_FAIL       no object file
#   LINK_FAIL        no executable
#   TIMEOUT          a step ran out of time; the "detail" column names it
#   CRASH            the program died from a signal
#   SANITIZER        ASan reported something other than a leak
#   RUN_FAIL         any other nonzero exit
#   OUTPUT_MISMATCH  exit 0, no finding, wrong output
#
# The "output" column is ok, diff, or none when no output is recorded.
#
# Env overrides:
#   MAPANARE_ROOT    repo root (default: $(pwd))
#   ASAN_LEAK_OUTDIR output directory (default: /tmp/asan-leak). It must be new,
#                    empty, or left by an earlier run of this script.
#   SUPPRESSIONS     LSan suppression file
#   JOBS             goldens at a time (default: up to 8)
set -u

ROOT=${MAPANARE_ROOT:-$(pwd)}
STAGE1=$ROOT/mapanare/self/mnc-stage1
RT=$ROOT/runtime/native/libmapanare_rt.a
OUTDIR=${ASAN_LEAK_OUTDIR:-/tmp/asan-leak}
SUPPRESSIONS=${SUPPRESSIONS:-$ROOT/scripts/asan_leak_suppressions.txt}
MARKER=.mapanare-asan-leak

# Prints one TSV row for the golden $1. Everything it writes is under $OUTDIR.
run_one() {
  local mn=$1 t src base ll obj route=- rc=- rrc=- bytes=0 count=0 frame=- output=none detail=-
  t=$(basename "$mn" .mn)
  src=$mn
  base=$OUTDIR/$t
  ll=$base.ll
  obj=$base.o

  row() {
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
      "$t" "$rc" "$rrc" "$count" "$bytes" "$frame" "$1" "$route" "$output" "$detail" > "$base.row"
  }
  # step NAME CLASS SECONDS STDERR COMMAND... — records a row on failure.
  step() {
    local name=$1 class=$2 seconds=$3 err=$4 status
    shift 4
    timeout -k 5 "$seconds" "$@" 2> "$err"
    status=$?
    [ "$name" = emit ] && rc=$status
    [ $status -eq 0 ] && return 0
    detail=$name
    if [ $status -eq 124 ] || [ $status -eq 137 ]; then row TIMEOUT; else row "$class"; fi
    return 1
  }

  mkdir -p "$base.cwd"
  if grep -q '"/tmp' "$mn"; then
    # These fixtures use fixed names in /tmp and list it. Give each a directory
    # of its own, so that other programs change neither the files nor the count.
    mkdir -p "$base.cwd/tmp"
    src=$base.mn
    sed "s#\"/tmp#\"$base.cwd/tmp#g" "$mn" > "$src"
  fi

  step emit EMIT_FAIL 60 "$base.compile.err" "$STAGE1" emit-llvm "$src" > "$ll" || return 0
  if [ ! -s "$ll" ]; then detail=empty; row EMIT_FAIL; return 0; fi
  step verify VERIFY_FAIL 60 "$base.link.err" llvm-as "$ll" -o /dev/null || return 0
  if grep -qE 'call [^@]*@llvm\.coro\.' "$ll"; then
    route=coro
    step lower LOWER_FAIL 60 "$base.link.err" \
      clang -c -O0 -fPIC -Wno-override-module "$ll" -o "$obj" || return 0
  else
    route=llc
    step lower LOWER_FAIL 60 "$base.link.err" \
      llc -filetype=obj -relocation-model=pic "$ll" -o "$obj" || return 0
  fi
  step link LINK_FAIL 60 "$base.link.err" \
    clang -fsanitize=address -fPIE "$obj" "$RT" -lm -lpthread -ldl -o "$base.exe" || return 0

  # Suppressions must go through LSAN_OPTIONS. ASan's own list only accepts
  # interceptor_* entries. halt_on_error=0 lets the exit-time leak check run.
  (cd "$base.cwd" && exec env \
    ASAN_OPTIONS=detect_leaks=1:leak_check_at_exit=1:halt_on_error=0:symbolize=1 \
    LSAN_OPTIONS="suppressions=$SUPPRESSIONS:print_suppressions=0" \
    timeout -k 5 30 "$base.exe") < /dev/null > "$base.run.out" 2> "$base.run.err"
  rrc=$?

  # "SUMMARY: AddressSanitizer: 19 byte(s) leaked in 6 allocation(s)."
  read -r bytes count < <(sed -nE \
    's/^SUMMARY: AddressSanitizer: ([0-9]+) byte\(s\) leaked in ([0-9]+) allocation.*/\1 \2/p' \
    "$base.run.err" | head -1)
  : "${bytes:=0}" "${count:=0}"
  # The first allocating frame that is not the interceptor itself.
  frame=$(grep -m1 -oE '#1 0x[0-9a-f]+ in [a-zA-Z_][a-zA-Z_0-9]*' "$base.run.err" | awk '{print $NF}')
  : "${frame:=-}"
  local expected=$ROOT/tests/integration/expected/$t.expected
  if [ -f "$expected" ]; then
    if cmp -s "$base.run.out" "$expected"; then output=ok; else output=diff; fi
  fi

  if [ $rrc -eq 124 ] || [ $rrc -eq 137 ]; then detail=run; row TIMEOUT
  elif grep -q 'ERROR: AddressSanitizer' "$base.run.err"; then
    detail=$(sed -nE 's/.*ERROR: AddressSanitizer:? ([A-Za-z-]+).*/\1/p' "$base.run.err" | head -1)
    : "${detail:=report}"
    row SANITIZER
  elif [ $rrc -gt 128 ]; then detail=signal-$((rrc - 128)); row CRASH
  elif [ "$bytes" -gt 0 ]; then row LEAK
  elif [ $rrc -ne 0 ]; then row RUN_FAIL
  elif [ $output = diff ]; then row OUTPUT_MISMATCH
  else row CLEAN
  fi
}

if [ "${1:-}" = --one ]; then
  run_one "$2"
  exit 0
fi

for need in "$STAGE1" "$RT" "$SUPPRESSIONS"; do
  [ -f "$need" ] || { echo "ERROR: $need not found" >&2; exit 2; }
done
[ -x "$STAGE1" ] || { echo "ERROR: $STAGE1 is not executable" >&2; exit 2; }
for tool in clang llc llvm-as timeout; do
  command -v "$tool" > /dev/null || { echo "ERROR: $tool not found" >&2; exit 2; }
done

# Clear only what an earlier run of this script left behind.
case "$OUTDIR" in
  /*) ;;
  *) echo "ERROR: ASAN_LEAK_OUTDIR must be an absolute path: $OUTDIR" >&2; exit 2 ;;
esac
case "$OUTDIR" in
  *[!A-Za-z0-9/._+-]*) echo "ERROR: ASAN_LEAK_OUTDIR has unsupported characters: $OUTDIR" >&2; exit 2 ;;
esac
if [ -L "$OUTDIR" ]; then
  echo "ERROR: ASAN_LEAK_OUTDIR is a symbolic link: $OUTDIR" >&2
  exit 2
fi
mkdir -p "$OUTDIR" || exit 2
if [ ! -O "$OUTDIR" ]; then
  echo "ERROR: ASAN_LEAK_OUTDIR belongs to another user: $OUTDIR" >&2
  exit 2
fi
if [ -n "$(ls -A "$OUTDIR")" ]; then
  if [ ! -f "$OUTDIR/$MARKER" ]; then
    echo "ERROR: $OUTDIR has files that this script did not write. Choose a new directory." >&2
    exit 2
  fi
  find "$OUTDIR" -mindepth 1 -delete || exit 2
fi
touch "$OUTDIR/$MARKER"

CORES=$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)
JOBS=${JOBS:-$((CORES < 8 ? CORES : 8))}
TSV=$OUTDIR/asan-leak-summary.tsv
export ASAN_LEAK_OUTDIR=$OUTDIR MAPANARE_ROOT=$ROOT SUPPRESSIONS
printf '%s\0' "$ROOT"/tests/golden/*.mn | xargs -0 -n 1 -P "$JOBS" bash "$0" --one

# Rows are assembled in fixture order. A golden without one is missing from the
# summary, which the checker rejects.
printf 'test\tcompile_rc\trun_rc\tleak_count\tleak_bytes\tfirst_frame\tclass\troute\toutput\tdetail\n' > "$TSV"
for mn in "$ROOT"/tests/golden/*.mn; do
  row=$OUTDIR/$(basename "$mn" .mn).row
  [ -f "$row" ] && cat "$row" >> "$TSV"
done

echo
echo "=== Leak sweep of compiled goldens ==="
awk -F'\t' 'NR > 1 {n[$7]++; r[$8]++; t++}
  END {print "Total: " t + 0; for (c in n) print "  " c ": " n[c]; for (c in r) print "  via " c ": " r[c]}' "$TSV"
echo "TSV:  $TSV"
