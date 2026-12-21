# What a Python-to-Rust path should actually deliver

[Audit overview](README.md) · [Working examples](experiments.md) · [Verification record](verification.md) · [Delivery plan](roadmap.md)

## Choose what the user needs to own

A Python team can want four different outcomes. Asking which artifact must survive a year of maintenance prevents a great deal of unnecessary compiler work.

| Required artifact | Practical route | Mapanare's job | Decision today |
|---|---|---|---|
| A standalone executable for a bounded Python calculation | Python source → Mapanare → LLVM → native executable | Import, check, compile, compare | Trial on selected programs. Three existing examples passed. |
| One library used in Python and an existing Rust service | Reviewed function → Mapanare shared library → Python wrapper plus Rust declaration | Own one implementation and a tested binary interface | Demonstrated on Linux with integers. Keep it experimental. |
| A maintained Rust crate or Python wheel backed by Rust | Write the selected logic in Rust, retain Python as a reference, package an extension | Optionally report port risks and generate test cases | Prefer direct Rust when Rust source is the deliverable. |
| A compiler independent of the Python bootstrap | Build and verify the existing Mapanare compiler from a trusted seed | Finish self-hosting, package the runtime and separate the optional importer | Keep the current direction. A wholesale Rust rewrite would duplicate it. |

There is a fifth, separate engineering choice. A Rust library could replace a **specific C runtime component** behind an unchanged interface. That is a runtime maintenance project. It would neither migrate a Python application nor give existing Mapanare programs Rust's ownership checks.

## Where the two compilers meet

| Entry | What this checkout does | Evidence and consequence |
|---|---|---|
| Python CLI reads `.py` | Parses Python with `ast` and produces Mapanare text. `transpile` can save the intermediate source. | [cli.py](../../../mapanare/cli.py) lines 250–263 and 1941–1972, [from_python.py](../../../mapanare/from_python.py). This is source translation. No general CPython object model travels with the program. |
| Python CLI `run` | Lowers to C, compiles with the detected C toolchain, executes. | [cli.py](../../../mapanare/cli.py) lines 556–600 and 1454–1503. The host C compiler uses `-O0` even when Mapanare optimizes MIR. |
| Python CLI `build` or `emit-llvm` | Builds the program representation, checks and lowers to a middle-level intermediate representation (MIR), optimizes, verifies, emits LLVM. Build prefers Clang with a C fallback. | [cli.py](../../../mapanare/cli.py) lines 339–436 and 1003 onward. Record the backend in every reproducer. |
| Python CLI `bind --lang python` | Extracts signatures, generates ctypes glue, emits LLVM, compiles a position-independent object and links a shared library. | [cli.py](../../../mapanare/cli.py) lines 1846–1937 and [bind.py](../../../mapanare/bind.py). Current choices are Python, TypeScript and Go. The Rust declaration in the experiment was written by hand. |
| Native driver `compile file.py` | Invokes `mapanare transpile` on the path, reads its temporary output and calls the native compiler. | [main.mn](../../../mapanare/self/main.mn) lines 1039–1092. The tested setup supplied the virtual environment's command and the repo runtime. A clean SDK needs its own test. |
| Native driver for `.mn` | Uses its own parser, semantic analysis, MIR, optimizer, verifier and LLVM emission. | [main.mn](../../../mapanare/self/main.mn) lines 438–489. [concat_self.py](../../../scripts/concat_self.py) excludes the standalone foreign transpiler modules. Their presence does not prove they handle user requests. |

One point of confusion is the installed name. [pyproject.toml](../../../pyproject.toml) provides Python console entry points. A native SDK can put a different program under the same name. Record the resolved executable, its hash and the command. The Python CLI rejected `compile` in this checkout. The native executable accepted it. The source checkout's native prime build linked from the repository root and failed when run from an unrelated temporary directory. The runtime lookup at `main.mn:549–585` uses install-relative paths followed by a checkout-relative fallback. A downloaded SDK was outside the experiment.

## What can migrate

Use the **body and the data contract** to choose a function. A type hint alone proves very little.

