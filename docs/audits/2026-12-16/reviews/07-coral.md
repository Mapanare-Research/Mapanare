# Coral — Language design and ecosystem review of Mapanare 5.54.2

**Reviewer** Coral

**Personality** A language designer who expects each promise in the specification to have an executable example.

**Previous Version Reviewed** [5.47.5](../../../../.reviews/v5.47.5/coral/findings.md)

**Verdict** NEEDS WORK for production use of the advertised native primitives and package distribution

**Confidence** 9/10 for the source discrepancies, lower for how often real users encounter them

**Files Reviewed** Principal sources include `mapanare/{semantic,lower,emit_llvm_text}.py`, `mapanare/self/{parser,lower,emit_llvm}.mn`, `runtime/native/{mapanare_runtime,mapanare_core}.c`, `stdlib/ai/{ask,llm}.mn`, `stdlib/agent/{supervisor,supervision}.mn`, `stdlib/pkg.py`, `tests/stdlib/test_ai_ask.py` and `stdlib/ai/tests/test_ask_schema_shapes.mn`. Supporting specifications and fixtures are cited below.

## Executive Summary

Mapanare's strongest language idea is to make the expected shape of data, the work a component performs and its failure modes visible in the program. A useful product test would be a small worker that accepts a typed request, transforms it, validates the result and returns an explicit error for invalid data. Python can own the surrounding application. Rust can supply a specialized function behind a small shared interface. Neither should have to understand the compiler's internal object layout.

Three parts of that demonstration need attention. The self-hosted compiler has paths that discard information about agents, signals and streams. The AI adapter still leaves the caller responsible for validating the returned data. Installing dependencies can diverge from the lockfile. Each issue has a small, observable test that could change the assessment.

## Progress Since Last Review

* **Improved.** The earlier Cl.2 plan proposed replacing flat network return values with typed results. `stdlib/agent/supervision.mn:45–53` now describes the Result-based API and its dependencies. `docs/roadmap/compiler-correctness/WORK_LOG.md:70–89` records native generic specialization, including schema generation. The concrete code is at `mapanare/self/lower.mn:1918–1965`. Re-evaluate the earlier generic limitation using today's compiler.
* **Still open.** The prior Co.2 cookbook index is absent. There are nine topic files in `docs/stdlib/`. The three translations no longer agree on which native suite they describe. At line 118 the Spanish and Portuguese editions cite 103 examples at 5.47.0 and the Chinese edition cites 96 at 5.27.0. `git diff v5.47.5 HEAD` shows only badge edits in those files. Generate this status from the same verified manifest for all languages.
* **Deferred.** The previous proposal to promote cross-machine supervision in the manifesto should wait for a restart and recovery test. `stdlib/agent/supervisor.mn:6–30` computes restart decisions. `stdlib/agent/supervision.mn:23–43` describes the manual heartbeat and routing responsibilities. `stdlib/agent/tests/test_dist_supervision.mn:72–86` explicitly simulates an incoming event.

## Strengths

1. The Python bootstrap checks the type of a message against a resolved input port at `mapanare/semantic.py:1637–1674`. Keeping this guarantee through native code generation would make changing a worker interface less error-prone.
2. Tensor semantics have useful executable examples. `tests/golden/97_tensor_view_aliasing.mn:17–32` and `tests/golden/99_tensor_reshape_aliased.mn:18–44` demonstrate shared writes. `tests/golden/98_tensor_stepped_slice.mn:50–55` checks that a stepped slice is independent. These tests are a good model for other primitives. The tensor guide at `docs/stdlib/tensor.md:287–315` identifies gaps in static alias checking and non-contiguous layouts. Copy data at a language boundary until a borrowing protocol covers those cases.
3. `docs/STABILITY.md:44–52` reserves freedom to change the C runtime, LLVM and MIR representations. That gives the project room to introduce a separate versioned public interface without committing to today's memory layout.

## Issues Found

