# Boa — Python migration and developer experience review of Mapanare 5.54.2

**Reviewer** Boa

**Personality** A Python maintainer who must explain every changed answer and failed installation.

**Previous Version Reviewed** [5.47.5](../../../../.reviews/v5.47.5/boa/findings.md)

**Verdict** NEEDS WORK for automatic migration. A manually checked numeric pilot is reasonable.

**Confidence** 9/10 for the source paths below

**Files Reviewed** `mapanare/{cli,from_python,bind,ast_nodes,parser}.py`, `mapanare/self/{main,from_python}.mn`, `pyproject.toml`, `tests/{python_compat/test_from_python,self_hosted_transpiler/test_python,bind/test_python_binding}.py`, `examples/bind/math_lib.mn`, `docs/{for-python-devs,guides/python_to_native}.md`.

## Executive Summary

The most useful first product for a Python team is an answer to “Which of my functions can I move, and how do I know they still work?” Mapanare already parses Python, emits inspectable source, and can expose selected compiled functions to Python. Today, a successful translation can remove a check, execute an exception handler unconditionally or change integer arithmetic. Translating that result again into Rust would preserve the error.

Start with a single annotated, deterministic, bounded numeric function. Keep the Python implementation as the reference, run both on the same inputs, and route calls back to Python on unsupported input **before** invoking native code. Avoid side effects and data-dependent retries. Use the same cases for a hand-written Rust implementation when Rust is an actual deployment requirement.

## Progress Since Last Review

The previous 9.65/10 covered how the project closed deferred issues. This review asks about migration fidelity. A scoped `git diff v5.47.5 HEAD` shows changes to `mapanare/self/main.mn` and none to `mapanare/{from_python,bind,cli}.py`, `tests/{bind,python_compat}` or either Python guide. These concerns therefore predate the recent ownership work. The prior recommendation to create a successor ledger appears in [the v6 handoff](../../../../.reviews/v5.47.5/V5_TO_V6_CARRY.md). The proposed `tests/KNOWN_FAILURES.md` remains absent.

## Strengths

* `mapanare/cli.py:242–263,1940–1972` and `mapanare/from_python.py:934–947` expose the intermediate source and retain the original filename. Unsupported membership expressions already have a line-aware error path at `mapanare/from_python.py:302–318`. Apply that pattern consistently.
* `mapanare/cli.py:357–372` preserves eligible functions for a single-file binding build. `mapanare/bind.py:135–139,324–331` sets explicit call types. `tests/bind/test_python_binding.py:135–241` checks exported symbols, dynamic loading, signed integers, floats, basic strings and a pair of doubles. These are practical foundations for a restricted interface.

## Issues Found