| Python pattern | Handling proposed for a first verified subset | Why |
|---|---|---|
| Pure, annotated function with bounded integer arguments and result | Accept after checking the entire call tree and all intermediate ranges | The score and prime-count probes show a feasible path. |
| Fixed-step range, local counters, branch, comparison | Allow after proving termination bounds, step direction, empty ranges and return behavior | Even routine loop control exposed differences in golden 104. |
| Positive modulo by a positive constant | Allow only with proof of nonnegative dividend and nonzero divisor | The measured batch uses this case. General signed remainder differed across optimization levels. |
| True division, floor division, arbitrary remainder, overflow, shifts | Initially reject uncertain cases. Add distinct lowering and checked error paths one operation at a time. | Python integer division can return a float. Python integers grow beyond 64 bits. LLVM arithmetic may rely on stronger preconditions. |
| Floats, NaN, infinity, negative zero | Keep outside the first guarantee. Define exact behavior or a domain-specific comparison policy. | `x - x` and `x * 0.0` need tests involving non-finite inputs. See [code generation review](reviews/06-rattler.md). |
| Assertions, exceptions, context managers, decorated functions | Refuse before writing an artifact until semantics are supported | The experiment demonstrated silent loss of control flow. Wrapping a wrong answer in Rust cannot fix it. |
| Strings, bytes, lists, data classes, maps, nested results | Keep in Python. Later consider caller-owned, read-only buffers, with explicit layout and lifetime. | The current binding extraction and return ownership tests show gaps even before Rust enters. |
| Reflection, dynamic attributes, generators, globals, mutation shared across arguments | Leave the function in Python and report which dependency forced that decision | Equivalent behavior would require much more than translating syntax. |
| NumPy, pandas, ML frameworks, network clients, database sessions | Leave orchestration and proprietary objects in the original process. Profile first. | Existing calls may already run native code. A new boundary can add copying and latency. |

