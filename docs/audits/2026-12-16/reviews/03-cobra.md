# Cobra — Compiler architecture and bootstrap review of Mapanare 5.54.2

**Reviewer** Cobra

**Personality** A compiler engineer who wants to reproduce the exact program that ships.

**Previous version reviewed** [5.47.5](../../../../.reviews/v5.47.5/cobra/findings.md)

**Verdict** NEEDS WORK for distributing a trusted compiler or targeting Rust from MIR

**Confidence** 9/10

**Files reviewed** `mapanare/{mir.py,cli.py}`, `mapanare/self/{main,mir,lower,mir_opt,emit_llvm,mnc_all}.mn`, `scripts/{concat_self.py,build_stage1.py,build_from_seed.sh,verify_fixed_point.py}`, `.github/workflows/publish.yml`, `tests/bootstrap/test_fixed_point_validation.py`, `tests/llvm/test_mir_verifier.py`.

## Executive summary

The highest priority is to make the tested compiler and the distributed compiler come from the same sources. This checkout has two versions of its native compiler source. The tracked, combined version omits a fix for potentially freeing an object that a function has just returned. The Linux verification script builds a fresh copy. The release workflow reads the tracked copy.

The two compiler implementations also use different intermediate representations. The bootstrap compiler is written in Python. The native compiler is written in Mapanare. Both can teach us how to translate a typed function, but treating either intermediate representation as a ready-made Rust interface would create long-term support costs.

## Progress since last review

