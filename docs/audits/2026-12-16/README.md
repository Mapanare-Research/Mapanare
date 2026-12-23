# Mapanare's next decision

**A technical and product audit of Mapanare 5.54.2**

16 December 2026 · `dev` at `d87e2b26` · [What was tested](verification.md) · [Run the experiments](experiments.md) · [Migration design](migration.md) · [Delivery plan](roadmap.md)

**After the audit** · [Repairs, executable tests and remaining release blockers](REMEDIATION.md). The findings and timings below describe the original revision.

## The answer in one minute

**Yes, Mapanare can already help a Python team share selected code with Rust.** I took the repository's [Python prime counter](../../../examples/python_to_native/prime_sieve.py), translated it without changing the Python source, built a native shared library and called it from both Python and Rust. Python matched the original at 504 input sizes. Rust passed seven independent checks. Counting primes below two million returned **148,933**.

The deliverable was a compiled library. **Mapanare did not generate Rust source.** I wrote the small Rust declaration that calls it. If the goal is a maintainable Rust crate, a direct port with Python comparison tests is the better choice today. If the goal is to keep Python, own one native implementation and reuse it from two languages, the experiment justifies a narrow pilot.

```mermaid
flowchart LR
    P["Python function"] -->|transpile| M["Reviewable .mn source"]
    M -->|bind and link| L["Native library"]
    PY["Python app"] -->|generated ctypes wrapper| L
    R["Rust app"] -->|handwritten C ABI declaration| L
    P -->|reference answers| T["Parity tests"]
    L -->|observed answers| T
```

**Immediate data-loss warning.** In this checkout, the Python CLI's `emit-llvm` and `emit-c` commands each replaced a disposable `.py` input when the output argument was missing. Both exited successfully. Always pass a **different** destination, for example `-o build/example.ll` or `-o build/example.c`, in an existing directory. Keep generated wrappers separate from the original Python module. [Cause and regression tests](reviews/05-anaconda.md#issues-found).

**Recommendation.** Keep Mapanare self-hosted, preserve Python as the reference and importer, and make Rust a well-supported caller. First fix the cases where a successful command can destroy a file or produce the wrong answer. Then earn a place in real Python projects with a small, verifiable migration path. The longer-term opportunity is dependable native workers for typed data and AI workflows, where error handling and resource use are visible to developers.

## What I would fund

| Decision | Call | Why |
|---|---|---|
| Reuse a bounded Python calculation from Rust | **Pilot now on disposable inputs** | A working Linux demonstration exists. Make the input range, expected answers and fallback explicit. |
| Let users compile arbitrary Python unchanged | **Hold** | Assertions disappeared, handler bodies ran unconditionally, and integer arithmetic changed with optimization. |
| Provide Rust bindings | **Build after the interface is checked** | One export manifest can serve both hosts. Current generic and multi-module behavior is unreliable. |
| Generate idiomatic Rust from arbitrary Python | **Defer** | The importer loses Python semantics before a backend could recover them. No demand for generated crates has been established. |
| Rewrite the Python bootstrap in Rust | **Decline as a project strategy** | The project already has a substantial compiler written in Mapanare. Keep an independent reference and profile specific bottlenecks. |
| Present native agents, streams and signals as production-ready | **Hold the affected claims** | The signal example failed directly. Source review found missing payload and operation handling. Require executable evidence for each feature. |
| Add more backends and new syntax | **Defer broad expansion** | Compiler reproducibility, resource ownership, user data and developer workflow have higher immediate value. |

## What the numbers say

I timed the same pure calculation from Python with two native libraries. The Rust implementation was handwritten and used the same Python wrapper shape as the Mapanare version. The trial used a scalar call and a loop that generates its own data. It does not represent a whole application.

| Per-call median, first three-way run | CPython | Mapanare called from Python | Rust called from Python |
|---|---:|---:|---:|
| One small score | 0.042 µs | 0.343 µs | 0.332 µs |
| 1,000 iterations | 54.91 µs | 3.73 µs | 1.21 µs |
| 100,000 iterations | 5.629 ms | 0.307 ms | 0.082 ms |

