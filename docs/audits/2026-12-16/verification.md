# Verification record

[Audit overview](README.md) · [Python and Rust experiments](experiments.md) · [Release review](reviews/05-anaconda.md)

## Scope and provenance

Reviewed on 16 December 2026. Source is `dev` at `d87e2b2627ef666ff9387be366178386f931b5bb`, with [VERSION](../../../VERSION) set to 5.54.2. The last commit is dated 11 October. A version string alone cannot identify a working binary. This audit used source inspection, tracked history, locally preserved build evidence and new WSL runs. The checkout already contained unrelated workflow edits, local compiler artifacts, logs, untracked demos and plans. The tests used unmodified project source. Neither a release tag nor a public download was audited.

**Environment.** WSL Linux x86-64 on an AMD Ryzen 9 7950X, Python 3.12.3 from `.venv`, Ubuntu Clang 18.1.3 and rustc 1.94.1. The Python bootstrap and `mapanare/self/mnc-stage1` reported 5.54.2. Scratch builds used temporary directories. The historical Windows IR probes are identified in the [LLVM review](reviews/06-rattler.md). The key LLVM and import cases were repeated under WSL.

| Input | SHA-256 |
|---|---|
| Retained `mapanare/self/mnc-stage1` | `96983d7f45d32bb742165e1beeb7b8e532e0d8b63a164ae3975128dbacbea80f` |
| Preserved `build/fixed-point-c2fybyz0/mnc-stage2` | `d17e99cf9dbc484430fac74b33e4f7ef3b4a5200bd8cf8dff8da4c00c4341598` |
| Runtime `runtime/native/libmapanare_rt.a` used for both corpus checks | `9096b2458f6da3228fa77a24437019520ab50836a5b71ae54174be1af017d1b4` |
| Tracked `mnc_all.mn` as normalized UTF-8 text | `f314990840ccb586d7b22f99727c8efa4150b0f5444fe40ad7c00c8ca39afae8` |
| Fresh `scripts.concat_self.concat()` | `2c9cc1a1a2919aa1568da6aea1b2dfeaf0794f0c131288d75f05ce8b69441701` |
| Measured `libkernel.so` | `39f95c2f89d27c76cac1113370760bdeb654f5fa20a26ba9985873726b140742` |
| Measured `libdirect.so` | `4806b8ae9bf1eb6e5f5fd28143e47aeae1d4cb4fa90abe50bf6a61750a3f768d` |

The earlier compiler hash was checked against its successful local manifest before use. That historical manifest records a different runtime (`be8506f00f92…`) and source (`a79a01a72ccc…`). The current retained executable's precise source and build flags were not re-established. Treat the two as **binary comparisons**. No compiler was installed or replaced.

## New executable evidence

| Check | Observed | Interpretation |
|---|---|---|
| Three original [Python examples](../../../examples/python_to_native) through Python `build` | Collatz `3732423` and `596`, numerical estimate `7854278`, prime count `148933`. All three outputs matched their stored text. | These exact programs worked. No historical speed claim was revalidated. |
| Prime counter, translated unchanged and called via shared object | 504 comparisons with Python and 7 Rust checks passed, including 2,000,000 → 148,933. | The most direct evidence for this migration path. |
| Synthetic score and batch | All 10,201 signed pairs and 8 batches agreed between Python, the generated library and handwritten Rust. A Rust caller separately checked the Mapanare exports. | Results and two timing runs in [experiments](experiments.md). |
| Native `compile` on prime counter | With `.venv/bin` on PATH, compile and run succeeded from the repo root. A temporary folder outside the repo gave a link failure. | Resolving both the importer and runtime matters. The clean SDK path remains untested. |
| Signed arithmetic, assertion, try/except | Wrong results on bootstrap C and LLVM. Some signed results changed between `-O0` and `-O2`. | Require rejection or exact Python behavior. |
| Bundle creation with no Clang | Restricted PATH to the venv for this invocation. Exit 0, warning, Python and LLVM files, no shared object. | Check artifact existence and import. |
| Export and type checks | Adding `import math_lib` removed the unqualified `inc` definition from emitted LLVM while the binding list retained it. Explicit `pub` restored it. `List<Int>` became `None` in the generated wrapper. | Inspect emitted signatures without attempting a malformed call. |
| Input preservation | Two fresh temporary `.py` files initially containing `print(101)`. Without an output argument, Python `emit-llvm` and `emit-c` each exited 0 and replaced the input with output. | **Data-loss risk. Always use a distinct output path.** Source at [cli.py](../../../mapanare/cli.py) lines 1385–1387 and 1533–1535. |
| [Signal counter](../../../examples/signals/counter.mn) | Expected `0 0 1 2 5 10 10 20`. Python `run` and explicit bootstrap LLVM at both levels produced `0 0 1 0 5 0 10 0`. The retained native compiler reported three `Signal.value` errors with status 0. Clang rejected a pointer used as an integer. | The source value advances while the derived value stays zero on the bootstrap path. Require this entire example to pass before promising reactivity. |
| Variant collision 103 | Python C and LLVM printed `net=1 exit=10 net2=2 exit2=20`. The retained native compiler rejected the declared enum type. | Reproduction of a recorded boundary on this artifact. |
| Loop continuation 104 | Bootstrap LLVM at both levels matched `3 305 8 2 2`. Bootstrap C failed to compile. Native output assembled but the executable built by Clang at `-O2` hit SIGSEGV. | A valid LLVM module is insufficient. The historical log reports a timeout for a different setup. |