1. **[HIGH] Agent messages lose their meaning on a self-hosted path.** `docs/SPEC.md:2654–2695` describes typed channels, delivery, blocking reads and backpressure. `mapanare/self/lower.mn:3406–3437` preserves type, channel and message in the intermediate instructions. `mapanare/self/emit_llvm.mn:1889–1891,6505–6517` then emits a spawn with two null operands, a send with null channel and payload, and a sync with a null channel. The names declared at lines 1462–1465 also differ from the API used by the Python emitter at `mapanare/emit_llvm_text.py:6643–6659`. In that emitter the send status is unused even though `runtime/native/mapanare_runtime.c:729–752` returns the queue result. Establish a single handler and message contract including payload ownership, queue-full behavior and shutdown. Reject an unsupported send at compile time until the target can deliver it.
2. **[HIGH] Native signal construction disagrees with the runtime.** `mapanare/self/parser.mn:2290–2304` parses a computed block but replaces its expression with `NoneLit`. `mapanare/self/lower.mn:4199–4203` produces `SignalInit`. `mapanare/self/emit_llvm.mn:1467–1470,6523–6533` declares and calls a one-argument constructor with null and passes null as the new value on update. The C constructor uses both an initial value and byte size for allocation and copying at `runtime/native/mapanare_core.c:3286–3292`. The setter compares the value bytes at lines 3347–3351. Do not execute incompatible calls. Preserve the computed expression, share runtime declarations between emitters and require the example at `docs/SPEC.md:2723–2736` to print 10 after updating the input to 5.
3. **[HIGH] Native stream behavior has no supporting implementation in the reviewed instruction handler.** `docs/SPEC.md:2805–2854` lists fourteen operators plus lazy evaluation, fusion and backpressure. `mapanare/lower.py:194–200` maps six stream operators. The self-hosted dispatcher at `mapanare/self/emit_llvm.mn:1895,6539–6544` emits a pointer cast, ignoring the operation and its arguments. This is a finding about that handler. A source expression may also fail before it reaches the handler. Implement one complete finite pipeline first. Require a diagnostic for each unimplemented operation.
4. **[HIGH] The structured-output promise exceeds the validation performed.** `docs/manifesto.md:47` describes provider constraints and an automatically decoded value. `stdlib/ai/ask.mn:147–163` returns `Result<String, AskError>`. `stdlib/ai/llm.mn:1947–1997` puts the schema in a prompt and extracts text between braces. Even `{bad}` has both delimiters. `docs/stdlib/ai.md:13–17` correctly instructs callers to decode separately. Both schema generators (`mapanare/lower.py:2711–2737`, `mapanare/self/lower.mn:1943–1962`) use a string fallback for unhandled types and omit array item types. `stdlib/ai/tests/test_ask_schema_shapes.mn:53–68` checks only a sibling field or a key for nested and map cases. The live test at `tests/stdlib/test_ai_ask.py:192–214` prints the success marker after either result and asserts only that marker. Require a decoded value satisfying the requested fields or a typed error. Test deterministic responses offline and assert the expected field values in any optional live test.
5. **[HIGH] Installation can change the source of a dependency after a failed integrity check.** `docs/SPEC.md:3952–3966` specifies lockfile reuse, checksum failure and atomic replacement. `mapanare/cli.py:819–856` calls `stdlib/pkg.py:393–445`. That path resolves from the manifest, catches registry `PackageError` broadly and can try Git even after a checksum mismatch at lines 786–792. Lines 459–499 use a branch for Git, and lines 524–530 consult the existing lock when updating it. Lines 799–808 discard the previous directory before extraction completes. A build cannot assume source or version identity. Require explicit source selection, honor the lock on ordinary installs, stop on an integrity error and stage each update before replacement. Use local fixtures for a second available release, checksum mismatch and interrupted extraction. Verify no fallback and an unchanged installed package and lock on failure.
6. **[HIGH] C interoperability documentation can lead a Rust caller to choose the wrong types.** `docs/SPEC.md:3144–3154` lists `String` as `const char*` and `Bool` as `int32_t`. The general extern declaration path at `mapanare/emit_llvm_text.py:955–958` uses the type mapping at lines 83–90 and 1093–1105, which yields a pointer-length aggregate and an LLVM one-bit boolean. The Python wrapper at `mapanare/bind.py:135–139,232–247` uses its own string structure and `c_bool`. Separate incoming extern calls from exported library functions in the specification. Start with signed 64-bit integers and double precision values. Generate C declarations and test both directions on each supported platform before expanding the interface.

## Recommendations

Turn the project headline into a small acceptance suite. Compile source files through each supported driver, link them against the packaged runtime and compare results at the supported optimization levels. A documented refusal is useful while building the feature. Count that case as unsupported until it executes correctly.

| Promise | Smallest meaningful test | Failure case |
|---|---|---|
| Typed agent | Send 21 and 7 to a doubler and receive 42 and 14 in order | Reject a string, observe a full queue, bound shutdown time |
| Reactive signal | A derived value updates twice after two writes | Reject assignment to a computed signal |
| Lazy stream | Filter even values from 1 through 6, double them, take two and collect 4 and 8 | Empty input and zero take. Check invocation count |
| Tensor ownership | Existing view, reshape and copy examples execute with expected writes | Parent released first and invalid shape |
| Typed AI result | Decode a local fixture with a nested object and a typed list | Reject malformed JSON, wrong member types and missing required fields |
| Repeatable package | Two clean installs yield the same locked revision and bytes | Checksum failure preserves the prior installation |

## Post-Production Health Assessment

Conditional for experimental work. The immediate product priority is correctness of the three native primitive paths. A Python-to-Rust translator would add a new route through code whose behavior still differs between compilers. A small shared scalar boundary lets users try useful kernels while Mapanare strengthens its own semantics. Revisit automatic migration after a clean installation can reproduce the matrix above.

## Raw Notes

Source assessment at `d87e2b26`. `tests/llvm/test_agent_codegen.py:9–45` constructs an AST. `tests/llvm/test_signal_codegen.py:14–58` and `tests/llvm/test_stream_codegen.py:16–64` construct MIR. They exercise useful components while bypassing the self-hosted source path. `tests/stdlib/test_ai_ask.py:66–78,104–115` concatenates sources and uses the Python compiler. Run ordinary imports through the installed native compiler as a separate release check. No live provider or public registry was contacted for this review.

[Audit overview](../README.md) · [Verification record](../verification.md)