At 100,000 iterations, **Mapanare was 18–20× faster than CPython** across two runs. Handwritten Rust was **3.2–3.7× faster than Mapanare** there. The tiny score was **8–9× slower** through the Mapanare wrapper. The practical lesson is to move enough work per call to repay the boundary cost. A Python program that calls a native function once per tiny item may get slower. [Full protocol, second run and caveats](experiments.md) · [Raw repeat samples](timings.csv)

The [Python migration guide](../../guides/python_to_native.md) describes large speedups on five selected scripts. Those figures are historical. The three present Python-to-native examples did match their expected output in this audit. That makes them useful demonstrations. It does not establish general equivalence or a general speedup.

## The five findings that change the plan

| Priority | Evidence | Action | First pass estimate |
|---|---|---|---|
| **1 · Critical** | Two inspection commands overwrote Python inputs. | Fix output derivation and same-file protection. Require original file hashes to survive success and failure. | 1–2 maintainer days |
| **2 · High** | CPython returned `-3, 2, 3.5` for three expressions. Compiled results were `-2, -1, 3` at `-O0` and `-3, 2, 3` at `-O2`. A failing assertion became success. | Make executable imports refuse uncertain cases. Specify arithmetic, test runtime and constant inputs, and compare values, types and errors. | 2–4 days for initial refusals, longer for semantics |
| **3 · High** | A tracked compiler snapshot omits ownership changes. The retained compiler assembled 92/104 fixtures and matched 5/9 required outputs. An earlier one achieved 104/104 and 9/9 but could not compile today's compiler into valid LLVM. | Preserve the known-good pair, align the source digest across jobs, reduce the enum/list failure and rerun the strict gate on a fresh candidate. | 3–8 days for controls and diagnosis. Repair effort open. |
| **4 · High** | A list became a void signature. An import made a promised symbol disappear. Removing Clang still produced exit 0 without the library. | Validate complete types and actual exports, build and load in isolation, publish only a matched wrapper and library. | 2–4 days for rejection and artifact checks |
| **5 · High** | The signal counter returned stale values. Native paths drop agent payloads and stream operations in reviewed code. String ownership gaps remain. | Prove one complete worker with payload, queue pressure, failure, cancellation and bounded memory before widening claims. | 1–2 weeks for a first test suite. Repair effort open. |

Estimates are planning judgments. The [delivery plan](roadmap.md) gives the acceptance tests and the conditions for stopping a pilot. Package integrity is a separate high-priority blocker for a public registry. The [language review](reviews/07-coral.md) details how an integrity failure can reach an alternate source.

## Where the project stands

| Area | Assets worth keeping | Main obstacle | Next proof |
|---|---|---|---|
| Language and types | Pattern matching, generics, `Option` and `Result`, concise syntax | Conflicting arithmetic and enum behavior, legacy syntax emitted by the importer | A small contract suite shared by both compilers and optimization levels |
| Compiler | Independent bootstrap, self-hosted pipeline, MIR verification and multiple emitters | Stale combined source, incomplete checks, mismatched compiler artifacts | Regenerate and verify the exact input, compare executable outputs and require a strict fixed point |
| Memory and native runtime | Ownership analyses, lifecycle tests, C runtime, documented boundaries | Escaped payloads, aliasing, queued pointers and failure handling | Repeated success, error and shutdown tests with allocation counters and sanitizers |
| Python and Rust | A working importer, native shared objects, existing cross-language comparisons | Silent semantic loss, unverified signatures and no Rust generator | A reviewed integer-only library used from both languages on a clean host |
| Agents, streams, signals | Dedicated syntax, MIR and runtime work | A construct can parse and still lose behavior during emission | A linked, executed program per advertised primitive, including negative cases |
| AI and tensors | Schema and provider support, tensor fixtures and view tests | Schema-shaped text is weaker than validated output. Device and alias behavior need separate evidence. | Offline typed decoding with failure fixtures and CPU/device comparisons |
| Standard library and packages | HTTP routing, encoding, database and agent code | Manual source concatenation in examples and inconsistent install guarantees | One normally imported application and repeatable installs with failure rollback |
| Developer tools | CLI, editor integration, formatting, language server and platform jobs | Command ambiguity and stale developer guides | New user completes install, edit, test, build and reuse outside the checkout |
| Distribution and adoption | Multiple packaging workflows, benchmarks and extensive history | Candidate identity and real-world use remain uncertain | Artifact-specific results and independently repeated customer trials |