See [Python numeric types](https://docs.python.org/3/library/stdtypes.html#numeric-types-int-float-complex), [Python arithmetic](https://docs.python.org/3/reference/expressions.html#binary-arithmetic-operations) and [LLVM signed division](https://llvm.org/docs/LangRef.html#sdiv-instruction). The [existing guide](../../guides/python_to_native.md) lists known exclusions. Its unqualified integer-equivalence statement conflicts with the executable cases in [the experiment](experiments.md).

### A concrete admission rule

For `batch(n)` in the experiment, admit an ordinary Python integer in `[0, 100000]`. Exclude Boolean values even though Python considers them integers. The largest intermediate `17 * i + 11` is 1,699,994. Every remainder lies in `[0, 96]`, so the sum is at most 9,600,000. Every operation fits a signed 64-bit integer and the divisor is positive. The fixture tested eight batch sizes. Those eight checks are evidence about the compiler, not exhaustive testing of the interval.

In a real integration the caller must enforce this precondition **before** converting to `ctypes.c_int64`. The current generated wrapper does not establish these bounds. Keep the reference function available. On an unsupported type or range, select Python before the call. A native crash cannot be recovered by a normal Python exception handler. Use a separate process for early trials. Avoid replaying operations with side effects.

### Proposed importer behavior

1. Parse the selected entry and resolve its transitive callees without importing or executing arbitrary application code. Record filenames and source locations.
2. Start with an explicit list of supported operations. A missing rule is a refusal. Emit a report even if no function qualifies.
3. Record required argument bounds, proven intermediate ranges, mutation and error behavior. Preserve separate operators for true division, floor division and signed remainder. Leave uncertain arithmetic in Python.
4. Emit idiomatic, current colon-block Mapanare for inspection. The tested importer still emits deprecated brace blocks. Trap any compiler error, verifier error, missing object, link failure or absent symbol before publishing success.
5. Compare original and generated code in separate processes on fixed fixtures, boundary cases and randomized seeds. Compare returned value **and type**, status, exception class, stdout and relevant effects. Test runtime inputs as well as constants. Use both optimization levels and both compiler implementations before claiming parity.
6. Generate the library and host wrappers from the same verified export list. Store the source, policy, toolchain and runtime hashes, failed examples and test seed with the artifact. Invalidate the proof when any changes.
7. Keep an explicit “draft translation” mode for humans if useful. It should report every semantic omission and never feed a production build by default.

A useful migration report for the current counterexamples would look like this. These are **proposed messages**, not current CLI output.

```text
batch.py     batch       eligible within 0 <= n <= 100000
math.py      line 1      refused   signed // needs floor semantics
guards.py    line 1      refused   assert would disappear
worker.py    line 3      refused   except body cannot run unconditionally
library.mn   ids         refused   List<Int> has no verified foreign representation
```

## The smallest sound Rust integration

The first implementation should be a **Rust caller for a deliberately small C-compatible interface**. An application binary interface (ABI) specifies how arguments, results and ownership cross compiled code. Sharing LLVM as an implementation technology says very little about ABI compatibility.

| Contract | Decision for the first version | Required demonstration |
|---|---|---|
| Export discovery | Only explicitly exported functions. Keep internal helpers private. Derive one manifest from the resolved program. | Add and remove an import. The manifest and actual exports stay identical. |
| Shape | Initially fixed-width signed 64-bit scalars. No nullable pointers, strings, structs, generics, callbacks, varargs or retained state. | Unsupported types fail during extraction with a source span. No wrapper is written. |
| Naming and version | Namespaced versioned symbols and a manifest recording target, compiler, runtime, checksums and bounds. | A caller refuses the wrong ABI major or architecture before use. |
| Errors | Infallible functions only inside proved domains. For later fallible calls use a documented status code plus caller-owned output. | Invalid input produces a predictable error. No unwinding, process abort or partial output crosses the boundary. |
| Memory and threads | Stateless and synchronous. Validate initialization once per process. Document any runtime thread restrictions. | Repeated loading, calls and shutdown under memory diagnostics. Test clean failure and absence of monotonic live allocations. |
| Packaging | Start on Linux x86-64. Resolve the actual library next to the host and verify exact dependencies. | Clean-machine import, native Rust link, execution and upgrade. Repeat separately on macOS arm64 and Windows x64 before claiming them. |

Treat the handwritten `unsafe extern "C"` declaration in [the experiment](experiments.md) as an audited assumption about one build. Rust cannot inspect the callee to verify that promise. A reviewed Rust API should validate inputs and isolate the unsafe call inside a small module. Avoid constructing Rust references from the compiler's internal borrow hints. See [Rust's FFI guidance](https://doc.rust-lang.org/nomicon/ffi.html) and [Python's ctypes documentation](https://docs.python.org/3/library/ctypes.html).

If transfers become the bottleneck, the next contract to test is a contiguous input buffer with caller-owned memory, a fixed element type, explicit count, verified byte size and alignment, no retention and no concurrent mutation. Measure allocation, conversion and copying. Never expose the current internal string bitfield or the internal list layout as a public Rust struct. The first implementation should use copies until aliasing and lifetime rules are demonstrated.

### If the customer insists on Rust source

A sensible second product is a **migration assistant**. It would emit a list of eligible functions, tests derived from the original behavior, a small Rust API skeleton and explicit manual tasks. Let developers own the implementation. This brings value even when the translator refuses most code.

Only consider source generation after several teams repeatedly need maintained Rust crates. A conventional Python-to-Mapanare-to-MIR-to-Rust pipeline discards information early. For example `/` and `//` already collapse during import. Later stages introduce pointers, runtime helpers, basic blocks and cleanup decisions. Reconstructing readable Rust ownership and structured control flow from those operations would be costly.

For a bounded research prototype, carry Python semantics and source spans through a typed, structured representation **before** low-level lowering. Start with immutable scalar expressions, branches and counted loops. Emit checked operations, explicit errors and ordinary Rust functions. Demand compilation without generated unsafe blocks for this subset, formatter and lint checks, independent differential tests and a maintainability review by a Rust developer. Stop if users routinely replace the output or if a direct port is cheaper. This is a design proposal. No such backend was found here.

## Which parts of Mapanare itself could move to Rust?

A mechanical screen of the 44 top-level `mapanare/*.py` modules found 353 top-level function definitions. Of these, 293 were ordinary synchronous functions without decorators, defaults, variadic parameters, keyword-only parameters or positional-only parameters. **Zero** had one or more parameters and an explicit `int` annotation on every parameter and the return. Seven functions in the seven Python examples did. This deliberately narrow screen excludes methods, type aliases, unannotated code and richer signatures. It estimates the reach of the demonstrated integer interface, not how much Python could ever be ported.

| Area | Recommendation | Reason to reconsider |
|---|---|---|
| Python parser, semantic checker, lowering, optimizer, LLVM emission | Keep the bootstrap as an independent reference. Share fixtures and behavior specifications with the self-hosted compiler. | Retire individual paths only after a clean seed build and diagnostics, imports, tests and developer workflows work without them. |
| Editor and file scanning | Investigate [parser.py](../../../mapanare/parser.py) lines 3184–3203 and [LSP analysis](../../../mapanare/lsp/analysis.py) lines 191–207 and 243–257. Avoid rescanning prefixes and reparsing in Python first. | Profile large files. A single Rust batch scanner is plausible if a measured bottleneck survives the algorithm change and byte/Unicode locations match. |
| Python migration tooling | Keep Python AST handling close to CPython. Put effort into refusing unsupported code, generating parity fixtures and tracing source locations. | A non-Python SDK distribution requirement might justify packaging the importer separately or validating the existing self-hosted importer. |
| Native runtime | Stabilize memory, queue and failure contracts. If one isolated component still drives incidents, compare a Rust replacement behind the same C interface. | Require identical behavior under load, smaller unsafe scope, measured build and packaging cost and a reversible switch. |
| CLI, package manager, tests and scripts | Keep the well-tested reference and ordinary automation in their current languages. Fix reproducibility, error reporting and install behavior first. | A concrete packaging constraint or measured workload should justify introducing Cargo to the build. |

**The cost of a third implementation is permanent.** Every change to ranges, strings, ownership, generics or exceptions would need a compatibility decision in one more place. One stable interface can serve multiple callers while the language matures.