## New native corpus checks

The corpus contains 104 `.mn` sources. For each, run the compiler in a separate process, reject nonzero exit or empty output, and validate with `llvm-as`. For the nine filenames in [the strict verifier](../../../scripts/verify_fixed_point.py), compile the resulting LLVM with Clang `-O2`, link the same runtime, require process success and compare trimmed output to the tracked expected text. The audit continued after failures to collect the complete list. Its emission limit was 12 seconds per file. No timeout accounted for a reported failure.

| Compiler | Emitted nonempty IR with success | LLVM accepted | Matched expected output | Other selected outcomes |
|---|---:|---:|---:|---|
| Retained stage 1 | 93/104 | 92/104 | 5/9 | 26 and 31 failed emission, 29 failed assembly, 104 failed execution |
| Earlier preserved stage 2 | 104/104 | 104/104 | 9/9 | None in this sample |

Failures on the retained compiler break down as follows. These are symptoms, not a count of independent root causes.

| Phase | Fixtures | Observation |
|---|---|---|
| Emission | 22, 31, 45, 69, 70, 71 | Allocation requests of implausible size. 31 also printed missing-struct errors. |
| Emission | 26, 103 | Type errors |
| Emission | 27, 28, 41 | Compiler reported SIGSEGV |
| Assembly | 29 | Attempt to allocate an unsized type |
| Execution | 104 | SIGSEGV after successful assembly and link |

The [9 October milestone](../../roadmap/RELIABILITY_ROADMAP.md) and the [10 October ownership report](../../roadmap/memory-ownership/WORK_LOG.md) describe different checkpoints. The former records a strict success. The latter records a blocked run plus 270 successful integration cases for the supported ownership subset, 144 supporting tests and 225 runtime tests. Its broader integration result was 686 passed, 16 failed, seven skipped and five expected failures. Those figures are historical. They are separate from the new results above.

### Can the earlier compiler reproduce the current compiler?

I used the preserved executable to emit LLVM for both a fresh concatenation of today's modules and a copy of the tracked snapshot. Both invocations returned success. Both outputs failed `llvm-as` inside `resolve_case_tag_value`. The emitted instruction loaded `%vnames_val69` as `i64` and immediately used it as a list-shaped aggregate `{ptr, i64, i64, i64, i64}`. The fresh output failed at line 133746, the tracked output at 133785. The first source location to inspect is [lower.mn](../../../mapanare/self/lower.mn) near 4686–4707, especially the payload of `find_enum_variants`. This identifies a symptom. The incorrect type may originate in an earlier compiler stage.

The mismatch between tracked and fresh source is a separate release problem. **Regenerating the file alone did not remove this failure.** A next-generation binary could not be built from that output. The audit therefore establishes neither a new strict fixed point nor failure of every fresh optimized bootstrap build.

### Reproduce the corpus check

Offline instructions for an existing source checkout with the runtime archive and compiler built. These scripts use temporary outputs and avoid overwriting the preserved candidate. The second compiler is a local historical artifact and may be absent from other clones. To compare it, substitute the exact executable in the subprocess call after checking its hash. The full release verifier also regenerates the runtime and compiles the compiler itself.

