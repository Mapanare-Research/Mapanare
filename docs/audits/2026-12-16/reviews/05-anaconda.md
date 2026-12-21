# Anaconda — build, testing and release review of Mapanare 5.54.2

**Reviewer** Anaconda

**Personality** I want the file a user installs to be the file that passed the check.

**Previous review** [5.47.5](../../../../.reviews/v5.47.5/anaconda/findings.md)

**Verdict** NEEDS WORK for publishing a dependable migration toolchain

**Confidence** 9/10 for local failures and workflow structure. Hosted CI and public binaries were outside this review.

**Files reviewed** `.github/workflows/{ci,integration,publish,sanitizers}.yml`, `Makefile`, `scripts/{build_stage1.py,build_from_seed.sh,concat_self.py,verify_fixed_point.py,verify_fixed_point.sh,check_doc_freshness.py}`, `tests/{bootstrap/test_fixed_point_validation.py,bind/test_python_binding.py}`, `mapanare/cli.py`, `pyproject.toml`.

## Executive summary

The project can distinguish failure to compile, invalid LLVM, a wrong executable result and a compiler that cannot reproduce itself. This is a valuable foundation. A public claim needs a tighter connection between the code that passed, the source packaged into the release and the behavior users see on a clean machine.

There is also a direct risk for a person trying the Python feature. Two ordinary inspection commands overwrote disposable Python inputs. Fix this before sending a migration tutorial to users.

## Progress since last review

The earlier review emphasized detecting silently failing checks. The strict verifier now has useful negative tests and the documentation gate reported real drift locally. The previous successful fixed point remains plausible for its recorded artifacts. Using two different local compiler binaries with the same runtime gave different results. Preserve the hashes before drawing a conclusion about a revision.

## Strengths

* `scripts/verify_fixed_point.py:37–90,108–169` records compiler and runtime digests, rejects a nonzero compiler exit even if it wrote output, assembles the corpus, executes nine selected programs per compiler and compares nonempty IR exactly. `tests/bootstrap/test_fixed_point_validation.py:11–40` checks key failure modes.
* `.github/workflows/ci.yml:141–182,886–929` includes registry and documentation checks, builds the runtime and compiler and runs a separate fixed-point job. The current shell entry delegates to the Python verifier.
* `.github/workflows/integration.yml:39–58` records test results even on failure. `.github/workflows/sanitizers.yml:42–57` compares Valgrind findings against a baseline. A baseline prevents some regressions but can include known defects.

## Issues found

1. **CRITICAL — Default output paths can destroy Python source.** `mapanare/cli.py:1385–1387,1533–1535` derives output by replacing the literal `.mn`. For `example.py` the input and output strings are identical. Two separate disposable files containing `print(101)` were replaced by LLVM IR and C source respectively. Both commands returned zero. Derive the extension from the actual suffix. Reject input/output identity, including explicit aliases and same-file links, before opening a writer. Write to a temporary file and replace the intended output only on success. Test success, syntax failure, explicit same-path output and paths with spaces. Assert the original's hash in every case. Until fixed, always specify a separate output. Inspect other emitters using the same naming pattern before expanding support.
2. **HIGH — Different sources can enter verification and distribution.** `scripts/build_stage1.py:53–85` follows imports. `scripts/verify_fixed_point.py:122–125` regenerates combined source. `scripts/build_from_seed.sh:40` and `.github/workflows/publish.yml:842,892,926,951` consume the tracked snapshot. The measured normalized hashes differ. Require a deterministic generation check, the same hash for all jobs, and tests on the final unpacked artifacts. The no-Python bootstrap can still consume a tracked snapshot validated upstream. See [the four differences](03-cobra.md#issues-found).
3. **HIGH — A missing binding can evade the caller and the tests.** With Clang intentionally absent from one process's path, `bind` returned zero and wrote a Python module and an LLVM file without a shared library. `tests/bind/test_python_binding.py:73–88` skips that missing product. Require isolated builds, a load test and an export check. Skip only a predeclared optional job before starting the build. In a required job, a missing product must fail.
4. **MEDIUM — The seed smoke job can silently omit inputs.** `.github/workflows/ci.yml:866–881` looks for `03_functions.mn`. The tree has `03_function.mn`. The file-existence conditional skips a missing name, and the check only requires zero recorded failures. Use one inventory, require all three files and assert three successful compiler exits and three assembled outputs. Remove one file in a test fixture to prove the job fails.
5. **MEDIUM — The badge check confuses inventory and success.** `scripts/check_doc_freshness.py:55–56,85–100,120–135` treats the number of files as both expected numbers in a passing badge. It detected seven stale references to 103 against 104 files. Updating them all to 104/104 would claim an outcome the file count cannot establish. Generate a count of fixtures and an independent per-artifact result. Publish both LLVM validation and executed checks.
6. **MEDIUM — The component jobs and the downloadable product differ.** `.github/workflows/publish.yml:22–36,173,208,737` orders a release record, Python publishing and multiple packaging jobs. The record can exist before all formats are validated. Create a draft, test each archive from outside the source checkout with a controlled PATH, and promote the release only after all required assets and checksums agree. Test the actual companion needed by `mnc compile file.py`.

## Recommendations

Fix input preservation first. Make a fresh artifact directory and output verification mandatory for binding builds. Consolidate the compiler source digest across CI, seed and publication, then build a release manifest listing target, toolchain, source hash, runtime hash, compiler hash, tests run, skips and failures. Store failed examples with the artifact. Keep the historical baseline immutable until an independent successor passes.

For documentation, separate “104 source fixtures”, “assembled by compiler X”, “executed with runtime Y” and “published on platform Z”. Require output equality for the Python examples, signed arithmetic, a failing assertion, the signal counter and both import variants of a bound library.

## Post-production health assessment

Conditional for local development. Hold a general migration release. The local retained compiler produced 92 valid modules from 104 fixtures and matched five of nine selected outputs. The earlier preserved compiler produced 104 and nine respectively with the same runtime. Neither figure establishes that a fresh build of the current source passes. The difference matters more than any subjective grade.

## Raw notes

The console scripts declared in `pyproject.toml:38–41` are `mapanare`, `mapa` and `mapanare-lsp`. In this checkout `mapanare/self/mnc-stage1` was the runnable compiler. The unrelated root `mnc-stage1` failed with an executable format error. The locally built root `mnc` printed an unknown version. Exact paths are necessary. A normal pytest collection crashed loading the installed PyYAML extension. A per-process pure Python fallback collected 9,806 cases. No dependency files were modified.

[Audit overview](../README.md) · [Verification record](../verification.md)
