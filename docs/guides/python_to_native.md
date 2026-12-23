# Moving a Python function to a native executable

Mapanare's experimental Python importer translates a restricted set of Python expressions and statements into Mapanare source. The compiler then produces a native executable or shared library through LLVM. This route needs a Python environment with the Mapanare package, the native runtime and a working compiler toolchain. The optional Rust binding contains declarations. The function implementation stays in the native library.

## Start with a reference result

Use a pure function with explicit numeric types, bounded inputs and no imports. From the repository root, use a fresh output directory. The example below counts primes strictly below two million. The expected answer is 148933.

```bash
work=$(mktemp -d)
src=examples/python_to_native/prime_sieve.py
python "$src" > "$work/expected"
python -m mapanare transpile "$src" -o "$work/primes.mn"
python -m mapanare build "$work/primes.mn" -o "$work/primes"
"$work/primes" > "$work/actual"
diff -u "$work/expected" "$work/actual"
```

Inspect `primes.mn` to see the inferred declarations and arithmetic helpers. The importer uses colons and indentation for statement blocks. Inline conditional expressions still require braces.

You can also run `python -m mapanare build "$src" -o "$work/primes"` directly. Both entry points use the same importer. A translation error reports the original Python filename and line. Later compiler diagnostics can refer to the generated Mapanare lines.

## Call the same function from Python and Rust

On Linux x86-64, continue with the temporary directory above. Use the Python CLI, Clang, a built native runtime archive and a Rust compiler with edition 2024 support. Generate each language's bindings in its own directory. Copy just the Python wrapper next to the Rust build so the two hosts load the same shared object.

```bash
(
    set -eu
    python -m mapanare bind --lang python "$work/primes.mn" -o "$work/python"
    python -m mapanare bind --lang rust --export count_primes "$work/primes.mn" -o "$work/rust"
    cp "$work/python/primes.py" "$work/rust/"
    cd "$work/rust"
    python - <<'PY'
import hashlib, json, pathlib
info = json.loads(pathlib.Path("primes.abi.json").read_text())
if info["abi_version"] != 1 or info["target"] != "x86_64-unknown-linux-gnu":
    raise SystemExit("unexpected ABI or target")
lib = pathlib.Path("libprimes.so")
if info["library"] != lib.name or hashlib.sha256(lib.read_bytes()).hexdigest() != info["library_sha256"]:
    raise SystemExit("library mismatch")
import primes
print(primes.count_primes(2_000_000))
PY
    cat > check.rs <<'RS'
mod primes;
fn main() {
    // SAFETY: The verified library takes and returns i64. This bound fits its arithmetic.
    let count = unsafe { primes::count_primes(2_000_000) };
    assert_eq!(count, 148_933);
    println!("{count}");
}
RS
    rustc --edition=2024 check.rs -L . -o check
    LD_LIBRARY_PATH="$PWD" ./check
)
```

Both hosts should print `148933`. The generated `primes.rs` declares the C interface. The versioned `primes.abi.json` records the module, compiler version, target, calling convention, selected signatures and library SHA-256 digest. Review the manifest and generated source together. The digest can detect a local mix-up. Trust still depends on the build and on which library the loader finds.

**Rust ABI v1** accepts `Int` as `i64`, `Float` as `f64` and a `Void` result as `()`. Booleans have no verified extension convention here. Strings, collections, structs, enums, generics and callbacks are outside this interface. Keep the source module small because the shared binding parser checks the whole module before Rust selection.

By default, binding generation considers every top-level function except `main` and names starting with `_`. Repeat `--export` to select the functions declared in Rust and recorded in the manifest. In this example `is_prime` returns a Boolean, so only `count_primes` is selected. Other symbols can remain visible in the library. The CLI verifies the native library and selected exports before publication. Compile and test your Rust caller separately.

For a larger comparison, keep the Python reference and run `python -m pytest -q -rs tests/python_compat/test_rust_consumer.py tests/bind/test_rust_binding.py`. The [two-host walkthrough](../audits/2026-12-16/experiments.md#1-call-a-real-example-from-rust) describes the original experiment.

## What to try

* Start with `int`, `float` and `bool` parameters, explicit return types, named assignments, simple comparisons and `if`/`elif`/`else`.
* Use `while` or `for` over `range(end)` or `range(start, end)`. Check empty and single-element ranges.
* Put executable statements at module level or provide a zero-argument `main`. Mapanare treats an existing `main` as the entry point even without an explicit call. When defining `main`, keep other top-level work inside functions. A single `main()` launch, optionally guarded by `if __name__ == "__main__"`, is accepted.
* Keep class construction, dynamic behavior, shared mutable objects and third-party libraries in Python. Generated class declarations describe fields and selected methods. They cannot reproduce the full Python object model.
* Treat translation success as the start of verification. Compare normal cases, boundaries, invalid inputs and any externally observable effects with the Python program.

## Arithmetic contract

| Python expression | Native behavior |
|---|---|
| `7 / 2` | Floating-point division gives 3.5. Native printing can show `3.500000`. |
| `-7 // 3`, `7 // -3` | Integer floor division gives −3 in both cases. |
| `-7 % 3`, `7 % -3` | Integer remainders have the divisor's sign, giving 2 and −2. |
| `x //= n`, `x %= n` | Simple variable targets use the same integer rules. |
| `x /= n` | Rejected. Assign the result to a fresh floating-point variable. |

Python integers can exceed the native signed 64-bit range. Bound **all intermediate values** as well as function inputs. Integer literals outside the range are rejected. General overflow checks are absent. True division converts each operand to a double, so keep integer operands within ±2⁵³ for exact conversion. Use integer operands for `//` and `%`. Float floor division and float modulo are outside this subset.

A literal zero divisor is rejected during translation. A zero divisor computed at runtime, or the unrepresentable quotient of −2⁶³ divided by −1, terminates the process with a nonzero exit code. The corresponding remainder for −2⁶³ modulo −1 is zero. **When embedding generated code in Python or Rust, validate these preconditions in the caller.** A process exit also terminates an embedding host. Run unverified inputs in a separate process during validation.

## Constructs that require a rewrite

The importer rejects statements such as `assert`, `try`/`except`, `raise`, `with`, imports, `global`, `nonlocal`, `del` and loop `else` clauses. It also rejects decorators, async functions, default or variadic parameters, keyword arguments, chained comparisons, three-argument ranges, tuple unpacking and f-string format specifications. Keep error handling and resource management in Python, or rewrite them explicitly in Mapanare. Splitting out a small, side-effect-free calculation is usually the easiest way to proceed.

## Measure the application

The [examples](../../examples/python_to_native/) cover a prime counter, a deterministic numeric loop and a Collatz search. The [benchmark harness](../../benchmarks/python_vs_native/run_benchmarks.py) can help reproduce selected workloads. Record the compiler revision, CPU, inputs, run count and output checks. Measure startup, transfer costs and execution separately. Compare end-to-end latency before adopting a port.
