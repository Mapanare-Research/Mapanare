# Rattler — LLVM code generation and interoperability review of Mapanare 5.54.2

**Reviewer** Rattler

**Personality** A backend engineer who checks the result a caller can actually observe.

**Previous version reviewed** [5.47.5](../../../../.reviews/v5.47.5/rattler/findings.md)

**Verdict** NEEDS WORK for Python-compatible arithmetic and library exports

**Confidence** 9/10

**Files reviewed** `mapanare/{from_python,lower,mir_opt,emit_llvm_text,bind,cli,multi_module}.py`, `mapanare/self/{mir_opt,emit_llvm,emit_llvm_ir}.mn`, `tests/mir/test_mir_opt.py`, `tests/llvm/{test_abi_struct_return,test_llvm_link_all}.py`, `examples/bind/math_lib.mn`, `docs/SPEC.md`.

## Executive summary

I found two problems in very small functions using the Python bootstrap compiler. One computes different quotients and remainders depending on when it evaluates an expression. The other silently loses the exported function that a generated Python wrapper needs when an import is added. These conditions can occur in a first project, before it uses collections, agents or tensors.

It is reasonable to test a bounded integer kernel with explicit public exports. A Rust wrapper cannot recover a wrong answer or a missing function. The first experiment should test the exported symbol, its signature and its results across compiler settings before measuring speed.

## Progress since last review

The previous panel's all-golden link test remains present. Its corpus check now expects 104 programs, up from 103. `tests/llvm/test_llvm_link_all.py:117–148,160–192` verifies compilation, linkage and process status. It explicitly leaves comparison of computed answers to other tests. That distinction matters for the cases below. The [October work log](../../../roadmap/memory-ownership/WORK_LOG.md) at lines 55–70 records 826 passed and 18 failed in one LLVM test run. These historical numbers describe a different check from the probes here. The earlier Ra.2 regeneration issue is [open again](03-cobra.md#issues-found).

## Strengths

* Both compilers have readable mappings from typed operations to LLVM. A focused comparison can isolate a defect before running a complete native build.
* ABI tests distinguish the same 16-byte aggregate on different targets (`tests/llvm/test_abi_struct_return.py:16–71`). The binding generator specifies scalar argument and result types (`mapanare/bind.py:135–161,316–331`). These are useful foundations for a small C interface.

## Issues found

