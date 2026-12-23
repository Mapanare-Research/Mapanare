# Viper — Rust and memory safety review of Mapanare 5.54.2

**Reviewer** Viper

**Personality** I want to know who releases the last reference, including on an error path.

**Previous version reviewed** [5.47.5](../../../../.reviews/v5.47.5/V5_TO_V6_CARRY.md)

**Verdict** NEEDS WORK for general Python and Rust interoperation

**Confidence** 9/10 for the code paths below. No cross-platform execution claimed.

**Files reviewed** `mapanare/{ast_nodes.py,parser.py,bind.py,cli.py,abi.py,borrow.py,emit_llvm_text.py,self/emit_llvm.mn}`, `runtime/native/mapanare_core.{c,h}`, `tests/{bind/test_python_binding.py,integration/test_result_struct_ownership.py,llvm/test_argument_borrow_proof.py}`, `examples/bind/math_lib.mn`.

## Executive summary

The first practical integration is one function with fixed-width numbers, bounded inputs, and no references retained after return. A Python caller can keep its original implementation as an oracle. A Rust consumer should start with a narrow C-compatible interface, check each signature, and wrap the validated calls in a safe Rust API.

Generating Rust syntax would leave the hard decisions unresolved. The caller needs unambiguous type widths, error handling, allocator identity, and a precise lifetime for every pointer. Today a generic argument can disappear during binding generation and returned text has an incomplete cleanup story.

## Progress since last review

The [previous ledger](../../../../.reviews/v5.47.5/V5_TO_V6_CARRY.md) left multi-level alias analysis open. The [October work log](../../../roadmap/memory-ownership/WORK_LOG.md) records a narrower success, including a fix for a crash returning a struct inside a result. The same log at lines 27–36 and 55–58 explicitly limits that success. The prior panel reviewed a different scope, so its score cannot certify today's Python interface.

## Strengths

* The integer and double examples exercise generated wrappers and a real shared library in `tests/bind/test_python_binding.py:175–200`. Preserving these tests gives a future Rust harness a reference.
* The two compilers inspect function bodies when deciding how to handle arguments. External bodies and asynchronous calls do not qualify in `mapanare/borrow.py:121–129` and `mapanare/self/emit_llvm.mn:142–159`.
* The runtime carries explicit heap ownership information for strings. `runtime/native/mapanare_core.h:57–61,170–180` describes the bit layout and the separate arguments used to release storage. This is enough to design an adapter without exposing that layout to users.

## Issues found

1. **HIGH · V1. Unsupported signatures can become void.** `mapanare/parser.py:529–537` constructs `GenericType`, a sibling of `NamedType` in `ast_nodes.py:51–65`. The extractor in `bind.py:90–111` maps every non-named type to `Void`. Lines 150–159, 324–331 and 351–357 then allow a discarded return or a `None` argument descriptor. The negative tests at `tests/bind/test_python_binding.py:322–336` bypass extraction by passing the string `"List<Int>"` directly to an annotation helper. Preserve the original AST until validation. Accept void explicitly only where legal. Reject unhandled parameters, results and nested fields with locations before writing any wrapper. Verify with source-level list, option, result and callback fixtures.
2. **HIGH · V2. Returned text lacks a complete ownership contract.** The example `greet` concatenates strings. `runtime/native/mapanare_core.c:487–506` allocates the result, and the emitter skips freeing storage that aliases a return at `mapanare/emit_llvm_text.py:2286–2319`. The wrapper at `mapanare/bind.py:249–269,343–353` decodes the bytes without a matching release. It also constructs input buffers inline, which provides no explicit lifetime through decoding an aliased return. The separate string-bearing struct test is skipped at `tests/bind/test_python_binding.py:271–284`. Its historical failure warrants a rerun before claiming that case works today. Define copy-out semantics, keep input buffers alive through conversion, and release transferred buffers once in a cleanup block, including on decode failure. Only the producing runtime should free them. Verify constant, echoed, concatenated, empty and Unicode results under repeated calls and forced Python garbage collection.
3. **HIGH · V3. Error-heavy workers can accumulate unreleased payloads.** `tests/integration/test_result_struct_ownership.py:129–136` forces `detect_leaks=0`, despite the module docstring. The work log reports 78–113 bytes in the tested programs when only an error tag is inspected. This figure is historical, not a per-call estimate. Track active variant ownership through matching and release unconsumed payloads on every exit. Restore leak detection and test both consuming and ignoring the payload, including loops and early returns.
4. **MEDIUM · V4. The compiler's borrow flag is too weak to derive a Rust shared reference.** `mapanare/borrow.py:61–68` and `mapanare/self/emit_llvm.mn:89–93` permit indexed string writes. `tests/llvm/test_argument_borrow_proof.py:32–39` explains the caller's cleanup obligation. A caller retaining ownership says nothing about exclusive access. Keep the cleanup behavior and classify mutation and escape separately. Require both compilers to agree on fixtures for read-only access, mutation, captures and returned views before emitting any borrowed Rust API.

## Recommendations

1. Start with a checked allowlist of signed 64-bit integers and doubles. Document overflow and reject out-of-range Python inputs before foreign conversion. Compare exact integers and a declared floating-point tolerance. Keep data structures, direct pointers and callbacks outside the pilot.
2. For batched data, design an explicit adapter with an input length, output capacity, written length and status. The caller owns all buffers for the duration of a synchronous call. Require explicit bounds, alias rules, no retained pointers and no language-level exception or panic escaping the boundary. Test short buffers and empty inputs and compare layout and calling conventions per target. `mapanare/abi.py:51–65` already branches by target.
3. Add an allocator-count gate around repeated calls, with the runtime itself instrumented. Exercise both compiler paths. The bootstrap branch at `tests/integration/test_result_struct_ownership.py:97` fixes MIR optimization at O2, so varying Clang flags alone cannot establish MIR-level parity.

## Post-production health assessment

Conditional for a small numeric experiment. A public general-purpose Python bridge or automatic safe Rust wrapper should wait for V1–V4. A team needing native Rust source as its final deliverable should directly implement the kernel in Rust and use Mapanare only if it supplies a separately valuable workflow.

## Raw notes

Reproduction for V1, run from a Python environment containing the checkout. Inspect the generated source without invoking an invalid foreign call.

```python
from mapanare.bind import generate_bindings
source = "fn ids(xs: List<Int>) -> List<Int>:\n    return xs\n"
print(generate_bindings(source, "python"))
```

The acceptance test should expect a targeted diagnostic before generation until the list ABI is specified. None of these findings requires replacing the Python bootstrap compiler.

[Audit overview](../README.md) · [Verification record](../verification.md)