The Python frontend, native frontend and target backends each have a different job. A success through one route does not transfer to another. The [migration design](migration.md) maps the actual commands and explains why a shared library is the least expensive place to test Rust integration.

## Project health and prior reviews

The [previous 5.47.5 review](../../../.reviews/v5.47.5/README.md) reported 9.76/10 for closing its planned work. This audit asks whether a team could rely on the present checkout for migration and deployment. The scopes differ, so subtracting a new score from 9.76 would imply a precision the evidence cannot support. The seven reports are review perspectives produced by four agents. Confidence indicates the strength of the observations within each scope. It is not a product score.

| Review | Verdict for the stated scope | Confidence | Three concerns |
|---|---|---:|---|
| [Viper · memory and Rust](reviews/01-viper.md) | Needs work | 9/10 | Generic signatures, returned strings, payload lifetime |
| [Boa · Python experience](reviews/02-boa.md) | Needs work | 9/10 | Lost control flow, arithmetic, binding success |
| [Cobra · compiler](reviews/03-cobra.md) | Needs work | 9/10 | Combined-source drift, verifier limits, incompatible MIR assumptions |
| [Mamba · runtime](reviews/04-mamba.md) | Needs work | 9/10 | Message ownership, full queues, timing methodology |
| [Anaconda · release](reviews/05-anaconda.md) | Needs work | 9/10 | Input overwrite, artifact identity, omitted checks |
| [Rattler · LLVM](reviews/06-rattler.md) | Needs work | 9/10 | Signed arithmetic, optimizer assumptions, missing exports |
| [Coral · language and ecosystem](reviews/07-coral.md) | Needs work | 9/10 | Native primitives, schema validation, package integrity |

**Overall health is conditional.** The evidence supports experimental use with an independent reference and a fallback. Hold a broad automatic-migration or production-readiness announcement. The clearest disagreement was how quickly to include floating-point values. Some reviews allow doubles with a documented tolerance. The optimizer review identified cases where non-finite values and signed zero require special handling. The recommended pilot therefore starts with bounded integers.

### Changes since the previous review

The local `v5.47.5` ref is 108 commits behind this HEAD. These are tracked file counts. Counts give scope, not correctness.

| Inventory | v5.47.5 | This HEAD |
|---|---:|---:|
| Top-level Python modules under `mapanare` | 36 | 44 |
| Python files matching `test_*.py` under tests | 262 | 324 |
| Golden Mapanare sources | 103 | 104 |
| Integration `.expected` files | 48 | 49 |
| Standard-library `.mn` files including tests | 105 | 105 |

The current checkout has 338 tracked Mapanare sources, 41 in examples. Of the 105 standard-library files, 52 lie outside `tests/` subdirectories. The compiler directory contains 28,205 lines across 17 Mapanare source files after excluding the generated 23,676-line concatenation. Top-level bootstrap Python modules total 44,749 lines. The native runtime has 15,943 lines of C and 3,495 header lines at its top level. All 15 tracked Rust files were benchmarks. These are physical lines including comments and whitespace.

**Progress worth preserving.** The project added explicit ownership work, native generic specialization, a stronger self-compilation verifier and regression tests for loop control and result payloads. Tests can now distinguish several failures that a byte comparison alone would miss.

**Regressions and unresolved history.** The [pre-v4 review](../../../.reviews/v3.47.0/README.md) already raised transpiler coverage and documentation concerns. I found no matching local `v4.0.0` tag to run a like-for-like comparison. The combined-source drift and lost ability of the retained artifact to pass the same fixtures as the earlier one are directly evidenced. The Python importer and binding failures cannot be dated to the latest ownership work. Do not attribute them to that change without a bisect.

## How to use the rest of this audit

1. [Run the working bridge and the counterexamples](experiments.md). Every Bash block was executed in the review environment.
2. [Choose the migration route](migration.md). Includes strict subset rules, a proposed Rust ABI, what to keep in Python and a design for source migration if demand appears.
3. [Inspect the evidence](verification.md). Includes binary hashes, the failing cases, tests, limitations and repeatable compiler checks.
4. [Plan the next year](roadmap.md). Includes a two-week repair list, a 90-day preview plan, three application trials and decision criteria for further investment.

The most useful next release would let a developer try one real function, know exactly why it was accepted or rejected, and trust that the original program remains intact. That is a credible first step toward a language people will keep using.