1. **[HIGH] Translation can change control flow without an error.** In `mapanare/from_python.py:901–922`, the translator comments out the exception and context-manager syntax while emitting live bodies. A successful `try` can run its handler. Assertions become comments at lines 530–536. Lines 978–993 omit top-level executable statements when a function named `main` exists. A successful build can therefore hide behavior users rely on. Make executable builds reject each unsupported construct with a Python source location. Allow approximate output only through an explicit source-preview command that marks the output incomplete.
2. **[HIGH] Input and arithmetic contracts are underspecified.** Lines 38–41 map both division operators to `/`, with the negative floor difference documented inline. Lines 393–404 ignore keyword arguments such as `sep`. Lines 459–464 drop the third argument of `range`. Lines 589 onward can default unannotated parameters to `Int`. The guide at `docs/guides/python_to_native.md:3,22,57–67,77` generalizes from five scripts to zero-change speedups and identical integer arithmetic. Publish the tested domain, bounds on intermediate values and unsupported cases. Implement exact semantics or reject each operation lacking proof.
3. **[HIGH] Some unsupported foreign signatures lose type information.** `mapanare/parser.py:529–550` makes distinct generic, tensor and function nodes. `ast_nodes.py:51–81` shows these are siblings of `NamedType`. `mapanare/bind.py:90–111` turns those siblings into `Void`. Lines 150–161, 324–355 can then declare a real aggregate return as `restype = None` and discard it. Calling a function with an incorrect return convention is unsafe. The negative test at `tests/bind/test_python_binding.py:322–340` passes strings directly to the annotation helper, bypassing extraction. Validate the complete parsed signature, including nested fields, before emitting anything. Refuse unknown layouts. Keep `String`-bearing structures out of the pilot while the lifetime test at lines 271–319 remains unconditionally skipped. That skip documents an earlier problem and does not establish whether it still reproduces.
4. **[HIGH] A failed binding build can look successful.** `mapanare/cli.py:1864–1874,1904–1937,2592` writes the wrapper first, warns and returns normally on several native failures, and retries linking without the runtime. That can leave a missing, stale or unloadable library next to a fresh wrapper. The test helper skips missing libraries at `tests/bind/test_python_binding.py:73–88`. Build in isolation, require the right runtime, load and check exports in a fresh process, then publish the pair. A required build job should fail on missing output. Offer wrapper generation alone only as an explicit mode.
5. **[MEDIUM] Two command paths imply different dependencies.** Native `mnc compile` accepts four foreign extensions and calls `mapanare transpile` on PATH at `mapanare/self/main.mn:1040–1068`. The Python command selects PHP or falls through to the Python parser at `mapanare/cli.py:1950–1959`. `pyproject.toml:38–41` declares `mapanare`, `mapa` and the LSP command. Installing just that Python project does not declare an `mnc` console script. `tests/self_hosted_transpiler/test_python.py:21–96` checks names and lowering of the translator itself. That coverage cannot establish which translator a user actually ran. Document the required companion command, resolve it explicitly, use an argument vector for paths with spaces and reject unsupported extensions before dispatch.
6. **[LOW] A teaching example changes a calculation.** The Python `Point.magnitude` in `docs/for-python-devs.md:54–76` takes the square root. The Mapanare sample returns the sum of squares. For (3, 4) these are 5 and 25. Give both samples the same behavior and run them together in documentation tests.

## Recommendations

Make the first acceptance suite a black-box comparison. These are proposed checks, with CPython running normally and assertions enabled.

| Fixture | Reference behavior | Required migration outcome |
|---|---|---|
| `try` prints 1, `except ValueError` prints 2 | Only 1 | Exact output or refusal before compilation |
| `assert False` then `print(1)` | Assertion failure, no 1 | Equivalent failure or refusal |
| `-7 // 3`, `7 / 2`, `range(5, 0, -2)` | −3, 3.5, sequence 5, 3, 1 | Match each value and type or refuse |
| `print(1, 2, sep=",")` | `1,2` plus newline | Preserve separator or refuse |
| Return `List<Int>` or accept `Option<Int>` | Unsupported external layout | Generator error naming the declaration, no wrapper or native call |
| Native compiler unavailable after a successful build | New artifact unavailable | Nonzero exit, previous pair unchanged, clear error |
| Signed 64-bit endpoints and one value beyond each | Python accepts all four integers | Guard before conversion, send unsupported values to Python |

After correctness, measure wall time from the Python caller, including conversion, loading and error handling. Require a meaningful improvement over the current application on its real input distribution. A fast native loop with many expensive boundary calls can still slow the application down.

## Post-Production Health Assessment

Conditional for a narrow pilot. Block broad Python compatibility and automatic conversion claims on findings 1–2. Block distribution of generated libraries on findings 3–4. Use the existing function binding route for a bounded trial only after validating each signature and loading the artifact. The older panel's link-and-run discipline is directly applicable here.

## Raw Notes

This is a source review at `d87e2b26`. Paths and line numbers refer to the repository root. Tests cited here are specifications inspected in the tree. Live run results belong in the lead audit. `mapanare/cli.py:2560–2572` accepts `python`, `ts` and `go` for bindings. A Rust caller would need a separately reviewed interface today.

[Audit overview](../README.md) · [Verification record](../verification.md)
