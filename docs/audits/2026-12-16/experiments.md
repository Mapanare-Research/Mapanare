# How to reproduce the Python and Rust experiments

[Audit overview](README.md) · [Migration design](migration.md) · [Verification record](verification.md)

These examples run from the repository root on Linux x86-64. Use Bash, the project's Python environment, Clang, GCC, binutils, Rust with edition 2024 support, and a built runtime archive. The audit reused the existing checkout's `.venv` and `runtime/native/libmapanare_rt.a`. See [the build targets](../../../Makefile) for a clean machine. Check the working directory before each block. Use fresh temporary directories to avoid loading stale binaries. The scripts leave their output in the printed temporary directories.

The Python code below is trusted test input. The binding command can write a Python file with the same stem as the input. Keep the original and generated files separate. Never import a wrapper that points to a library you have not built or inspected.

## 1. Call a real example from Rust

This is the shortest demonstration. It copies [the existing prime counter](../../../examples/python_to_native/prime_sieve.py) unmodified. The compiler emits a Mapanare file, a Python wrapper and a shared object. The small Rust host declares **one** function manually. It never calls the exported Boolean helper. There is no Rust code generator involved.

```bash
set -eu
export MAPANARE_RELEASE=1
py="$PWD/.venv/bin/python"
d=$(mktemp -d)
echo "$d"
cp examples/python_to_native/prime_sieve.py "$d/reference.py"
"$py" -m mapanare transpile "$d/reference.py" -o "$d/primes.mn"
"$py" -m mapanare bind --lang python "$d/primes.mn" -o "$d"
cd "$d"
nm -D --defined-only libprimes.so | grep -E ' (count_primes|is_prime)$'
cat > count.rs <<'RS'
unsafe extern "C" { fn count_primes(limit: i64) -> i64; }
fn main() {
    for (n, expected) in [(0,0), (2,0), (3,1), (10,4), (100,25), (1000,168), (2_000_000,148933)] {
        assert_eq!(unsafe { count_primes(n) }, expected);
    }
    println!("7 Rust checks passed");
}
RS
rustc --edition 2024 -O count.rs -L . -l dylib=primes -o count
LD_LIBRARY_PATH="$d" ./count
"$py" - <<'PY'
import reference, primes
for n in list(range(501))+[1000,10000,2000000]:
    assert reference.count_primes(n)==primes.count_primes(n), n
print("504 Python checks passed")
PY
```

Expected output includes `7 Rust checks passed`, `148933`, and `504 Python checks passed`. Importing the reference runs its top-level prime count once. The exported function counts primes **strictly below** the limit. At 2 the answer is zero. In this bounded fixture the original Python function, native export, and known prime counts agree. A generated brace-syntax deprecation warning is expected at this revision.

## 2. Reproduce the scalar and batch comparison

Start another Bash session from the repo root. This block creates a clean directory, builds both libraries, calls the Mapanare one from Rust and uses identical Python wrapper code for the two native implementations. It is intentionally small enough to inspect in full. Run on an idle machine for a new estimate.

