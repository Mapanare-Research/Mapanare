# Mapanare 5.54.2 repair record

16 December 2026 · [Original findings](README.md) · [Acceptance criteria](roadmap.md) · [Python migration guide](../../guides/python_to_native.md)

**Linux x86-64 self-hosting passed on 21 December 2026 UTC.** The optimized compiler reproduced the entire input LLVM byte for byte. A clean Python bootstrap independently reproduced the same LLVM. Windows and macOS packaging still need validation. No release was published.

## 21 December native compiler update

The compiler used to free a return value that a later optimization pass still read. Rebuilding it twice exposed the problem even on a two-argument function. The fix gives the caller an independent box when returning a borrowed optional value, initializes the absent payload to null, and preserves the sender's references when enum construction copies or retains fields. The list changes also keep separately mutated instruction lists independent.

An earlier development build alternated between two different LLVM outputs. Comparing three successive compilations exposed redundant moves that cleared an argument list before lowering had finished reading it. The [native regressions](../../../tests/bootstrap/test_compiler_source.py) exercise repeated reads, absent values, enum list mutation and reuse after construction. A separate closure fix passes captured arguments on direct calls. The Python frontend now resolves a bare `self` to its implementing type. The [traits example](../../../tests/golden/28_traits.mn) adds 3 and 7, so its correct first result is 10.

The [strict verifier](../../../scripts/verify_fixed_point.py) assembled 104 programs per compiler and checked exact output for all 49 programs with expected files. The earlier check selected nine. Both generations passed. The verified Linux compiler was installed locally at `./mnc` and `mapanare/self/mnc-stage1`. The previous local binaries and archive were saved in `build/before-native-ZaYKz6QQ`.

| Evidence | Result |
|---|---|
| Source | Native changes in `add8ba69`. The build started with those changes still in the working tree based on `d87e2b26`. The local manifest is `build/fixed-point-42gcba7n/manifest.json`. |
| Toolchain | Linux x86-64 under WSL, Ubuntu Clang and LLVM 18.1.3, optimized successor built with `-O2` |
| Combined compiler source SHA-256 | `1c1a18ad7f3ab00194d22755442e04f0fb31822f4aa2ed4d9abcb53d558d28cb` |
| Runtime archive SHA-256 | `817762f1e77d5bad4cf222bb32ae12f4daa94bf021a172cbe00c682bbca52c84` |
| Optimized successor SHA-256 | `3b7bd1818ed77ea19df485bc244144775fb1c955f7667bc1dc250e1ad7eb34bd` |
| Stripped Linux seed SHA-256 | `8dda8d877db2c1e4b22f726d732426c404953c1ee37f2ff75a8db0ae6559aab4` |
| Stage 2 and 3 LLVM SHA-256 | `db466b1ef62f629206a744511a84b548a25c3962016db00c60e31b8cab593133` for 1,277,648 lines each |

The initial compiler for this verification came from the retained native build. A separate Python bootstrap with `STRIP=0 MNC_BUILD_OPT=-O0` produced a first-stage compiler with SHA-256 `14c8351e31b9c42487c482d00b0fd3b271a4feffc2874d3f7e00f24376d98999`. It also passed 104 LLVM checks and 49 exact output comparisons before emitting identical full compiler LLVM. An earlier intermediate reproduced the whole compiler but failed on six method and list comprehension examples. The ownership transfer fix in `6326fc5e` closed those failures.

The old Linux seed rejected the cache calls. Its replacement is the stripped optimized successor verified above. In a clean scratch tree, `bash scripts/build_from_seed.sh --verify` needed no Python. It reproduced the same LLVM hash in all three stages and assembled 104 fixtures with zero failures. Five programs built with this compiler also printed the recorded results, including `11_closure`, `28_traits` and `104_for_continue`. The script now checks the candidate before replacing `./mnc` and passes the version from `VERSION` into the runtime.

**Remaining memory work.** Valgrind found no invalid accesses in the development compiler on the function, closure, trait and repeated optional-value probes. It reported 225,048 to 656,116 bytes definitely lost per process. Two further Python-emitter probes exposed leaked nested optional payloads and a string alias kept past the iteration that owned the call result. Long-running compiler memory use remains open.

## 16 December investigation

The results below describe the original working tree before the 21 December repairs. The release recommendation at that point was to continue the bounded Python-to-native pilot on Linux and hold the native release.

## What changed for users

