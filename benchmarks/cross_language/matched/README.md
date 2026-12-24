# Mapanare on matched Rattle, Rust and C workloads

This is a local reproduction of the five application kernels in
[Arjay McCandless's comparison](https://github.com/arjaythedev/rattle-rust-c-benchmarks/tree/89620a4caf077aabd7fe805491d1100e516b73e4).
It adds a Mapanare implementation and compares both Mapanare compilers.
The reference project supplies the C and Rust sources, seeded data generator,
Python oracles and recorded hashes. See its [methodology](https://github.com/arjaythedev/rattle-rust-c-benchmarks/blob/89620a4caf077aabd7fe805491d1100e516b73e4/METHODOLOGY.md).

## Mapanare 5.62.0

Open the [interactive report](results/5.62.0/report.html) locally to
compare trials and see paired wins. Download the raw rows for
[the main run](results/5.62.0/all.csv), [sorting](results/5.62.0/sort.csv),
[compiler emission](results/5.62.0/emit.csv), [runtime options](results/5.62.0/tuned.csv),
[packed storage](results/5.62.0/packed.csv), [paired builds](results/5.62.0/dev.csv),
[prepared images](results/5.62.0/reserved.csv) and [repeat builds](results/5.62.0/repeat.csv). The
[earlier results](results/) include 5.56.0 through 5.61.0.

Medians in milliseconds over eight trials per build, pinned to logical CPU 8
on an AMD Ryzen 9 7950X running Ubuntu 24.04 under WSL2. Lower is faster.
All 864 application outputs in the comparison runs matched the reference.
The additional 256 paired application runs also matched. Other measurements
cover 176 development builds, 176 compiler-only runs and 320 filter calls.

| Median ms | Mapanare | Rust | Rattle |
| --- | ---: | ---: | ---: |
| Sum 2,097,152 CSV rows | 16.64 | 18.67 | 16.53 |
| Sort 1,048,576 random IDs | 14.14 | 13.51 | 76.44 |
| Search 4,096 keys (packed) | 6.02 | 20.45 | 20.96 |
| Search 16,777,216 keys (packed) | 101.34 | 368.53 | 365.85 |
| Blur a 4K image (prepared) | 1.12 | 1.34 | 1.34 |
| Histogram, uniform bytes | 16.69 | 25.02 | 17.23 |
| Histogram, 93.75% zeros expected | 29.55 | 81.85 | 84.52 |
| Development build | 132.36 | 129.88 | 30.81 |

Each task has one Mapanare median, always from the self-hosted compiler.
The search and image rows use the packed library. All languages prepare
image output before starting the timer in this table. The allocating
filter is measured separately below. The sort row uses
`sort_ints`, Rust's `sort_unstable` and Rattle's original merge sort.
The other rows use the original loops. These are implementation choices,
so the tables below also show the unchanged algorithms and both compilers.

In the table above, Mapanare was faster than both Rust and Rattle on
five of eight rows. On the eight original runtime cases below, the
self-hosted build led on six and the bootstrap build on seven. The
self-hosted CSV median was 0.11 ms behind Rattle with four paired wins.
Rattle built the development executable fastest.

Both compilers beat Rust and Rattle on random merge sort on all eight
seeds. In a separate [paired run](#paired-application-timings), the speedup
for random merge sort over 5.61.0 was 1.66× on the self-hosted build
and 1.89× on bootstrap. The original 4K blur sped up by 5.16× and
6.44× respectively. CSV and large-index search medians rose on both
compilers in that run. Treat differences between sessions cautiously.

The ordinary blur still writes eight bytes per output pixel and trailed
both controls. The prepared packed filter led on five of eight seeds.
Including output allocation, the self-hosted packed filter took 2.41 ms
and trailed both controls.

The comparison uses Linux tool directories on PATH for every language.
The original-loop table runs the unchanged [program](tasks.mn).
Both compilers can now accelerate its stable merge passes and its
nine-byte grayscale average. Each runtime helper checks the relevant
bounds and list ownership before writing. The [merge](../../../docs/guides/reductions.md)
and [image](../../../docs/guides/packed.md) guides cover fallback behavior.
Use the paired build table below to compare releases in the same session.

### Original algorithms, both compilers

| Median ms | Mapanare | Bootstrap | Rust | Rattle | GCC | Clang |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sum 2,097,152 CSV rows | 16.64 | 15.09 | 18.67 | 16.53 | 16.85 | 20.66 |
| Merge sort 1,048,576 random IDs | 47.45 | 47.91 | 76.05 | 69.78 | 66.25 | 64.92 |
| Merge sort ordered IDs | 11.26 | 14.39 | 20.72 | 15.53 | 11.60 | 14.70 |
| Search 4,096 keys | 9.05 | 7.86 | 21.37 | 22.16 | 22.94 | 21.35 |
| Search 16,777,216 keys | 142.53 | 165.98 | 330.10 | 368.97 | 298.95 | 255.57 |
| Blur a 4K image | 4.94 | 4.47 | 1.41 | 1.50 | 1.17 | 1.04 |
| Histogram, uniform bytes | 16.69 | 16.42 | 25.02 | 17.23 | 19.13 | 15.91 |
| Histogram, 93.75% zeros expected | 29.55 | 28.84 | 81.85 | 84.52 | 82.96 | 88.24 |
| Development build | 132.36 | 339.35 | 129.88 | 30.81 | 46.42 | 81.30 |

| Faster than Rust and Rattle | Mapanare | Bootstrap |
| --- | ---: | ---: |
| Sum 2,097,152 CSV rows | 4 / 8 | 7 / 8 |
| Merge sort 1,048,576 random IDs | 8 / 8 | 8 / 8 |
| Merge sort ordered IDs | 7 / 8 | 5 / 8 |
| Search 4,096 keys | 8 / 8 | 8 / 8 |
| Search 16,777,216 keys | 8 / 8 | 8 / 8 |
| Blur a 4K image | 0 / 8 | 0 / 8 |
| Histogram, uniform bytes | 5 / 8 | 6 / 8 |
| Histogram, 93.75% zeros expected | 8 / 8 | 8 / 8 |

A paired win means the executable ran faster than both controls on the
same seed. Median rankings can differ from these counts. Treat small gaps
as uncertain, especially across separate sessions.

### Measurement details

- **Mapanare** uses the self-hosted 5.62.0 compiler. **Bootstrap** uses
  the Python compiler from the same tree. Both emit LLVM IR and link native executables with Clang 18.1.3.
  The self-hosted compiler itself was rebuilt locally with `MNC_BUILD_OPT=-Oz`.
  That setting affects development build time. Timed programs use Clang
  `-O3 -mavx2`. The self-hosted frontend uses its default MIR settings.
- **Rattle** 3237c1496 compiled the same `tasks.rs` as Rust 1.94.1,
  in its Rust dialect, with proofs disabled. The original author's Rattle
  application used a proof-enabled build. GCC 13.3 and Clang 18.1.3
  compiled the same `tasks.c`. No proof checker ran for any language here.
  The compression library and proof-build comparisons require separate
  experiments and are excluded.
- CSV data consists of unquoted ASCII shop IDs and amounts in cents.
  The program computes 4,096 totals. The original sort uses bottom-up stable merge sort.
  Each search performs 524,288 lower-bound queries. Both Mapanare backends
  hold the original loop’s unsigned 32-bit values in 64-bit `Int` slots. The blurred output
  also uses integer slots before byte serialization. Layout and memory
  traffic differ. This measures these implementations on this CPU.
- The runtime clock excludes process start, setup, file reads and output
  serialization. The C helper provides monotonic timing and binary I/O.
  Both Mapanare compilers optimize the original histogram loop in
  `tasks.mn` by calling the same four-table runtime implementation.
  The runner binds stdin to the same regular file that Mapanare opens
  as `input.bin` for byte workloads.
- Both compilers build `tasks.mn` directly and use the same five external
  declarations. Development timing includes compilation and linking,
  excludes prebuilt libraries and uses the warm bootstrap grammar cache.
  Development binaries run all eight pilot cases.
- The small seed-17 pilots are excluded. Measured seeds are 101 through
  808 in steps of 101. Six builds rotate through all positions, followed by
  two complementary orders. For every input the runner compares both SHA-256
  digests against all four published records, then checks the length and
  digest of each program's entire output against the Python oracle.
  Exact output agreement on these data does not establish a formal proof.

## Repeat on x86-64 Linux

Use a clean Mapanare 5.62.0 checkout, Bash, an AVX2-capable CPU,
Python 3.12 with the project's compiler dependencies, GNU make, Clang,
LLVM tools, GCC, Rust and a few GiB of temporary disk space.
The reference code is imported and run locally. Review it before use.

```bash
# Run from the Mapanare root with the project's Python environment active.
export PATH="/usr/lib/llvm-18/bin:$HOME/.cargo/bin:$HOME/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
export PYTHONUSERBASE="$HOME/.local"
export MAPANARE_FORCE_PYTHON=1 PYTHONHASHSEED=0
export PYTHONPATH="$PWD"
export MAPANARE_RELEASE=1
bench="$PWD/benchmarks/cross_language/matched"
work=$(mktemp -d)
git clone https://github.com/arjaythedev/rattle-rust-c-benchmarks.git "$work/ref"
git -C "$work/ref" checkout --detach 89620a4caf077aabd7fe805491d1100e516b73e4
make build-rt
MNC_BUILD_OPT=-Oz bash scripts/rebuild.sh
```

For the same Rattle installation layout, the following extracts a pinned
[community distribution](https://github.com/nwnuyhs/rattle-docker). The
runner checks the compiler against the [independently reported compiler hash](https://github.com/anthropics/rattle/issues/13).
The binary and its libraries are external dependencies.

```bash
image=ghcr.io/nwnuyhs/rattle@sha256:b56046068a58657786bf1b00683f114d4293eb3d2b7df4f84b05204934849b1f
cid=$(docker create --network none "$image" true)
docker cp "$cid:/opt/rattle" "$work/rattle"
docker rm "$cid"
common=(--reference "$work/ref" --runtime runtime/native/libmapanare_rt.a
        --mnc mapanare/self/mnc-stage1 --rattle "$work/rattle" --cpu 8)
python3 "$bench/run.py" "${common[@]}" --pilot --out "$work/pilot.csv"
python3 "$bench/run.py" "${common[@]}" --out "$work/all.csv"
```

Change `--cpu 8` throughout if CPU 8 is unavailable. The runner refuses to
overwrite an existing output. Columns use nanoseconds. For the development
build the second column is a trial number and the digest fields are blank.
A JSON file beside each CSV records the compilers, archives and flags used.

Bootstrap emits at `-O0` for development and `-O3` for release builds. The
native compiler has no such setting for emitted MIR. Releases up to 5.62.0
accepted `-O0` and `-O3` and ignored them, and later compilers reject them, so
the runner passes neither and records `native_mir` as `default`. An explicit
`--native-mir 3` stops the run unless the compiler accepts the flag and it
changes the emitted module.

### Comparing two builds of one version

The paired scripts name the checkouts `baseline` (`--previous`) and `candidate`
(`--current`, by default the working directory). Every home, cache, executable,
digest and CSV row uses that name, so both may report the same version. Build
`make build-rt` and `scripts/build_stage1.py` in each checkout first.

```bash
pair=(--previous "$baseline" --current "$candidate" --cpu 8)
python3 "$bench/runtime_bench.py" "${pair[@]}" --reference "$work/ref" --pilot --out "$work/pilot4.csv"
python3 "$bench/runtime_bench.py" "${pair[@]}" --reference "$work/ref" --rounds 4 --out "$work/runtime4.csv"
python3 "$bench/dev_bench.py" "${pair[@]}" --reference "$work/ref" --trials 32 --out "$work/dev4.csv"
python3 "$bench/compile_bench.py" "${pair[@]}" --trials 32 --out "$work/emit4.csv"
```

`runtime_bench.py` times baseline native, baseline bootstrap, candidate native
and candidate bootstrap on seeds 101 to 808. After four rounds each of them has
met every seed in every position. `run.py --baseline "$baseline" --rounds 2`
times the same four beside GCC, Clang, Rust and Rattle in one session.

Two more paired scripts cover what the eight workloads leave out. They need no
reference checkout.

```bash
python3 "$bench/app_bench.py" "${pair[@]}" --out "$work/apps.csv"
python3 "$bench/rebuild_bench.py" "${pair[@]}" --trials 8 --out "$work/rebuild.csv"
```

`app_bench.py` runs the programs in [apps](apps) and compares their output with
the Python version beside each of them. `log_report` parses a generated log,
rejects malformed lines and totals the rest, and was used for tuning. `ledger`
applies transfers to a map of accounts. It is kept out of tuning, so read its
times and do not optimize for them.

`rebuild_bench.py` times `mnc build --debug` on a project with several files:
a fresh build, no change, a changed comment, a changed function body, a changed
body in an imported file and a changed public type. After every build it also
builds the same source in another folder without the cache, runs both programs
and stops if their output differs.

## Library sorting

```bash
python3 "$bench/sort_bench.py" "${common[@]}" --sort-module stdlib/sort.mn \
    --out "$work/sort.csv"
```

| Median ms | Mapanare | Bootstrap | Rust stable | Rust unstable | Rust merge | Rattle merge | GCC merge | Clang merge |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Random IDs | 14.14 | 10.14 | 17.34 | 13.51 | 80.00 | 76.44 | 63.54 | 64.87 |
| Ordered IDs | 3.26 | 3.21 | 0.44 | 0.28 | 22.21 | 17.64 | 13.03 | 14.78 |

[The separate Mapanare program](sort_app.mn) calls
[`sort_ints`](../../../stdlib/sort.mn). Both compilers time the allocation
of a fresh result. For these inputs each value fits in a 32-bit offset
from the minimum. Two scratch buffers share the final 64-bit allocation.
The stable radix sorter then widens the result in place. Ordered input takes the check-and-copy path.
Rust's standard library sorts operate in place on unsigned 32-bit keys.
The runner substitutes each Rust call in a temporary copy of the same
program, keeping the timer, input and output code. Rattle and both C
builds use the original merge sort. All eight builds rotate through all
timing positions. All 128 outputs matched.

The library comparison had more variation than the matched merge passes.
On random IDs, the self-hosted `sort_ints` median was 14.14 ms against
13.51 ms for Rust's `sort_unstable`. Each won four seeds head to head.
The bootstrap version took 10.14 ms and beat both controls on all eight
seeds. On ordered input, Rust's in-place library routines led by a wide
margin. Both Mapanare builds allocate and copy a new list.

## Paired application timings

[The paired runner](runtime_bench.py) builds the same source with each
compiler and its matching runtime. Four executables rotate through each
position twice over eight seeds. All [256 timed outputs](results/5.62.0/runtime.csv)
matched the published hashes. Each speedup is the ratio of the old median
to the new one. The final column counts seeds that were faster on 5.62.0.

| Workload | Compiler | 5.61.0 ms | 5.62.0 ms | Speedup | Faster seeds |
| --- | --- | ---: | ---: | ---: | ---: |
| Sum CSV | Mapanare | 15.27 | 16.72 | 0.91× | 0 / 8 |
| Sum CSV | Bootstrap | 13.95 | 16.01 | 0.87× | 1 / 8 |
| Merge sort random IDs | Mapanare | 93.03 | 56.05 | 1.66× | 8 / 8 |
| Merge sort random IDs | Bootstrap | 100.94 | 53.50 | 1.89× | 8 / 8 |
| Merge sort ordered IDs | Mapanare | 23.36 | 12.11 | 1.93× | 7 / 8 |
| Merge sort ordered IDs | Bootstrap | 32.26 | 10.92 | 2.95× | 8 / 8 |
| Search 4,096 keys | Mapanare | 11.71 | 9.18 | 1.27× | 6 / 8 |
| Search 4,096 keys | Bootstrap | 8.30 | 9.49 | 0.87× | 3 / 8 |
| Search 16,777,216 keys | Mapanare | 182.43 | 208.29 | 0.88× | 2 / 8 |
| Search 16,777,216 keys | Bootstrap | 185.64 | 188.32 | 0.99× | 5 / 8 |
| Blur a 4K image | Mapanare | 36.96 | 7.16 | 5.16× | 8 / 8 |
| Blur a 4K image | Bootstrap | 37.78 | 5.86 | 6.44× | 8 / 8 |
| Uniform histogram | Mapanare | 17.77 | 18.34 | 0.97× | 4 / 8 |
| Uniform histogram | Bootstrap | 17.23 | 16.15 | 1.07× | 6 / 8 |
| Skewed histogram | Mapanare | 28.94 | 29.30 | 0.99× | 2 / 8 |
| Skewed histogram | Bootstrap | 32.61 | 28.77 | 1.13× | 4 / 8 |

## Fresh development builds

| Compiler | 5.61.0 ms | 5.62.0 ms | Time saved | Faster trials |
| --- | ---: | ---: | ---: | ---: |
| Mapanare | 128.98 | 133.02 | -3.1% | 4 / 8 |
| Bootstrap | 336.39 | 351.21 | -4.4% | 2 / 8 |

[The paired test](dev_bench.py) uses the same source, host, tool search path,
CPU affinity and linker commands for both versions. It rotates four builds
through each position twice. Each trial emits LLVM and links a new executable.
After timing, the program must pass all eight pilot inputs. The warm-up is
excluded. These separate trials can differ from the six-language comparison.

## Compiler startup and LLVM emission

| Compiler | 5.61.0 ms | 5.62.0 ms | Time saved | Faster trials |
| --- | ---: | ---: | ---: | ---: |
| Mapanare | 62.77 | 51.00 | 18.7% | 7 / 8 |
| Bootstrap | 270.92 | 287.88 | -6.3% | 3 / 8 |

[The compiler script](compile_bench.py) uses a separate home directory for
each version, warms each compiler once, then rotates all four builds
through eight fresh processes each. It verifies the warm-up modules with
`llvm-as` and compares each output digest with its own warm-up. Times
include startup, parsing, lowering and writing LLVM, at `-O0` for Bootstrap. The main
development benchmark also compiles that LLVM and links an executable.

```bash
git worktree add --detach "$work/previous" 6648fb23495096441833a80372341c3fd00aa390
(
    cd "$work/previous"
    export PYTHONPATH="$PWD"
    make build-rt
    MNC_BUILD_OPT=-Oz bash scripts/rebuild.sh
)
python3 "$bench/runtime_bench.py" --reference "$work/ref" --rattle "$work/rattle" --previous "$work/previous" --cpu 8 --out "$work/runtime.csv"
python3 "$bench/dev_bench.py" --reference "$work/ref" --rattle "$work/rattle" --previous "$work/previous" --cpu 8 --out "$work/dev.csv"
python3 "$bench/compile_bench.py" --cpu 8 --previous "$work/previous" --out "$work/emit.csv"
```

### Four rounds of development builds and LLVM emission

After seeing different trends in compiler and end-to-end latency, we
repeated both scripts three more times with identical settings, separate
warm-ups and new output paths. The [combined trials](results/5.62.0/build-rounds.csv)
include the first round. Each configuration occupied each timing position
eight times. The tables above show the original eight-trial run.
Positive time saved means a lower median. All 128 timed executables
passed the eight pilot cases. All 128 emitted modules matched their
respective warm-up hashes.

| Measurement | Compiler | 5.61.0 ms | 5.62.0 ms | Time saved | Faster trials |
| --- | --- | ---: | ---: | ---: | ---: |
| Build and link | Mapanare | 145.95 | 144.60 | +0.9% | 19 / 32 |
| Build and link | Bootstrap | 388.64 | 354.76 | +8.7% | 21 / 32 |
| Emit LLVM | Mapanare | 63.31 | 55.27 | +12.7% | 23 / 32 |
| Emit LLVM | Bootstrap | 289.19 | 284.76 | +1.5% | 16 / 32 |

Across 32 trials, the self-hosted compiler took 12.7% less time
to emit LLVM. The full development build saved just 0.9%, a
small difference relative to the variation between rounds. Bootstrap
builds saved 8.7% overall. Bootstrap emission alone split its paired
wins evenly. Both complete builds were slower in the first round.

### Verification and known failures

The Python-built and seed-built compilers each passed 104 golden programs.
All 11 stage-two modules validated. The broader suite reported 3,312 passes,
five skips, three expected failures and four unexpected passes. The 25 focused
tests all passed, including scalar fallback and output checks at
`-O0` and `-O3`. The unchanged benchmark program emitted one guarded
merge call and one guarded filter call in each of the four LLVM modules.

The separate LeakSanitizer gate still fails on `34_file_io`, `62_list_output`,
`91_let_else` and `102_nested_15arm_match` against the repository baseline.
Rerunning those four programs side by side gave identical allocation counts
and bytes leaked on 5.61.0 and 5.62.0. The file listing depends on the
contents of `/tmp`. Both releases had 92 clean programs, seven leak reports
and five async programs that could not link in this sanitizer harness.
The optimization skips loops with shadowed temporaries. The existing
scalar scope behavior for such names remains a separate issue.

### Compiler size and self-compilation

| Stripped Linux compiler | 5.61.0 | 5.62.0 |
| --- | ---: | ---: |
| Python bootstrap | 8.37 MiB | 8.39 MiB |
| Seed bootstrap | 8.19 MiB | 7.31 MiB |

Both builds use `-Oz` and fit within the [10 MiB limit](../../../tests/bench/bench_compile.sh).
The Python bootstrap emitted 900,254 lines of LLVM before compaction.
Both versions of the new compiler produced identical LLVM when compiling
the complete Mapanare source. SHA-256 was
`53acd7d23083c4400cd27a7a6dc5eda552b0df1e610e6569d37f139cc692c3e5`.
The seed build also verified that stage 2 and stage 3 agree.

```bash
bash tests/bench/bench_compile.sh --gate
bash scripts/build_from_seed.sh --verify
strip -o "$work/seed-stripped" ./mnc
wc -c "$work/seed-stripped"
```

### Incremental emission

| Median ms | Normal | Unchanged | Edited |
| --- | ---: | ---: | ---: |
| Mapanare | 46.29 | 46.84 | 115.56 |
| Bootstrap | 335.34 | 60.38 | 352.33 |

```bash
python3 "$bench/repeat_bench.py" --mnc mapanare/self/mnc-stage1 --out "$work/repeat.csv"
```

The [incremental driver](../../../docs/guides/incremental.md) caches a
standalone LLVM module. Each trial starts a fresh process. Normal emission
uses the raw compiler. The native cache driver runs under `python3 -S`.
An unchanged file hits the cache, while a new trailing comment forces a
miss and a cache write. The harness checks the hit and miss messages and
compares all 48 outputs with fresh LLVM for the corresponding compiler.
This measures emission only. Edited files can take longer with caching.

## Separate runtime experiment

`tune.py` reuses the exact same self-hosted LLVM module for three link
configurations. It needs GNU gold and the matching LLVM linker plugin.
Rust, Rattle and bootstrap run as fresh controls. The same six-position
rotation and two mirrored orders as the primary run balance execution order.

```bash
python3 "$bench/tune.py" "${common[@]}" --core runtime/native/mapanare_core.c \
    --out "$work/tuned.csv"
```

| Median ms | Stock archive | Clang O3 core | Clang O3 core with LTO | Bootstrap | Rust | Rattle |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CSV | 20.28 | 17.94 | 19.87 | 16.52 | 23.27 | 21.12 |
| Random IDs | 60.24 | 58.79 | 56.29 | 85.58 | 92.04 | 82.09 |

The alternate builds compile `mapanare_core.c` with Clang and AVX2 and link
with gold. The archive supplies any remaining runtime symbols. Comparing
these two alternate builds isolates link-time optimization. Comparing
the stock archive against either alternate changes several build settings.
All 96 outputs matched.

## Packed storage and image filtering

```bash
python3 "$bench/packed_bench.py" "${common[@]}" --core runtime/native/mapanare_core.c \
    --packed stdlib/packed.mn --out "$work/packed.csv"
```

The [library application](packed_app.mn) passes sorted keys and queries
as separate packed buffers to `u32_lower_bounds`, which interleaves up
to 32 searches. The grayscale filter uses AVX2 when available. The timer
includes output allocation for both library calls, and includes copying
the image border. Other builds run the reference loops with preallocated
output. All input decoding and output serialization are outside the timer.

| Median ms | Mapanare | Bootstrap | Scalar core | SIMD core | Rust | Rattle | GCC | Clang |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Blur 4K | 2.41 | 2.44 | 12.24 | 2.30 | 1.54 | 1.48 | 1.41 | 1.23 |
| Search 4,096 keys | 6.02 | 6.04 | 22.96 | 3.42 | 20.45 | 20.96 | 22.49 | 21.34 |
| Search 16,777,216 keys | 101.34 | 92.93 | 108.56 | 106.22 | 368.53 | 365.85 | 313.82 | 280.55 |

The first two columns use the standard runtime. The next two link identical
self-hosted LLVM against a Clang 18 core built at `-O3 -mavx2`. The scalar
build disables explicit SIMD and automatic vectorization throughout the
core. All 192 outputs matched.

### 4K blur with prepared output

| Median ms | Mapanare | Bootstrap | Rust | Rattle | GCC | Clang |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 4K, output prepared | 1.12 | 1.01 | 1.34 | 1.34 | 1.23 | 0.90 |

The [prepared variant](reserved_blur.mn) uses `blur3_reserve` to allocate
and touch the destination before the timer. The reservation has room for
one frame of up to 64 MiB and can be consumed by another thread. The
filter still copies the borders inside the timer. Rust and Rattle clone
the input image before the clock. This measures filter latency after
setup. The allocating measurement above includes the single-call cost.
The separate eight-build run checked all 64 outputs.

```bash
python3 "$bench/packed_bench.py" "${common[@]}" --core runtime/native/mapanare_core.c --packed stdlib/packed.mn --reserve --out "$work/reserved.csv"
python3 "$bench/blur_repeat.py" --cpu 8 --previous "$work/previous" --out "$work/blur-repeat.csv"
```

### First and repeated 4K filters

The [runtime diagnostic](blur_repeat.py) measures each version and CPU path
with fresh output allocations. Each seed has one first call, two settling
calls and seven repeats. The repeat value is the median of the per-seed
medians. Every byte matched on all 320 calls. The [raw data](results/5.62.0/blur-repeat.csv)
also include the settling calls.

| Path | 5.61 first ms | 5.62 first ms | 5.61 repeat ms | 5.62 repeat ms | Faster repeat seeds |
| --- | ---: | ---: | ---: | ---: | ---: |
| AVX2 | 7.155 | 8.174 | 3.905 | 3.832 | 2 / 8 |
| SSE2 | 9.017 | 10.280 | 3.957 | 3.948 | 4 / 8 |
