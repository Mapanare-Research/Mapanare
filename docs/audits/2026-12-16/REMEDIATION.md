# Mapanare 5.54.2 repair record

16 December 2026 · [Original findings](README.md) · [Acceptance criteria](roadmap.md) · [Python migration guide](../../guides/python_to_native.md)

**Decision — continue the bounded Python-to-native pilot on Linux. Keep the native release on hold until the hosted Linux, Windows and macOS jobs pass.** These changes are on the branch `claude/source-overwrite-regression-tests-d5f40c`, on top of `d87e2b26`. The installed compiler, retained comparison build, version number and published artifacts have not been replaced. Existing binaries keep their previous behavior until rebuilt.

## What changed for users

| Area | Behavior after this pass | Evidence and limit |
|---|---|---|
| Source preservation | The Python CLI derives output names from the final suffix. It refuses input aliases, including symlinks and hard links. Text generation uses a temporary file beside the destination and replaces it after writing. | [CLI regression tests](../../../tests/cli/test_output_safety.py) cover Python, PHP, Mapanare, dotted paths, WebAssembly, JSON diagnostics and failed writes. External tool writes are prechecked. They do not share the atomic text writer. |
| Native output paths | Single-file `build`, `compile` and `emit-llvm` guard the primary input. | The seed has no portable same-file operation. When a destination exists, the native guard compares contents. It can refuse a separate byte-identical file and reads an existing destination into memory. Directory builds and concurrent filesystem changes require separate coverage. |
| Python importer | Unsupported behavior such as assertions, exception handlers, imports, decorators, silent parameter defaults and chained comparisons now stops translation with a source location. The original arithmetic examples give −3, 2 and 3.5. | [Importer tests](../../../tests/python_compat/test_from_python.py). The importer accepts a restricted subset. Large integers, mixed numeric coercions, object semantics and dynamic effects still need independent checks. |
| Integer arithmetic | Mapanare integer division truncates toward zero. Remainders follow the dividend. Translated Python uses separate floor and remainder helpers. The optimizer no longer rewrites a negative remainder as a bit mask or discards a potential arithmetic failure. | [Executable checks](../../../tests/llvm/test_checked_arithmetic.py) cover C and LLVM at O0 and O2. Checked integer failures terminate the process. Validate divisors and ranges before entering a shared library. No claim of checked overflow for all arithmetic. |
| Python bindings | Reject incompatible signatures, preserve root exports across imports, build in a staging directory, check the shared library and exports, and restore the previous library if wrapper publication fails. | [Binding tests](../../../tests/bind/test_python_binding.py). Keep the wrapper and library together. Publication has rollback for ordinary errors, with no transaction across crashes or concurrent installers. Keep unsupported aggregate and generic signatures out of the pilot. |
| Python and Rust | A copied Python prime counter is transpiled and built once. A CPython host compares 504 inputs. A Rust program checks seven answers, including 148,933 below two million. An assertion-bearing input must be refused before publication. | [Executable two-host test](../../../tests/python_compat/test_rust_consumer.py). Rust uses a handwritten C declaration for a single integer function. There is no automatic Rust source or crate generator. |
| Signals | The original [counter](../../../examples/signals/counter.mn) prints `0 0 1 2 5 10 10 20` on successive lines through the Python bootstrap. Computed values track dependencies and callbacks use the actual payload size. | [Signal checks](../../../tests/integration/test_bootstrap_signals.py) include chained and aliased signals and a Float-to-Bool result. The supported subset is local Int, Float and Bool expressions in non-loop contexts. The native compiler now has its own signal implementation ([specification §10](../../SPEC.md)). |
| Agents | The native compiler supports `spawn`, `<-`, `try_send`, `sync`, `recv_timeout(ms)` and `stop()`. Each agent has a bounded queue that waits when full, and is released when its last reference goes away ([specification §9](../../SPEC.md)). The Python compiler builds a smaller subset with its LLVM and C backends: one input, at most one output, and Int, Float, Bool or String messages. It refuses everything else with a message that names `mnc`. The WebAssembly backend refuses agents. | [Agent and stream tests](../../../tests/integration/test_agents_streams.py) run each program through the Python compiler at O0 and O2, its C backend and the native compiler, all under AddressSanitizer. Supervision is planned. Pipes cannot be spawned by either compiler. |
| Streams | The native compiler builds finite streams over a list, map keys or a range. It supports map, filter, take, skip, collect, fold, for_each and `for` loops, and a stream runs its recipe again each time it is consumed ([specification §11](../../SPEC.md)). The Python compiler supports Int, Float and Bool elements over a list, a single pass, and callbacks that capture nothing. The WebAssembly backend refuses streams. | The same tests, plus lowering tests for each refusal. Infinite and asynchronous streams are not built. |
| Typed AI results | `ask_with_schema`, `from_json::<T>` and `decode_to::<T>` check a reply against the schema of its struct before any field is read. Malformed JSON, a missing field and a member of the wrong type each return an error that names the place, as in `steps[1].hours: expected integer, got string`. No field gets a default. The schema now describes list items, map values, nested structs and enums. The native compiler gained `from_json::<T>` and `decode_to::<T>`. The `fixture` provider reads a reply from a file ([guide](../../stdlib/ai.md)). | [Typed AI tests](../../../tests/integration/test_typed_ai_results.py) use a local reply with a nested object and a typed list, through the Python compiler at O0 and O2 and the native compiler, under AddressSanitizer. Leaks are checked on the native runs only: the Python compiler does not free what the JSON parser allocates. |
| Package installation | A normal manifest install can reuse a compatible verified pin or restore its archive or Git commit. A checksum failure now stops installation. Registry fallback is limited to a missing metadata response. Extraction and publication use staging and rollback. | [Registry tests](../../../tests/registry/test_install_integrity.py) use local fixtures. Named installs still allow explicit updates. Existing content checks cover the manifest and Mapanare sources. An entire multi-package update is not crash-atomic. No public registry was contacted. |
| Release evidence | The four README badges count fixtures. The release scripts check generated compiler source, verify smoke-test output and require exact self-hosted IR comparison. | [Source and workflow tests](../../../tests/bootstrap/test_compiler_source.py). Hosted Linux, Windows and macOS jobs still need to run. A fixture count alone says nothing about execution results. |