```bash
set -eu
export MAPANARE_RELEASE=1
py="$PWD/.venv/bin/python"
d=$(mktemp -d)
echo "scratch $d"
cat > "$d/reference.py" <<'PY'
def score(x: int, y: int) -> int:
    return 3 * x + 2 * y

def batch(n: int) -> int:
    total = 0
    for i in range(n):
        total += (i * 17 + 11) % 97
    return total
PY
"$py" -m mapanare transpile "$d/reference.py" -o "$d/kernel.mn"
cat "$d/kernel.mn"
"$py" -m mapanare bind --lang python "$d/kernel.mn" -o "$d"
cd "$d"
test -s libkernel.so
nm -D --defined-only libkernel.so | grep -E ' (batch|score)$'
cat > host.rs <<'RS'
unsafe extern "C" {
    fn score(x: i64, y: i64) -> i64;
    fn batch(n: i64) -> i64;
}

fn main() {
    // The inputs bound every intermediate to signed 64-bit range.
    for x in -50_i64..=50 {
        for y in -50_i64..=50 {
            assert_eq!(unsafe { score(x, y) }, 3*x + 2*y);
        }
    }
    for n in [0_i64, 1, 2, 96, 97, 98, 1000, 100000] {
        let expected: i64 = (0..n).map(|i| (i*17 + 11) % 97).sum();
        assert_eq!(unsafe { batch(n) }, expected);
    }
    println!("Rust passed 10,201 pairs and 8 batches");
}
RS
rustc --edition 2024 -O host.rs -L . -l dylib=kernel -o host
LD_LIBRARY_PATH="$d" ./host
cat > direct.rs <<'RS'
#[unsafe(no_mangle)]
pub extern "C" fn score(x: i64, y: i64) -> i64 { 3*x + 2*y }
#[unsafe(no_mangle)]
pub extern "C" fn batch(n: i64) -> i64 {
    (0..n).map(|i| (i*17 + 11) % 97).sum()
}
RS
rustc --edition 2024 --crate-type cdylib -C opt-level=2 direct.rs -o libdirect.so
sed 's/libkernel.so/libdirect.so/g' kernel.py > direct.py
"$py" - <<'PY'
import kernel, direct, reference, timeit, statistics, random
print('reference, Mapanare, Rust')
for x in range(-50,51):
    for y in range(-50,51):
        assert kernel.score(x,y) == reference.score(x,y) == direct.score(x,y)
for n in [0, 1, 2, 96, 97, 98, 1000, 100000]:
    assert kernel.batch(n) == reference.batch(n) == direct.batch(n)
print('all equal')
rng=random.Random(20261216)
for expr, k in [('score(7, 9)', 100000), ('batch(10)', 10000), ('batch(1000)', 1000), ('batch(100000)', 10)]:
    timers=[timeit.Timer('m.'+expr, globals={'m': m}) for m in (reference, kernel, direct)]
    for t in timers: t.timeit(number=k)
    samples=[[],[],[]]
    for _ in range(11):
        for i in rng.sample(range(3), 3):
            samples[i].append(round(timers[i].timeit(number=k)*1e6/k,5))
    for s in samples:
        print(expr, statistics.median(s), s)
PY
uname -m; lscpu | grep 'Model name'; sha256sum libkernel.so libdirect.so; stat --format='%n %s' libkernel.so libdirect.so
```

The unmodified output of `transpile` sufficed. `bind --lang python` was used for its shared-library side effect. Printing or checking the two symbols is only the first check. A symbol table does not specify parameter layout, return convention or ownership. The explicit input bounds above keep intermediate values representable. The Rust implementation uses the **same mathematical operation** with a Rust iterator. Backend optimizations, compiler versions and generated machine code can differ.

### Recorded measurements

Each value is microseconds per call, measured from Python. The main table uses the median of eleven samples. Each sample timed 100,000 calls of `score`, 10,000 of the ten-iteration loop, 1,000 of the thousand-iteration loop or ten of the largest loop. One full warmup per implementation and case preceded the randomized order. No memory tracing, compilation or process startup was in these timings. Both three-way runs used this protocol.

| Workload | CPython | Mapanare via ctypes | Rust via ctypes | CPython time ÷ Mapanare time | Mapanare time ÷ Rust time |
|---|---:|---:|---:|---:|---:|
| `score(7,9)` | 0.04216 | 0.34336 | 0.33170 | 0.12× | 1.04× |
| `batch(10)` | 0.39778 | 0.30697 | 0.23972 | 1.30× | 1.28× |
| `batch(1000)` | 54.91408 | 3.72894 | 1.20556 | 14.73× | 3.09× |
| `batch(100000)` | 5,629.10168 | 306.92550 | 82.47388 | 18.34× | 3.72× |

Rust and Mapanare both paid for the Python call. For a single small expression that cost dominated. At the largest size, Mapanare saved about 5.32 ms versus Python and Rust saved another 0.224 ms versus Mapanare. An earlier seven-sample, unrandomized two-way run gave 5.546 ms versus 0.276 ms at that size. Use the three-way result for decisions. Timing varies on this workstation.

This loop generates its data internally. It measures neither transferring arrays nor traversing Python objects. The speedup cannot be applied to a request handler, an AI model, a vectorized library or the compiler. Build time, binary stripping, distribution cost, Rust calling Rust directly, PyO3, and long-running memory use are outside this timing. The Rust host is a correctness test.

### Repeat with other audit work running