| Area | Behavior after this pass | Evidence and limit |
|---|---|---|
| Source preservation | The Python CLI derives output names from the final suffix. It refuses input aliases, including symlinks and hard links. Text generation uses a temporary file beside the destination and replaces it after writing. | [CLI regression tests](../../../tests/cli/test_output_safety.py) cover Python, PHP, Mapanare, dotted paths, WebAssembly, JSON diagnostics and failed writes. External tool writes are prechecked. They do not share the atomic text writer. |
| Native output paths | Single-file `build`, `compile` and `emit-llvm` guard the primary input. | The seed has no portable same-file operation. When a destination exists, the native guard compares contents. It can refuse a separate byte-identical file and reads an existing destination into memory. Directory builds and concurrent filesystem changes require separate coverage. |
| Python importer | Unsupported behavior such as assertions, exception handlers, imports, decorators, silent parameter defaults and chained comparisons now stops translation with a source location. The original arithmetic examples give −3, 2 and 3.5. | [Importer tests](../../../tests/python_compat/test_from_python.py). The importer accepts a restricted subset. Large integers, mixed numeric coercions, object semantics and dynamic effects still need independent checks. |
| Integer arithmetic | Mapanare integer division truncates toward zero. Remainders follow the dividend. Translated Python uses separate floor and remainder helpers. The optimizer no longer rewrites a negative remainder as a bit mask or discards a potential arithmetic failure. | [Executable checks](../../../tests/llvm/test_checked_arithmetic.py) cover C and LLVM at O0 and O2. Checked integer failures terminate the process. Validate divisors and ranges before entering a shared library. No claim of checked overflow for all arithmetic. |
| Python bindings | Reject incompatible signatures, preserve root exports across imports, build in a staging directory, check the shared library and exports, and restore the previous library if wrapper publication fails. | [Binding tests](../../../tests/bind/test_python_binding.py). Keep the wrapper and library together. Publication has rollback for ordinary errors, with no transaction across crashes or concurrent installers. Keep unsupported aggregate and generic signatures out of the pilot. |
| Python and Rust | A copied Python prime counter is transpiled and built once. A CPython host compares 504 inputs. A Rust program checks seven answers, including 148,933 below two million. An assertion-bearing input must be refused before publication. | [Executable two-host test](../../../tests/python_compat/test_rust_consumer.py). Rust uses a handwritten C declaration for a single integer function. There is no automatic Rust source or crate generator. |
| Signals | The original [counter](../../../examples/signals/counter.mn) prints `0 0 1 2 5 10 10 20` on successive lines through the Python bootstrap. Computed values track dependencies and callbacks use the actual payload size. | [Signal checks](../../../tests/integration/test_bootstrap_signals.py) include chained and aliased signals and a Float-to-Bool result. The supported subset is local Int, Float and Bool expressions in non-loop contexts. The separate self-hosted signal implementation remains open. |
| Package installation | A normal manifest install can reuse a compatible verified pin or restore its archive or Git commit. A checksum failure now stops installation. Registry fallback is limited to a missing metadata response. Extraction and publication use staging and rollback. | [Registry tests](../../../tests/registry/test_install_integrity.py) use local fixtures. Named installs still allow explicit updates. Existing content checks cover the manifest and Mapanare sources. An entire multi-package update is not crash-atomic. No public registry was contacted. |
| Release evidence | The four README badges count fixtures. The release scripts check generated compiler source, verify smoke-test output and require exact self-hosted IR comparison. | [Source and workflow tests](../../../tests/bootstrap/test_compiler_source.py). Hosted Linux, Windows and macOS jobs still need to run. A fixture count alone says nothing about execution results. |

## Native compiler investigation

The tracked combined source had drifted from its modules. Recreate it with `python scripts/concat_self.py` and verify without rewriting with `python scripts/concat_self.py --check`. The workflow checks the same compiler input used for the fixed-point job. The old retained compiler was used only as a seed in a scratch directory. Keep it with its matching runtime until an independently verified replacement exists.

* The native match lowering path used a nested option/list representation that generated an invalid aggregate. The revised path avoids that representation. Enum copying now uses stable SSA identifiers for nested string fields.
* The verifier used the display limit as a control-flow limit. It now rejects malformed MIR even when diagnostics are capped and checks blocks beyond the previous cutoff. A harness supplies 0, 999, 1,000 and 1,001 errors and exercises late-block violations.
* Native integer division and remainder use checked paths. The compiler no longer promises LLVM that all functions will return. Invalid divisors and the signed minimum divided by −1 fail explicitly.
* An intermediate rebuild assembled successfully and passed the first-generation corpus, then failed during the next self-compile. The failing code treated optional and struct values as owners across unrelated stores. The updated emitter handles absent payloads, distinguishes call results from borrowed stores and resets temporary ownership metadata at every function boundary.

## Local verification

These are separate, overlapping runs on Linux x86-64 through WSL. One test may appear in several rows. The Python type and style checks ran on the Windows host. The entire repository suite was not run.