## Native compiler investigation

The tracked combined source had drifted from its modules. Recreate it with `python scripts/concat_self.py` and verify without rewriting with `python scripts/concat_self.py --check`. The workflow checks the same compiler input used for the fixed-point job. The old retained compiler was used only as a seed in a scratch directory. Keep it with its matching runtime until an independently verified replacement exists.

* The native match lowering path used a nested option/list representation that generated an invalid aggregate. The revised path avoids that representation. Enum copying now uses stable SSA identifiers for nested string fields.
* The verifier used the display limit as a control-flow limit. It now rejects malformed MIR even when diagnostics are capped and checks blocks beyond the previous cutoff. A harness supplies 0, 999, 1,000 and 1,001 errors and exercises late-block violations.
* Native integer division and remainder use checked paths. The compiler no longer promises LLVM that all functions will return. Invalid divisors and the signed minimum divided by −1 fail explicitly.
* An intermediate rebuild assembled successfully and passed the first-generation corpus, then failed during the next self-compile. The failing code treated optional and struct values as owners across unrelated stores. The updated emitter handles absent payloads, distinguishes call results from borrowed stores and resets temporary ownership metadata at every function boundary.
* Ownership now holds across borrowed struct fields, returned boxed payloads, list mutation through parameters and repeated calls. The [memory ownership work log](../../roadmap/memory-ownership/WORK_LOG.md) records each repair with its test.
* The Python compiler's LLVM backend freed a string, closure or box built in a loop only when the loop body was a single block. It now finds loops from the control-flow graph, so a value built after an `if` inside a loop is freed too.

## Local verification

These are separate, overlapping runs on Linux x86-64 through WSL on 23 December 2026. One test may appear in several rows. Ruff and mypy ran on the Windows host.

| Check | Observed result |
|---|---|
| Whole Python test suite, run as three independent groups with the new native compiler selected | 9,556 passed and 38 failed on the first run. 31 failures came from test stubs that returned 0 from functions declared to return String, which the new return check rejects. 3 came from tests fixed here: two expected-failure markers without a tracking version, a map literal written without `#`, and the dev-clone check in a git worktree. After the fixes the stdlib folder passed 1,046 tests and the other affected files 220. The last 4 depend on this machine: the formatter check fails only on Windows CRLF copies of the fixtures, and this WSL environment cannot run its own black, ruff and mypy launchers. |
| Strict fixed point and seed | The strict verifier passed with both compilers. The refreshed seed rebuilt the compiler without Python, and the seed-built compiler, the Python-built first generation and the seed itself all give the same LLVM. |
| CI native job, first generation built by the Python compiler | 104 of 104 fixtures, 14 of 14 stage 2 modules valid, startup and compile benchmark gates passed, 39 bootstrap tests passed and 17 skipped. |
| Agents and streams | The agent program and the stream program each passed on four backends under AddressSanitizer, 8 runs in all. ThreadSanitizer reported nothing for three agent programs that fill a queue, time out and stop. |
| Acceptance list from the language review | All nine items passed: typed agent, rejected string, full queue, bounded shutdown, reactive signal, lazy stream, tensor ownership, typed AI result and repeatable package. Every item but the last runs through the Python compiler at O0 and O2 and through the native compiler. `try_send` on a full queue is native only, and the test checks that the Python compiler refuses it. |
| Test suite after the typed AI change | On the final source, the folders that run the native compiler or compile its source passed 3,113 tests. The other folders ran before the last edits to how the native compiler names imports: the standard library, checker, specification and runtime passed 1,720, and the rest passed 4,466 and failed 4, all because of this machine: the formatter check on Windows CRLF copies, and three tests that start ruff, mypy or pytest launchers that do not run in this WSL environment. |
| Strict fixed point after the typed AI change | Passed on the changed compiler source. Stage 2 and stage 3 LLVM are byte-identical, SHA-256 `19391aa1e8c370ecfe371cebdc3ff09e2428b45b7ba6f9c897801c21903f9cac`, and both compilers pass all 104 fixtures. `build_from_seed.sh --verify` still builds the compiler from the unchanged seed. |
| WebAssembly | Both CI examples run under wasmtime. A range loop prints 10. Agents and streams are refused with a message naming the function. |
| Static checks | Black and ruff are clean. Mypy found no errors in `mapanare/` or `runtime/` when given the parser and language-server packages. Documentation drift, documentation freshness, the combined compiler source and every `make ci-gates` check passed. |

