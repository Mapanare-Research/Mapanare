# A future for Mapanare that can be tested

[Audit overview](README.md) · [Migration design](migration.md) · [Experiments](experiments.md) · [Verification](verification.md)

## The product decision

**Give a Python team a way to move one proven calculation into a native program, keep the original as a reference, and reuse the result from Rust.** Make it as easy to see why a function must stay in Python as it is to compile a suitable one.

The deeper opportunity is a language for reliable workers around AI systems. An appealing worker could validate a model response, apply typed policy, process a bounded stream, handle a failed dependency and report a precise outcome. Python can keep the model libraries and experimentation. Rust can host infrastructure that needs it. Mapanare earns a place when the person maintaining that worker can understand its state, failure behavior, resource use and deployment from one small program.

These are hypotheses. The repository demonstrates engineering effort and examples. It does not establish customer demand. Start with developers who already maintain a Python job, have tests and a measurable bottleneck, and need a standalone artifact or a second caller. Avoid persuading a team to change language when adding one small extension solves its whole problem.

### Where the language can win

| Customer job | Existing alternative to beat | What Mapanare has to prove |
|---|---|---|
| Speed up a numerical Python loop | [Numba](https://numba.readthedocs.io/en/stable/user/5minguide.html) can compile suitable numerical code and loops. | A useful deployment advantage, reliable results and an easier path to a standalone executable. Use an optimized Python baseline too. |
| Incrementally type and compile Python | [Cython pure Python mode](https://docs.cython.org/en/latest/src/tutorial/pure.html) supports Python syntax and annotations. | A smaller migration burden, diagnostics that explain exclusions and an artifact that fits the target deployment. Correct the guide's claim that Cython always requires rewriting in `.pyx`. |
| Develop an extension in maintained Rust | [PyO3](https://pyo3.rs/main/) exposes Rust to Python and [maturin](https://www.maturin.rs/) builds Python packages. | A shared native implementation worth owning in Mapanare. If the team wants idiomatic Rust source, recommend direct Rust. |
| Run a deterministic validation or policy worker | Existing Python process, typed application code or a Rust service | Demonstrably simpler failure handling, predictable memory and better operational behavior for the complete task. |
| Orchestrate models and data libraries | Keep the working application and its libraries | A narrow, measurable worker boundary. Never count time waiting on an external model as time a compiler can remove. |

No third-party tool appears in the measured performance table. These are comparison candidates for further evaluation. No popularity, revenue or market-size inference follows from the table.

## How to pick the first application

### Pilot A — A calculation already running in Python

Use [the prime example](../../../examples/python_to_native/prime_sieve.py) as a public test fixture. For actual evaluation recruit teams doing bounded simulations, quality scoring or validation in a pure Python loop. Require a reproducible input set and an independently testable answer. Start with generated or scalar data to avoid hiding a memory-copy problem. Benchmark the original, the best straightforward Python improvement, Mapanare, and a direct Rust version. Only add a new implementation when the end-to-end difference pays for ownership.

An illustrative calculation makes the limit clear. If a kernel uses 20% of a job and becomes 18.34 times faster, the best possible whole-job speedup before extra overhead is `1 / (0.80 + 0.20 / 18.34) ≈ 1.23×`. At an 80% share that ceiling rises to about 4.10×. With the same kernel gain a 2× job improvement requires more than 52.9% of original time inside the kernel, even with free transfers. Measure that share first.

**Proposed trial criteria.** Run a clean install and two recorded production-shaped input sets per trial. Keep an untouched Python fallback. Admit only deterministic, bounded functions with adequate test oracles. Require exact value, type and outcome on every approved fixture. Collect cold start, build time, warm median, p95, peak memory, bytes copied, conversion time and maintenance effort. A proposed investment threshold is 2× faster for the complete CPU-heavy job or a documented deployment advantage a user independently values. Any silent discrepancy suspends the path. Do not hide excluded cases from the denominator.

### Pilot B — An offline route checker

Use an existing project asset to move beyond arithmetic. The [HTTP walkthrough](../../../examples/http/router_walkthrough.mn) registers routes and calls matching logic without a live server. [The router tests](../../../tests/stdlib/test_http_router.py) exercise combined sources. A real tool could accept a list of method/path pairs and report handler counts, missing paths and wrong methods. Compare each result with the existing application's Python router on anonymized fixtures. Construct exact tests for static versus parameterized routes, nested paths, missing paths and wrong methods.

Start as a process that reads a file and writes a deterministic report. This avoids exposing strings to an unstable library interface. Require normal module imports, no source concatenation, clean error exits and identical results from the installed binary. [router.mn](../../../stdlib/net/http/router.mn) around lines 543–568 and 701–714 revisits the route list after unsuccessful matches. Profile misses and cache or reuse the split path before contemplating a new implementation language. Realistic inputs may show that Python already suffices. A cleanly packaged tool still provides evidence about the developer workflow.

### Pilot C — An AI response worker, only after the underlying behavior works

Build an offline test first. Input is a captured response or a deterministic fake provider. The worker must produce exactly one typed result or one typed error. The schema includes a nested object and a list. Require rejection of malformed JSON, wrong field types, absent required keys and an excessive response. Then introduce backpressure, cancellation, retry limits, timeouts and process shutdown. Demonstrate bounded live resources on repeated failures before connecting a real provider.

The current [ask implementation](../../../stdlib/ai/ask.mn), [LLM client](../../../stdlib/ai/llm.mn) and [live-test assertion](../../../tests/stdlib/test_ai_ask.py) do not establish that guarantee. See [Coral](reviews/07-coral.md). For the first demo, show a malformed answer producing an expected error next to a successful one. That is a stronger demonstration of the language than a model producing a plausible greeting.

## Sequencing for a small team

The [existing reliability plan](../../roadmap/RELIABILITY_ROADMAP.md) already prioritizes compiler correctness, ownership, installation, developer workflow and applications. Keep that order. Reopen the specific compiler acceptance checks contradicted by the current evidence. The timeline below is a planning scenario for one primary maintainer with occasional review. A missed gate moves later work back. Nothing here changes the project's approved priorities or promises a release date.

### Days 1–14 — Protect users and establish a reproducible baseline

| Work item | Suggested owner | Initial effort | Exit test |
|---|---|---:|---|
| Prevent source overwrite and add regression tests | CLI | 1–2 days | Default and explicit output paths never alter the source. Same-file aliases fail safely. Include Python, PHP and Mapanare inputs in the review. |
| Refuse the demonstrated unsupported Python constructs in executable builds | Importer | 2–4 days | Assertion, exception and arithmetic examples either preserve exact behavior or stop before emission with a Python source span. Expand to an allowlist before public use. |
| Make failed bindings fail visibly | CLI and ABI | 2–4 days | Missing tool, wrong export, unsupported type or load failure returns nonzero. Previous working artifact remains intact. |
| Establish the candidate inventory and combined-source check | Release engineering | 1–3 days | One generated source hash across seed, validation and package jobs. Manifest records compiler and runtime. Documentation counts fixtures separately from passing results. |
| Reduce the compiler failures | Compiler | 2–5 days for diagnosis | Minimal programs for the list-shaped enum payload, ambiguous variant and loop control. Reproduce with specified build flags, then decide repair order. |

These are work estimates, not commitments that the entire list fits two calendar weeks. Protecting source and refusing unsafe translations come first. Preserve the last successful executable and its matched archive. The observed old-compiler success on small programs does not authorize swapping it into production.

### Weeks 3–6 — Restore confidence in the compiler and runtime

1. **Rebuild in isolation.** Track parse, MIR, IR generation, object generation and link time, peak memory and IR size. Separate the optimization level used to build a compiler from the one applied to its input. Investigate the recorded multi-million-line bootstrap IR before optimizing a frontend in Rust.
2. **Close the current compiler failures.** Start with `resolve_case_tag_value`, fixtures 103 and 104, generic fixtures 26/29/31 and the allocation failures. For every fix, require a reduced negative case and a successful executable comparison. Correct any verifier path that can continue after errors.
3. **Re-establish the strict gate.** Both intended stages must assemble every tracked fixture, execute all designated cases and produce identical, nonempty, validated IR for the exact compiler input. Add executable cases for signed arithmetic, import-dependent exports and reactive signals. Never satisfy the release gate by excluding a failing case.
4. **Complete the documented ownership boundary.** Address escaped payloads in tagged results and list mutation before widening the interface. Measure repeated success and failure workloads with the runtime instrumented. Require no invalid access, no newly lost allocations, a bounded live count and clean shutdown on the supported subset. Preserve explicit diagnostics for unsupported aliases.
5. **Verify the artifact users will run.** Test both a clean executable and the Python companion from outside the repository. Check normal paths and paths with spaces, absent tools, missing runtime, a read-only installation and offline execution. Publish the target matrix and the known limitations alongside the binaries.

### Weeks 7–12 — A deliberately narrow developer preview

* **One entry point for discovery.** Show which command is running, which backend was selected, where the runtime came from, and whether Python is needed for importing. Print a source-by-source eligibility report before compiling.
* **One maintained tutorial.** Run Python → inspected Mapanare → executable → library → Python and Rust consumers. Use the same reference file, give the output path explicitly and include a safe rejection. Test every displayed command from a clean checkout.
* **One target first.** Start on Linux x86-64. Add Windows x64 and macOS arm64 only after clean-machine validation with both callers. Test the actual distribution formats, loader behavior, signing and runtime resolution. Keep the existing native-platform work on the roadmap.
* **One application trial at a time.** Run pilot A with three independent teams if available. Track time to first correct result, reasons for refusal, coding and maintenance time, whole-job gains and four-week reuse. Proceed to pilot B when normal imports and packaging work. A reusable calculator or existing desktop milestone can exercise the same distribution work.

### Months 4–12 — Choose the next investment from observed use

| Evidence collected | Action |
|---|---|
| At least two of three teams reuse a kernel after four weeks, get exact results and hit their outcome target | Invest in package ergonomics, generated Rust declarations and supported data layouts. |
| Teams like the report but rewrite the output in Rust | Keep the eligibility and parity tools. Test a Rust migration assistant before considering source generation. |
| Direct Rust wins on time to deliver, maintenance and runtime | Recommend direct Rust for this audience. Redirect language work to complete applications and reliable workers. |
| Python users spend most time in a remote service or optimized dependency | Stop pitching computation speed. Only pursue the worker if failure handling or deployment improves measurably. |
| Queue, stream, ownership or shutdown tests still fail | Keep the affected primitives experimental. Narrow supported combinations and prioritize the failing trace. |
| A package can change provenance after an integrity failure | Hold distribution through that channel until locked installs, integrity failure and atomic replacement are tested. |

## What deserves ongoing maintenance

| Surface | Investment | Evidence required before expanding |
|---|---|---|
| Language, compiler, ownership | Highest | Deterministic diagnostics and executable parity, stable memory behavior, strict self-compilation |
| Python bridge and Rust callers | Narrow pilot | Measured advantage, two consumers, transparent rejection and an explicit binary contract |
| Formatting, LSP, docs, package resolution | Keep on the core path | Open a real project, edit, diagnose, format, test, build and reinstall without losing data or changing dependencies |
| Agents, signals and streams | Fix and demonstrate one vertical slice | Payload delivery, full queues, cancellation, computed updates, lazy transforms and shutdown with observable results |
| AI schema support | Tie to the worker | Typed decode or typed failure for known adversarial and malformed fixtures without a live account |
| Tensors, GPU and WebAssembly | Maintain proven subsets | Independent CPU reference, alias and shape tests, device or browser execution and a user who needs the target |
| Extra transpilers, new backends, platform expansion | Defer speculative additions | Demonstrated users, named maintainer and a compatibility budget |

## Release and adoption dashboard

Use counters that a contributor can reproduce. Keep unavailable data blank. Report regressions and excluded cases alongside successes.

| Measure | Baseline from this audit | Proposed release or investment threshold |
|---|---|---|
| Source files altered by inspection | 2 of 2 disposable probes | Zero across default, failure and alias cases |
| Silent Python semantic changes | All three negative programs exhibited a mismatch | Zero accepted mismatches. Report explicit refusals separately. |
| Native modules accepted / selected outputs correct | Retained binary 92/104 and 5/9. Earlier binary 104/104 and 9/9. | All current sources and all mandatory outputs on the exact candidate and successor |
| Self-compilation and source provenance | Earlier binary failed to produce valid current compiler IR. Tracked source differs from generated. | One verified source digest, clean stages, byte-identical nonempty IR |
| ABI support | Integer experiments successful. Generic and import cases failed. | Every exported function present and callable, every unsupported shape refused, clean loading on each claimed target |
| Worker stability | Signal counter failed. Long-running behavior unmeasured. | All primitive fixtures pass, every accepted message reaches a result or explicit error, bounded repeated-workload memory |
| Time to first correct result | Unmeasured outside this checkout | Proposed median under 15 minutes for an unfamiliar developer on a supported clean machine |
| Continued use | No independent cohort measured | Proposed two of three pilots still using the result after four weeks |

The strongest future claim would be a reproducible case study showing the original Python program, a clearly defined supported subset, the exact Mapanare output, an independently verified Rust caller and the cost of maintaining it after a change. A second study should demonstrate a worker recovering from bad data without losing messages or growing memory. Those two stories would justify a larger roadmap.