1. **HIGH — Integer division and remainder change with optimization.** For the same two expressions, these are the observed bootstrap outputs in LLVM text.

   | Input | MIR optimization disabled | MIR optimization levels 1, 2 and 3 |
   |---|---|---|
   | `(-7) / 3` | `sdiv`, which gives −2 | constant −3 |
   | `(-7) % 3` | `srem`, which gives −1 | constant 2 |

   `mapanare/mir_opt.py:356–365,434–450,2457–2460` folds integers with Python's floor and modulo operations. Runtime arithmetic uses LLVM's [signed division](https://llvm.org/docs/LangRef.html#sdiv-instruction) and [signed remainder](https://llvm.org/docs/LangRef.html#srem-instruction), which truncate toward zero and use the dividend's sign for the remainder. See `mapanare/emit_llvm_text.py:3940–3951` and `mapanare/self/emit_llvm.mn:2452–2455`. The native constant folder handles add, subtract and multiply only (`mapanare/self/mir_opt.mn:14–19`). This review measured the bootstrap IR and inspected the native source.

   The Python importer maps both `/` and `//` to `/` (`mapanare/from_python.py:38–40`). [Python's arithmetic rules](https://docs.python.org/3/reference/expressions.html#binary-arithmetic-operations) make those operations distinct even with positive integers. Changing the constant folder alone cannot preserve source behavior. `docs/SPEC.md:1253–1254` needs an explicit negative-operand rule.

2. **HIGH — Integer division has no runtime check for exceptional inputs on the examined path.** For two integer parameters, the bootstrap emits `sdiv` or `srem` immediately after loads at levels 0 and 2. Both native helpers in `mapanare/self/emit_llvm_ir.mn:101–103` emit the raw operations. `docs/SPEC.md:3195,4382` promises a diagnostic for division by zero. LLVM defines zero and signed minimum divided by −1 as undefined inputs to [these instructions](https://llvm.org/docs/LangRef.html#sdiv-instruction). Skipping constant folding of a zero divisor (`tests/mir/test_mir_opt.py:261–279`) only postpones the problem. Likewise the `nsw` flags on signed arithmetic at `emit_llvm_text.py:3941–3943` and `self/emit_llvm_ir.mn:95–99` permit a [poison value on overflow](https://llvm.org/docs/LangRef.html#add-instruction). Preflight every intermediate value or generate checked arithmetic for Python inputs.

3. **HIGH — A dependent library can lose a binding at optimization time.** Three in-memory builds of the same root `inc` function produced the following.

   | Preamble | Binding spec lists inc | LLVM defines external @inc |
   |---|---|---|
   | None | Yes | Yes |
   | `import math_lib` | Yes | No |
   | `import math_lib` and explicit `pub` on inc | Yes | Yes |

   `mapanare/cli.py:369–387` marks eligible functions public for FFI. On the import path, `mapanare/multi_module.py:612–621,647,789–796,856–861` reparses the original text without those flags, then optimizes. An uncalled private function can disappear at `mapanare/mir_opt.py:814–824`. Meanwhile `mapanare/bind.py:98–111,324–331` still requests its symbol. The CLI writes a wrapper before compiling and linking the library and treats several failures as warnings (`cli.py:1868–1887,1912–1914,1929–1937`). A saved wrapper alone proves very little.

4. **MEDIUM — Some optimized floating-point identities lose information.** With a public Float parameter, `x * 0.0` and `x - x` emitted `fmul` and `fsub` at level 0. Both returned constant positive zero at level 2 (`mapanare/mir_opt.py:478–502,512–525`). That changes results for NaN and infinity. Multiplying a negative finite value by positive zero also loses the negative sign. The spec describes a 64-bit IEEE 754 Float at `docs/SPEC.md:1420`. Require an explicit relaxed math mode or a proof of the required preconditions.

5. **MEDIUM — Long-running loops receive a termination guarantee.** A public function that repeatedly prints inside `while true` generated a cycle with no exit and the attribute `willreturn` at level 2. Both emitters add this attribute broadly (`mapanare/emit_llvm_text.py:3264–3276`, `mapanare/self/emit_llvm.mn:6901–6904`). The bootstrap comment deliberately treats infinite loops as undefined. LLVM's [function attribute contract](https://llvm.org/docs/LangRef.html#function-attributes) makes that choice consequential for services. Drop the attribute unless proven or explicitly reject nonterminating constructs under a documented policy. I did not execute an infinite loop.

## Recommendations

1. Define signed quotient, remainder, zero handling and overflow once. Exercise all four sign combinations, zero, signed minimum, −1, powers of two, literals and function arguments. Require equality across the bootstrap at levels 0–3 and native builds at levels 0 and 2. Keep Python true division, floor division and modulo separate in the importer. In the meantime, reject unsupported expressions with file and line information.
2. Carry a single export list through both module paths. For the pilot require explicit `pub`, then compare the final shared library's exported symbol table with the binding spec. Import the generated wrapper in a clean process and assert `inc(41) == 42`. Repeat after adding a dependency. Fail the build on any missing symbol or library.
3. Keep foreign calls narrow. Use one versioned public entry point, fixed-width scalars and explicit error reporting. Prevent out-of-range values before conversion. Treat a process-terminating panic as unacceptable inside the Python interpreter. Only add buffers, owned values and callbacks after independent ownership and target-specific ABI tests.
4. Run a semantic regression suite before timing anything. Include signed zero, nonfinite numbers and a loop with observable effects. Require emitted IR attributes to match proven properties. Compare Python and Rust references on the agreed domain and classify unsupported inputs explicitly.

## Post-production health assessment

Useful for controlled experiments, with no general compatibility claim. A passing link test or exact compiler fixed point can coexist with every discrepancy above. A new Rust emitter would multiply the number of implementations that must agree before the existing behavior is defined.

## Raw notes

The following reproduces the two principal probes from the project root with the Python bootstrap installed. I used Python 3.12.0 and Lark 1.3.0 on Windows. The code only inspects generated IR and binding metadata. It reads the existing math library and uses an in-memory root source. No linking or native program execution is required.

```python
from pathlib import Path
from mapanare.bind import extract_binding_spec
from mapanare.cli import OptLevel, _compile_to_llvm_ir

arith = "fn main():\n    print((-7) / 3)\n    print((-7) % 3)\n"
for level in (OptLevel.O0, OptLevel.O1, OptLevel.O2, OptLevel.O3):
    ir = _compile_to_llvm_ir(arith, "probe.mn", opt_level=level)
    body = ir.split("define i64 @main()")[-1]
    terms = ("sdiv", "srem", "store i64 -3,", "store i64 2,")
    print(level, [x.strip() for x in body.splitlines() if any(t in x for t in terms)])

path = str(Path("examples/bind/probe.mn").resolve())
for prefix in ("", "import math_lib\n", "import math_lib\npub "):
    source = prefix + "fn inc(x: Int) -> Int:\n    return x + 1\n"
    spec = extract_binding_spec(source)
    ir = _compile_to_llvm_ir(source, path, ffi_mode=True)
    print([f.name for f in spec.functions],
          [x for x in ir.splitlines() if x.startswith("define") and "@inc(" in x])
```

[Audit overview](../README.md) · [Verification record](../verification.md)