The refreshed seed manifest records the combined compiler source (SHA-256 `0c0baa1c098e54d35a923b81a068df7dcb69f21e84077c46ec8fb2f0109857db`), the runtime archive (`8ca5817e109265f79651ea2c062aa9d4b0bdddf9446a3d5474c8a3af107b8c5b`) and Clang 18.1.3. An earlier isolated build from a retained compiler failed at generation 2. This run supersedes its hashes.

### Release status

| Artifact | Evidence | Decision |
|---|---|---|
| Strict fixed point | The [strict verifier](../../../scripts/verify_fixed_point.py) builds each generation at O2. Its stage 2 and stage 3 LLVM are byte-identical, SHA-256 `704d273a666d7fb665efaf0adcb28ffcd896b756438deed0e85eabc0ed948917`. A separate build found generation 4 identical too. Both compilers emit valid LLVM for all 104 fixtures, and the 99 fixtures with expected output print it. | Reproduced locally. The earlier `block has no instructions` failure and the cleanup crash are fixed. |
| Repository Linux seed | Refreshed from that compiler. `scripts/build_from_seed.sh --verify` builds a compiler from the seed with no Python and checks that it reproduces the seed. | Fixed. The old seed binary `bootstrap/seed/linux-x86_64/mnc` is no longer used. |
| Hosted jobs | Not run. The Windows and macOS bundles have not been verified on their own platforms. | **Still blocks the release.** |

## Repeating the checks

Use a Linux x86-64 development checkout with the native archive built, Clang, LLVM tools and Rust available. Run from the repository root. The Rust test requires the actual host tools. Inspect skips on any other platform.

```bash
python scripts/concat_self.py --check
python scripts/check_doc_freshness.py
python -m pytest -q -rs tests/cli/test_output_safety.py tests/python_compat tests/bind \
  tests/registry tests/llvm/test_checked_arithmetic.py tests/llvm/test_list_inline.py \
  tests/integration/test_bootstrap_signals.py tests/test_bump_version.py tests/test_doc_freshness.py
```

Select a specific Linux compiler candidate and runtime for the native checks. The second variable selects the compiler for the historical link-and-run suite. It otherwise defaults to the installed stage 1 binary. Run this procedure for each generation.

```bash
export MAPANARE_TEST_MNC=/absolute/path/to/the/candidate
export MAPANARE_TEST_COMPILER="$MAPANARE_TEST_MNC"
export MAPANARE_TEST_RUNTIME="$PWD/runtime/native/libmapanare_rt.a"
python -m pytest -q -rs tests/bootstrap/test_compiler_source.py tests/llvm/test_llvm_link_all.py
```

The [strict verifier](../../../scripts/verify_fixed_point.py) also requires a successful optimized build, validated nonempty LLVM, exact output for designated examples and byte-identical stage 2 and stage 3 output for the same source. A development build at O0 cannot certify the optimized release.

## Remaining work in order

Items 1 to 3 of the previous list are done: the strict optimized fixed point, the ownership checks, and native signals, agents and finite streams.

1. Run the hosted Linux, Windows and macOS jobs. Verify the Windows and macOS bundles independently. Save the source, toolchain, runtime and executable hashes in the release manifest.
2. Done on 23 December 2026: typed AI results are checked against their struct on both compilers ([language findings](reviews/07-coral.md), item 4), and [one test](../../../tests/integration/test_acceptance.py) runs the whole acceptance list from that review. The adapter still puts the schema in the prompt and checks the reply; it does not use the providers' own structured-output modes. No live provider was contacted.
3. Close the Python compiler's known gaps or keep them refused. A write to a list element through a parameter stays in the callee at O0, and at O2 the optimizer merges a `let` copy with the original. A temporary list literal built inside a loop leaks. The WebAssembly backend has no agents or streams.
4. Update the importer to emit colon blocks before brace syntax is removed. The current walkthroughs emit a deprecation warning. Publish a versioned scalar ABI manifest, generate a Rust client from it and test one clean installation on Linux with both hosts. Keep the Python reference and a fallback for every proposed workload.
5. Measure a complete user workload before expanding the pilot. Track boundary cost, rejected inputs, end-to-end time, repeated-call memory and maintenance effort. The original [timings](experiments.md) predate these repairs.