The [prior Rattler review](../../../../.reviews/v5.47.5/rattler/findings.md#ra2--concat_selfpy-lesson-surfaced--closed-in-one-cycle-low-positive) called for consistent regeneration of the combined file. **Regressed** in this checkout, as measured below. The previous architecture review's Cb.2 fixed-point requirement is **still open for this candidate**. The current verifier has stronger checks, including tests for a failed compiler that still wrote plausible output. The 10 October [ownership work log](../../../roadmap/memory-ownership/WORK_LOG.md) at lines 3–39 records an incomplete run with a native compiler built at `-O0`. It does not establish the status of every optimized build. The prior tensor and distributed supervision proposals stay outside this compiler review.

## Strengths

* The default stage 1 build follows the imported modules from `main.mn` (`scripts/build_stage1.py:53–85`). The native driver checks semantics, lowers, optimizes, verifies and emits in a readable sequence (`mapanare/self/main.mn:438–489`).
* `scripts/verify_fixed_point.py:37–90,108–169` checks process status, rejects empty IR, assembles every golden source's output, executes nine selected programs with expected text, and requires exact equality between the second and third compiler generations' LLVM text. It records the compiler, concatenation, runtime and IR hashes. The repository contains 104 tracked golden sources. The nine refer specifically to this check. Other tests have separate coverage.
* `tests/bootstrap/test_fixed_point_validation.py:11–40` exercises the gate's negative cases. This matters because an identical pair of empty files can otherwise pass an equality check.

## Issues found

1. **HIGH — The release and seed inputs omit compiler fixes.** The tracked `mapanare/self/mnc_all.mn` matches HEAD, last changed in `e6ada5bd`. In memory, `scripts.concat_self.concat()` generates four different hunks, with 28 lines added and 18 removed. These include changes in `8ee97c00`. The two inputs differ in executable behavior.

   | Tracked combined file | Current module | Why it matters |
   |---|---|---|
   | 10053–10059, 10077–10081 | `lower.mn:2404–2411,2428–2432` | The module reads a cached return type when lowering Ok and Err. The combined file still destructures the current function, the path implicated in a lifetime bug. |
   | 11771–11788 | `lower.mn:4122–4137` | The module builds named field pairs and emits StructInit. The combined file calls the older synthetic constructor. |
   | 21391 | `emit_llvm.mn:6257–6267` | The module exempts potentially escaping Result, Option and enum boxes from cleanup. The combined file only checks struct returns. |

   `scripts/verify_fixed_point.py:122–125` creates the fresh file in a work directory. `scripts/build_from_seed.sh:40,74` and `.github/workflows/publish.yml:842,892,926,951` operate on the checked-in file. A successful strict check on one input cannot vouch for the other. This finding concerns building from this commit. I did not examine public binaries.

2. **HIGH — The native MIR verifier can continue to emission after errors.** `mapanare/self/main.mn:463–489` returns failure inside the diagnostic loop when the index reaches the error count. For 1,000 errors or more, the loop exhausts its 1,000 iterations and control reaches emission. `mapanare/self/lower.mn:5321–5375` also bounds block traversal and checks for misplaced terminators and phi nodes to 2,000 iterations each. An invalid block beyond that limit can go unchecked. These are source-level findings. I did not build a 1,000-error executable.

3. **MEDIUM — The verifier permits inputs unsafe for a new backend to assume valid.** `mapanare/mir.py:1225–1242,1260–1331` advertises definition-before-use within dominance scope. The implementation tracks duplicate destinations in strict mode and checks label existence. In direct tests, both modes accepted a return of undefined `%ghost` and a phi fed solely from an existing block with no edge to its merge block. Relaxed redefinition is deliberate for mutable locals (`tests/llvm/test_mir_verifier.py:71–110`). Simply enabling strict mode would reject valid programs and still miss both tested cases.

4. **MEDIUM — The compiler pair has no shared, backend-independent instruction contract.** Python's `Switch` stores label pairs (`mapanare/mir.py:527–532`). The native `Switch` holds a preformatted LLVM string to avoid an earlier list lifetime failure (`mapanare/self/mir.mn:217–222`, `lower.mn:4707–4720`). Explicit native Alloca, Load and Store instructions at `mir.mn:197–199` also differ from Python's mutable-value representation. The native optimizer bypasses several passes (`mir_opt.mn:1785–1821`). Matching phase names do not establish matching behavior.

## Recommendations

1. **Before another candidate**, regenerate the combined file in a clean build, compare it with the tracked copy and fail on drift. Keep the no-Python seed path by validating the checked-in snapshot in CI before publishing it. Record the same normalized source digest in bootstrap and release manifests. Mutate a module in a disposable checkout and ensure the gate fails. Run the Result and struct-update regressions through the final packaged executable on each platform.
2. **Before accepting generated programs at scale**, cap displayed diagnostics independently of validation. Always return failure after a nonempty verifier result. Check 999, 1,000 and 1,001 errors and place a malformed block at index 2,000. Assert zero emitted IR and a nonzero command exit. Add a predecessor map, validate phi inputs against real incoming edges and check definition availability on each path. Preserve existing mutable reassignment tests.
3. **For Rust**, first define an interchange format for a few checked, pure functions. Include named parameters, exact integer width and overflow policy, source locations, effects, typed returns and structured control flow. Reject unsupported cases before emission. Run the same inputs against the original Python, the two Mapanare paths and a handwritten Rust reference. Only introduce code generation if users actually need maintainable Rust source. No part of this experiment requires replacing the bootstrap compiler.

## Post-production health assessment

Conditional for small internal trials. Hold claims about this revision's release reproducibility until seed, verification and publication use the same source and the strict check completes for the intended compiler. A fixed point establishes compiler self-consistency. It cannot detect a deterministic wrong answer repeated by both generations.

## Raw notes

Reproduced on Windows, Python 3.12.0. This command reads files without rewriting the generated snapshot. Compare decoded UTF-8 with universal newline handling. Counts are 23,676 tracked and 23,686 regenerated. The early hash difference is sufficient to stop publication for review.

```python
from hashlib import sha256
from scripts.concat_self import SELF_DIR, concat

tracked = (SELF_DIR / "mnc_all.mn").read_text(encoding="utf-8")
fresh = concat()
for source in (tracked, fresh):
    print(len(source.splitlines()), sha256(source.encode()).hexdigest())
assert tracked == fresh
```

Observed SHA-256 prefixes were `f314990840cc` and `2c9cc1a1a291`, respectively. Of 51,881 lines in 18 top-level `.mn` files under `mapanare/self`, the generated file accounts for 23,676. The remaining 17 files have 28,205 lines. Only 12 go into this concatenation (`scripts/concat_self.py:17–38`). Counting both representations would overstate the amount of native compiler code a maintainer has to port.

[Audit overview](../README.md) · [Verification record](../verification.md)