Running the printed block again produced the same library hashes and passed all comparisons. The absolute times changed while the separate compiler checks were running. [Raw samples from the repeat](timings.csv) preserve the eleven rounds. The first run is summarized above. Treat the two runs as a sensitivity check on one machine.

| Workload | CPython µs | Mapanare µs | Rust µs |
|---|---:|---:|---:|
| Scalar | 0.05865 | 0.53425 | 0.55442 |
| 10 iterations | 0.60323 | 0.47010 | 0.40287 |
| 1,000 iterations | 73.08905 | 4.55137 | 1.51215 |
| 100,000 iterations | 7,721.75123 | 383.59859 | 120.46420 |

## 3. Try to falsify the translation

Run from the repo root. This block deliberately continues after failed commands so their statuses can be read. Capture both standard output and status. For the C path the requested optimization level controls Mapanare MIR, while the host C compiler stays at `-O0`. For LLVM the same flag is passed to Mapanare and Clang. Count a clear rejection by a future strict translator as a safe refusal and exclude it from the supported set.

```bash
ulimit -c 0
set +e
set -o pipefail
export MAPANARE_RELEASE=1
py="$PWD/.venv/bin/python"
d=$(mktemp -d)
echo "$d"
printf '%s\n' 'print(-7 // 3)' 'print(-7 % 3)' 'print(7 / 2)' > "$d/mathcase.py"
printf '%s\n' 'assert False' 'print(1)' > "$d/assertcase.py"
printf '%s\n' 'try:' '    print(1)' 'except ValueError:' '    print(2)' > "$d/exceptcase.py"
for c in mathcase assertcase exceptcase; do
    echo "$c"; "$py" "$d/$c.py"; echo "python rc=$?"
    "$py" -m mapanare transpile "$d/$c.py" -o "$d/$c.mn"
    if ! test -s "$d/$c.mn"; then continue; fi
    for opt in -O0 -O2; do
        echo "$opt"
        "$py" -m mapanare run "$opt" "$d/$c.mn"
        echo "C run rc=$?"
        "$py" -m mapanare emit-llvm "$opt" "$d/$c.mn" -o "$d/out.ll" &&
            clang "$opt" "$d/out.ll" runtime/native/libmapanare_rt.a -lm -lpthread -ldl -o "$d/out" &&
            "$d/out"
        echo "LLVM run rc=$?"
    done
done

```

| Input | CPython | Bootstrap C and LLVM at `-O0` | Bootstrap C and LLVM at `-O2` |
|---|---|---|---|
| Signed floor division, remainder, integer true division | `-3, 2, 3.5` | `-2, -1, 3` | `-3, 2, 3` |
| Failing assertion, then print | AssertionError, exit 1, no stdout | `1`, exit 0 | `1`, exit 0 |
| No exception in try | `1` | `1, 2` | `1, 2` |

The similarity across backends implicates the shared importer and optimization stages. `mapanare/from_python.py:38–40,528–536,901–915` conflates two operations, turns assertions into comments and emits the exception body inline. `mapanare/mir_opt.py:356–365` and the runtime arithmetic use different signed rounding. A positive example alone would have missed every row.

## 4. Inspect the export boundary without calling a malformed wrapper

```bash
.venv/bin/python - <<'PY'
from pathlib import Path
from mapanare.bind import generate_bindings, extract_binding_spec
from mapanare.cli import _compile_to_llvm_ir
s = "fn ids(xs: List<Int>) -> List<Int>:\n    return xs\n"
print(generate_bindings(s, "python")[-260:])
for prefix in ("", "import math_lib\n", "import math_lib\npub "):
    s = prefix + "fn inc(x: Int) -> Int:\n    return x + 1\n"
    ir = _compile_to_llvm_ir(s, str(Path("examples/bind/probe.mn").resolve()), ffi_mode=True)
    print(repr(prefix), [f.name for f in extract_binding_spec(s).functions],
          [line for line in ir.splitlines() if line.startswith("define") and "@inc(" in line])
PY
```

The generator emitted `_lib.ids.argtypes = [None]` and `_lib.ids.restype = None` for the list function. For `inc` the wrapper specification included the name in all three cases. The generated IR defined it in cases one and three. No invalid call was made. The correct negative test should fail during signature extraction, before the wrapper reaches a user.