| Check | Observed result |
|---|---|
| LLVM suite excluding the separately run native link corpus, bindings, Python compatibility, signals, output safety, registry and badge tests | 998 passed |
| CLI, packages, banners, WebAssembly, targets, semantic checks, MIR, optimizer, FFI and specification | 1,337 passed, 13 skipped |
| Release matrix | 11 passed separately using the pure-Python YAML reader. The environment's YAML extension had crashed during earlier checks. |
| First temporary compiler, native link corpus, source and bootstrap checks | 130 passed. The seed failure tests intentionally use controlled test doubles. The actual seed build remains blocked. |
| Signal integration, LLVM signal generation, lowering, specification and semantic tests | 507 passed. Includes 12 executions built with AddressSanitizer for the C and LLVM emitters at two MIR optimization levels. |
| Importer, registry and Rust host | 140 passed. Both the guide and the first two audit walkthroughs also ran from fresh directories. The Rust batch host checked 10,201 input pairs and eight batch sizes. |
| Static checks | Ruff and mypy passed on 26 changed Python files. Mypy used explicit package bases and silent imported-module checks. Generated source, README counts, documentation drift, workflow structure, hollow features, struct registry and skip checks passed. |

The final combined input for the isolated build has SHA-256 `b747108212a9c5891d8dae7ba2ea603b191ae29cf927df412710cfcf8709a743`. The runtime archive has SHA-256 `9096b2458f6da3228fa77a24437019520ab50836a5b71ae54174be1af017d1b4`. An older local stage 2 compiler from `build/fixed-point-c2fybyz0` emitted the input to Clang. The temporary compilers used `-O0 -mno-red-zone` and the project’s [compiler startup driver](../../../mapanare/self/mnc_main.c). This procedure exercises the retained-seed path separately from the checked-in seed and the Python bootstrap.

The first temporary compiler passed LLVM validation for 104 fixtures and all nine designated output comparisons. Its link-and-run suite exercised all 104 programs, checking exit status. In addition, the [nested option regression](../../../tests/bootstrap/test_compiler_source.py) that reproduced the malformed field index now assembles and prints `none` followed by `hello`. A separate run with the previously installed compiler failed on fixtures 103 and 104.

### Why the release is blocked

| Artifact | Evidence | Decision |
|---|---|---|
| Temporary generation 1 | The executable hash is `de34b6cfc1c16a29cf64e7d541c1ab21b93e2b6dc53a5a8afbd033affa65db3f`. It emitted 1,667,540 lines of valid LLVM for the combined source. The IR hash is `adc87fa127380c8afd6f71b777bbfdcd683a7452138740075fead010e3423326`. | Useful for diagnosis. Keep it separate from the installed toolchain. |
| Temporary generation 2 | Built from that LLVM with the compiler-specific startup driver. The verifier rejected both `01_hello.mn` and `02_arithmetic.mn` with `main::entry: block has no instructions`. The nested option program aborted during cleanup. Compiling the compiler itself crashed. | **No fixed point.** The third generation did not produce comparable IR. Keep the verifier enabled. |
| Repository Linux seed | The v5.51.0 seed rejected `__mn_build_cache_lookup` and `__mn_build_cache_store` before linking. A disposable build with three cache calls disabled passed assembly, then failed to compile unchanged source at both O0 and O2. | The [seed script](../../../scripts/build_from_seed.sh) now exposes diagnostics, rejects empty output and uses private intermediate paths. The cache bypass was discarded. |

The next compiler investigation should compare the MIR produced for the first two fixtures by both generations, starting with the first missing instruction. Check copies of the current basic block, instruction list writeback and returned state before changing optimization. For ownership, repeat the nested option test with a borrowed struct field, a copied list element and a returned value separately. The memory diagnostics on the second compiler were not clean. The full compiler diagnostic on an earlier build exceeded 120 seconds.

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

## Original follow-up list from 16 December

1. Reproduce a strict, optimized fixed point from a clean bootstrap. Check both generations against the complete corpus and expected outputs. Save the source, toolchain, runtime and executable hashes in the release manifest. Preserve all failing fixtures.
2. Verify ownership across borrowed struct fields, returned boxed payloads, list mutation and repeated calls. Run memory checks on the candidate compiler itself as well as the programs it generates. Keep shared-library input contracts narrow.
3. Finish self-hosted signal support. Require a real message payload, a full queue, cancellation, timeout and a clean shutdown in one worker. Verify a finite stream from ordinary source or issue a clear unsupported-operation diagnostic. See the [language findings](reviews/07-coral.md).
4. Update the importer to emit colon blocks before brace syntax is removed. The current walkthroughs emit a deprecation warning. Publish a versioned scalar ABI manifest, generate a Rust client from it and test one clean installation on Linux with both hosts. Verify the Windows and macOS bundles independently. Keep the Python reference and a fallback for every proposed workload.
5. Measure a complete user workload before expanding the pilot. Track boundary cost, rejected inputs, end-to-end time, repeated-call memory and maintenance effort. The original [timings](experiments.md) predate these repairs.