```bash
ulimit -c 0; ulimit -s 65536
.venv/bin/python -u - <<'PY'
import pathlib as p, subprocess as s, shutil, tempfile, collections
from scripts.verify_fixed_point import EXECUTABLE_GOLDENS
assembler=shutil.which("llvm-as") or shutil.which("llvm-as-18")
assert assembler
print(assembler)
d=p.Path(tempfile.mkdtemp())
print(d)
counts=collections.Counter()
for f in sorted(p.Path("tests/golden").glob("*.mn")):
    stage="emit"
    try:
        with (d/'file.ll').open('wb') as out:
            s.run(['mapanare/self/mnc-stage1','emit-llvm',f],stdout=out,stderr=s.PIPE,check=True,timeout=12)
        stage='assemble'
        if not (d/'file.ll').stat().st_size:
            counts['empty']+=1;print(f.name,'empty');continue
        s.run([assembler,d/'file.ll','-o','/dev/null'],capture_output=True,check=True,timeout=10)
        counts['assembled']+=1
        if f.stem not in EXECUTABLE_GOLDENS:continue
        stage='link'
        s.run(['clang','-O2',d/'file.ll','runtime/native/libmapanare_rt.a','-lm','-lpthread','-ldl','-o',d/'app'],capture_output=True,check=True,timeout=15)
        stage='execute'
        data=s.run([d/'app'],capture_output=True,check=True,timeout=30).stdout
        expected=p.Path('tests/integration/expected',f.stem+'.expected').read_bytes()
        if data.strip()!=expected.strip():
            print(f.name,'mismatch'); counts['mismatch']+=1
        else: counts['matched']+=1
    except (s.CalledProcessError,s.TimeoutExpired) as e:
        counts[stage+' failures']+=1
        print(f.name,stage,getattr(e,'returncode','timeout'),repr((e.stderr or b'')[:110]))
print(counts)
PY
```

To isolate the self-compilation check, run from the root of the same checkout. Compare the diagnostics from the two outputs separately.

```bash
ulimit -c 0
ulimit -s 65536
d=$(mktemp -d)
old=build/fixed-point-c2fybyz0/mnc-stage2
test -x "$old" || exit 1
.venv/bin/python scripts/concat_self.py "$d/mnc_all.mn"
for src in "$d/mnc_all.mn" mapanare/self/mnc_all.mn; do
    sha256sum "$src"
    timeout 160 "$old" emit-llvm "$src" > "$d/next.ll" &&
        test -s "$d/next.ll" && llvm-as "$d/next.ll" -o /dev/null
    echo "validation status $?"
done
```

## Test collection and focused runs

| Run | Result |
|---|---|
| Ordinary `pytest --co` in this WSL environment | Segmentation fault while the installed PyYAML native extension loaded from `tests/targets/test_release_matrix.py`. Increasing the stack did not resolve it. |
| Collection with the extension disabled for that Python process | 9,806 cases collected. This measures discovery only. |
| Ordinary `tests/python_compat tests/bind tests/ffi tests/self_hosted_transpiler/test_python.py` | 89 passed, 1 skipped |
| Same selection plus `tests/transpiler` and `tests/targets/test_release_matrix.py`, pure Python YAML | 123 passed, 1 skipped. This **includes** the previous selection. The skip is the returned structure with a string field. |
| `tests/bootstrap/test_fixed_point_validation.py tests/llvm/test_argument_borrow_proof.py tests/stdlib/test_http_router.py tests/stdlib/test_ai_ask.py` | 34 passed, 1 skipped. The optional live API test had no key. |
| `scripts/check_struct_registry.py` and `scripts/check_silent_skips.py tests/` | Both clean. Registry compared 23 entries in each direction against 81 source structures. |
| `scripts/check_doc_freshness.py` | Exit 1. Seven references to 103 against 104 available golden files. |

The two non-overlapping focused selections total 157 passes and two skips. The optional live service was never contacted. I did not run all 9,806 tests, the full sanitizer matrix, downloaded SDKs, a clean rebuild of every backend or hosted CI. To reproduce the collection workaround, leave the installed environment intact and use a per-process import override.

```bash
.venv/bin/python - <<'PY'
import sys
sys.modules["yaml._yaml"] = None
import pytest
raise SystemExit(pytest.main(["--co", "-q", "-p", "no:cacheprovider", "tests/"]))
PY
```

## Evidence boundaries

GitNexus queried the binding flow and linked `cmd_bind` to `generate_bindings` and `_compile_to_llvm_ir`. The available snapshot was 21 commits behind HEAD with 29 changed paths. Native `run_compile` was missing. A fresh local Graphify code extraction reported 34,415 nodes and 73,094 edges, reproduced the binding-spec call chain, and contained zero `.mn` nodes. I checked native sources, tests, build scripts, work logs and executable results directly. Graph absence gives no assurance about native behavior.

GitNexus compared the existing branch with local `main` and reported critical risk across 136 files, 567 indexed symbols and 105 affected execution flows. The reported examples include LLVM emission, map-key handling and allocation. The working-tree check identified nine pre-existing tracked workflow files, zero affected processes and low risk. These are different comparisons on a stale index. The new, untracked audit documents were checked separately. No existing implementation symbol was changed.

The review examined the named paths and representative workloads. It did not measure market share, active installations, paying customers, production uptime or platform demand. The recommendations in the roadmap are proposals with explicit tests.
