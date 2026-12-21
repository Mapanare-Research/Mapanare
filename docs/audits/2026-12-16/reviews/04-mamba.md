# Mamba — C runtime and performance review of Mapanare 5.54.2

**Reviewer** Mamba

**Personality** I count accepted requests, completed replies, released buffers and time spent waiting.

**Previous version reviewed** [5.47.5](../../../../.reviews/v5.47.5/README.md)

**Verdict** NEEDS WORK for sustained agent traffic

**Confidence** 9/10 for static findings and recorded results. Failure frequency under load is unmeasured.

**Files reviewed** `runtime/native/mapanare_runtime.{c,h}`, `mapanare/{emit_llvm_text.py,self/lower.mn,self/emit_llvm.mn}`, `tests/{runtime/test_agent_destroy_drain.c,runtime/tsan/inbox_stress.c,runtime/test_as6_supervision_smoke.c,llvm/test_agent_codegen.py,self_hosted/test_emit_llvm_mir_mn.py}`, `benchmarks/{cross_language/run_benchmarks.py,optimizer/string_concat.mn,optimizer/string_concat.rs,optimizer/string_concat.py,performance/2026-10-06-string-builder.json}`.

## Executive summary

A C worker can run a callback and exchange messages through bounded queues. There is a substantial gap between this capability and a Mapanare program delivering a correct reply for every accepted request. The two compilers emit different agent calls, and the bootstrap caller and C worker disagree about message ownership.

Keep agent traffic outside the first Python migration. Measure the same pure function from Python through each candidate implementation, including data conversion and error handling. Replacing the worker in Rust would still leave the two compiler paths to reconcile.

## Progress since last review

The [previous review](../../../../.reviews/v5.47.5/viper/findings.md) recorded growth in runtime structs and suggested new baselines. The October compiler measurements now provide raw samples, compiler hashes and workload checksums for one specific optimization. The [prior ledger](../../../../.reviews/v5.47.5/V5_TO_V6_CARRY.md) left supervision orchestration and latency testing open. The worker's exit callback is visible at `runtime/native/mapanare_runtime.c:610–634`, and `tests/runtime/test_as6_supervision_smoke.c:28–106` checks the failure reason directly in C. This establishes a useful test target for the language path.

## Strengths

* Senders serialize inbox pushes, and the C API returns a full-queue status. The worker joins before its rings are drained during normal destruction. See `runtime/native/mapanare_runtime.c:729–753,806–842`.
* Independent tests exercise multiple producers and queued heap payload destruction. `tests/runtime/tsan/inbox_stress.c:49–65` retries full sends and generates no replies. `tests/runtime/test_agent_destroy_drain.c:59–77` counts destructor calls. Combining those checks with a slow reply consumer would expose a more realistic lifecycle.
* The benchmark runner compares an expected line for every valid run and rejects incomplete sets in `benchmarks/cross_language/run_benchmarks.py:185–197`. This gives a useful starting point for a stricter differential harness.

## Issues found

1. **HIGH · M1. Native emission loses the agent payload.** `mapanare/self/lower.mn:3394–3434` carries the agent type, arguments, channel and sent value into MIR. `mapanare/self/emit_llvm.mn:6505–6517` emits null spawn arguments, and passes nulls for the channel and sent value to `__mn_agent_send`. I found declarations at lines 1463–1465 and no corresponding definitions in the tracked native C files. The runtime interface at `runtime/native/mapanare_runtime.h:299–306` instead names `mapanare_agent_*`. A source-name check at `tests/self_hosted/test_emit_llvm_mir_mn.py:257–275` cannot prove a link or message delivery. Use one tested ABI, pass actual payloads, and give a compile-time diagnostic for unsupported cases. Require a linked, executed doubler under both compilers with distinct inputs and a bounded timeout.
2. **HIGH · M2. The bootstrap sender queues a stack address.** `mapanare/emit_llvm_text.py:1524–1528,6646–6653` uses a function-entry stack slot for each send site. The ring stores the pointer without copying at `runtime/native/mapanare_runtime.c:318–327`. Successive iterations can overwrite the same location before the worker reads it, and a pending message can outlive the sender. The default destructor is `free` at lines 700–705 and applies to queued leftovers at lines 826–832. On the reply side, the emitter allocates a buffer at lines 7124–7149 and loads the response without freeing it at lines 6655–6669. Define a message envelope with an owned copy or explicit transfer, one matching destructor and a documented release point for each outcome. Start with scalar messages. Test delayed consumption, sender return, cancellation, drain and repeated replies with instrumentation.
3. **HIGH · M3. A full outbox can lose a reply.** `runtime/native/mapanare_runtime.c:637–641` ignores the ring's failure status and signals readiness anyway. The bootstrap code at `mapanare/emit_llvm_text.py:6643–6668` also ignores spawn, send and blocking-receive status, then reads the output slot. The receiver at `runtime/native/mapanare_runtime.c:858–873` can return an error without a value. Specify a bounded retry or explicit failure for full queues, wake waiting callers on terminal failure, and branch on status before reading output. Test a tiny queue with a slow consumer and a failing handler. Every accepted request must produce one reply or an observable terminal error.
4. **MEDIUM · M4. The timing harness cannot settle the choice of migration path.** `benchmarks/cross_language/run_benchmarks.py:498–531` enables allocation tracing during Python timing. The Rust string example at `benchmarks/optimizer/string_concat.rs:11–15` reports elapsed wall time again as CPU time. The runner at lines 286–319 accepts this value and substitutes wall time when CPU time is absent. Report unavailable metrics as missing. Run memory profiling separately from timing, capture the actual interpreter version, and require internal timing or clearly label an external fallback. Time the Python-facing call too.

## Recommendations

1. Make a single end-to-end agent example a release gate. Compile, link, send sequence numbers, verify exact responses, stop and destroy. Run once for a single message, then for a burst exceeding the queue capacity. Track accepted, rejected, replied, failed and still-pending counts. Require zero pending work after shutdown and balance allocations and releases.
2. Profile agent count separately from work per agent. `runtime/native/mapanare_runtime.c:710–726` ensures a global pool exists and then creates a thread per spawned agent. Sweep concurrency, measure resident memory, thread count, throughput, tail latency and restart time, and set limits for the intended deployment. Decide whether scheduler redesign is justified from those data.
3. If Rust is desirable, start with a synchronous, stateless numerical routine behind a C-compatible signature. Keep allocation and deallocation in the same implementation. Compare it with the existing C or Mapanare implementation and the original Python function using identical inputs. Change the runtime only for a demonstrated benefit after M1–M3 have executable contracts.

## Post-production health assessment

Conditional for short numerical work. The worker and its tests are assets, while the language-to-runtime path blocks a reliable agent service claim. A package that distributes the same runtime through a different host language would inherit those gaps.

## Raw notes

The [recorded 15-run comparison](../../../../benchmarks/performance/2026-10-06-string-builder.json) used two Mapanare compilers on WSL2 with Clang 18.1.3. These are saved medians from lines 115–635 and 741–1261, not fresh measurements.

| Workload | Earlier median, ms | Later median, ms |
|---|---:|---:|
| Fibonacci | 20.276 | 19.421 |
| Quicksort | 0.771 | 0.785 |
| Struct allocation | 0.023 | 0.020 |
| Enum match | 0.186 | 0.173 |
| Prime counting | 2.147 | 2.135 |
| String append | 5.361 | 0.082 |

The roughly 65-fold improvement applies to the 10,000-append loop. Quicksort moved slightly in the other direction. The string test checks length, so equal-length wrong content would pass. Include a content checksum and varying chunk lengths in future runs. None of these six rows measures Python invocation overhead, agent throughput or a Rust port.

[Audit overview](../README.md) · [Verification record](../verification.md)
