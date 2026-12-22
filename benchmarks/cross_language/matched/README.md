# Mapanare on matched Rattle, Rust and C workloads

This is a local reproduction of the five application kernels in
[Arjay McCandless's comparison](https://github.com/arjaythedev/rattle-rust-c-benchmarks/tree/89620a4caf077aabd7fe805491d1100e516b73e4).
It adds a Mapanare implementation and compares both Mapanare compilers.
The reference project supplies the C and Rust sources, seeded data generator,
Python oracles and recorded hashes. See its [methodology](https://github.com/arjaythedev/rattle-rust-c-benchmarks/blob/89620a4caf077aabd7fe805491d1100e516b73e4/METHODOLOGY.md).

## Mapanare 5.60.0

Open the [interactive report](results/5.60.0/report.html) locally to
compare trials and see paired wins. Download the raw rows for
[the main run](results/5.60.0/all.csv), [sorting](results/5.60.0/sort.csv),
[compiler emission](results/5.60.0/emit.csv), [runtime options](results/5.60.0/tuned.csv),
[packed storage](results/5.60.0/packed.csv) or [repeat builds](results/5.60.0/repeat.csv). The
[earlier results](results/) include 5.56.0 through 5.59.0.

Medians in milliseconds over eight trials per build, pinned to logical CPU 8
on an AMD Ryzen 9 7950X running Ubuntu 24.04 under WSL2. Lower is faster.
All 800 timed application outputs matched the reference. The remaining 128
timings cover 48 development builds and 80 compiler-only runs.

| Median ms | Mapanare | Rust | Rattle |
| --- | ---: | ---: | ---: |
| Sum 2,097,152 CSV rows | 13.83 | 17.61 | 15.59 |
| Sort 1,048,576 random IDs | 7.68 | 11.52 | 65.29 |
| Search 4,096 keys (packed) | 5.76 | 19.82 | 20.18 |
| Search 16,777,216 keys (packed) | 80.02 | 302.60 | 347.75 |
| Blur a 4K image (packed) | 2.58 | 1.47 | 1.57 |
| Histogram, uniform bytes | 16.41 | 25.77 | 16.86 |
| Histogram, 93.75% zeros expected | 32.08 | 87.33 | 90.79 |
| Development build | 226.28 | 309.30 | 22.70 |

Each task has one Mapanare median, always from the self-hosted compiler.
The search and image rows use the packed library. The sort row uses
`sort_ints`, Rust's `sort_unstable` and Rattle's original merge sort.
The other rows use the original loops. These are implementation choices,
so the tables below also show the unchanged algorithms and both compilers.

On random IDs the library median fell from [13.96 ms in 5.59.0](results/5.59.0/sort.csv)
to 7.68 ms. Its inputs are 64-bit signed integers. For this range the
sorter can use two 32-bit buffers inside one result allocation. The
original merge sort took 73.36 ms and trailed Rust and Rattle.

The self-hosted executable beat Rust and Rattle on all eight seeds for
CSV, both batched searches and the skewed histogram. Its lead on uniform
histograms was small. The [second 5.59.0 session](results/5.59.0/optimized.md)
also shows why the CSV ranking should be treated cautiously.

Rust and Rattle led the single-call image filter, with preallocated
outputs. Mapanare's 2.58 ms included allocation and was slower than the
[previous 2.19 ms](results/5.59.0/packed.csv). The repeated-call measurements
at the end of this report separate the SSE2 and AVX2 paths.

A separate seed build ran on CPU 16 during the measurements. The final
self-compilation check overlapped the start of the run on CPU 18. Other
cores can still affect memory bandwidth and clock speed.

### Original algorithms, both compilers

| Median ms | Mapanare | Bootstrap | Rust | Rattle | GCC | Clang |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sum 2,097,152 CSV rows | 13.83 | 15.64 | 17.61 | 15.59 | 15.90 | 18.07 |
| Merge sort 1,048,576 random IDs | 73.36 | 85.19 | 69.75 | 64.72 | 60.24 | 60.92 |
| Merge sort ordered IDs | 19.59 | 29.91 | 17.54 | 13.77 | 11.28 | 12.63 |
| Search 4,096 keys | 24.81 | 10.91 | 20.01 | 20.17 | 21.76 | 20.02 |
| Search 16,777,216 keys | 468.85 | 669.38 | 340.16 | 377.01 | 274.30 | 242.41 |
| Blur a 4K image | 33.12 | 36.85 | 1.39 | 1.43 | 1.24 | 0.94 |
| Histogram, uniform bytes | 16.41 | 15.89 | 25.77 | 16.86 | 20.22 | 16.26 |
| Histogram, 93.75% zeros expected | 32.08 | 31.77 | 87.33 | 90.79 | 89.20 | 94.73 |
| Development build | 226.28 | 712.62 | 309.30 | 22.70 | 252.82 | 166.55 |

| Faster than Rust and Rattle | Mapanare | Bootstrap |
| --- | ---: | ---: |
| Sum 2,097,152 CSV rows | 8 / 8 | 2 / 8 |
| Merge sort 1,048,576 random IDs | 0 / 8 | 0 / 8 |
| Merge sort ordered IDs | 0 / 8 | 0 / 8 |
| Search 4,096 keys | 0 / 8 | 8 / 8 |
| Search 16,777,216 keys | 0 / 8 | 0 / 8 |
| Blur a 4K image | 0 / 8 | 0 / 8 |
| Histogram, uniform bytes | 7 / 8 | 5 / 8 |
| Histogram, 93.75% zeros expected | 8 / 8 | 8 / 8 |

A paired win means the executable ran faster than both controls on the
same seed. Median rankings can differ from these counts. Treat small gaps
as uncertain, especially across separate sessions.

### Measurement details

- **Mapanare** uses the self-hosted 5.60.0 compiler. **Bootstrap** uses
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

Use a clean Mapanare 5.60.0 checkout, Bash, an AVX2-capable CPU,
Python 3.12 with the project's compiler dependencies, GNU make, Clang,
LLVM tools, GCC, Rust and a few GiB of temporary disk space.
The reference code is imported and run locally. Review it before use.

```bash
# Run from the Mapanare root with the project's Python environment active.
export PATH="/usr/lib/llvm-18/bin:$PATH"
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
        --mnc mapanare/self/mnc-stage1 --rattle "$work/rattle")
python3 "$bench/run.py" "${common[@]}" --pilot --out "$work/pilot.csv"
python3 "$bench/run.py" "${common[@]}" --out "$work/all.csv"
```

The default is the first allowed logical CPU. Add `--cpu 8` to reproduce
the affinity used here if CPU 8 is available. The runner refuses to
overwrite an existing output. Columns use nanoseconds. For the development
build the second column is a trial number and the digest fields are blank.

## Library sorting

```bash
python3 "$bench/sort_bench.py" "${common[@]}" --sort-module stdlib/sort.mn \
    --out "$work/sort.csv"
```

| Median ms | Mapanare | Bootstrap | Rust stable | Rust unstable | Rust merge | Rattle merge | GCC merge | Clang merge |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Random IDs | 7.68 | 8.06 | 16.33 | 11.52 | 70.07 | 65.29 | 59.25 | 60.71 |
| Ordered IDs | 2.92 | 2.73 | 0.29 | 0.34 | 18.65 | 14.65 | 11.85 | 13.45 |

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

On random IDs Mapanare beat Rust's unstable library sort in seven of
eight trials and the Rattle reference in all eight. Rust's in-place
sorts were faster on already ordered input. Rattle and C used their
original merge sorts throughout.

## Compiler startup and LLVM emission

| Compiler | 5.59.0 ms | 5.60.0 ms | Time saved | Faster trials |
| --- | ---: | ---: | ---: | ---: |
| Mapanare | 49.21 | 51.48 | -4.6% | 3 / 8 |
| Bootstrap | 544.95 | 528.96 | 2.9% | 4 / 8 |

[The compiler script](compile_bench.py) uses a separate home directory for
each version, warms each compiler once, then rotates all four builds
through eight fresh processes each. It verifies the warm-up modules with
`llvm-as` and compares each output digest with its own warm-up. Times
include startup, parsing, lowering and writing LLVM at `-O0`. The main
development benchmark also compiles that LLVM and links an executable.

```bash
git worktree add --detach "$work/previous" 655abd44024776e3daf68713e9d13a3e70af3b1b
(
    cd "$work/previous"
    export PYTHONPATH="$PWD"
    make build-rt
    MNC_BUILD_OPT=-O2 bash scripts/rebuild.sh
)
python3 "$bench/compile_bench.py" --previous "$work/previous" --out "$work/emit.csv"
```

### Compiler size

| Linux x86-64 build | Stripped bytes | MiB |
| --- | ---: | ---: |
| Python bootstrap, 5.59.0, `-O2` | 31,177,968 | 29.73 |
| Python bootstrap, 5.60.0, `-Oz` | 8,690,928 | 8.29 |
| Seed bootstrap, 5.60.0, `-Oz` | 8,498,152 | 8.10 |

The compiler's own optimization flag changed along with the record handling.
The 5.60.0 Python bootstrap emitted 883,725 lines before compaction. Both
paths produced identical LLVM for the full compiler, with SHA-256
`6ec4fd083a5e70efd28f695510c5cd22914218edc4b94ce9cb4e1a1080740078`.
The [size check](../../../tests/bench/bench_compile.sh) still uses the
10 MiB limit. The interactive comparison uses
[5.59.0's optimized run](results/5.59.0/optimized.csv) for its historical
original-loop table.

```bash
bash tests/bench/bench_compile.sh --gate
bash scripts/build_from_seed.sh --verify
strip -o "$work/seed-stripped" ./mnc
wc -c "$work/seed-stripped"
```

### Incremental emission

| Median ms | Normal | Unchanged | Edited |
| --- | ---: | ---: | ---: |
| Mapanare | 54.32 | 40.71 | 95.10 |
| Bootstrap | 518.00 | 219.40 | 859.34 |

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
| CSV | 13.80 | 15.20 | 16.13 | 15.31 | 17.66 | 15.43 |
| Random IDs | 75.01 | 75.30 | 73.21 | 87.41 | 70.40 | 63.69 |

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
| Blur 4K | 2.58 | 2.55 | 12.18 | 2.53 | 1.47 | 1.57 | 1.22 | 1.09 |
| Search 4,096 keys | 5.76 | 5.79 | 22.11 | 3.03 | 19.82 | 20.18 | 21.45 | 19.95 |
| Search 16,777,216 keys | 80.02 | 83.64 | 103.81 | 99.71 | 302.60 | 347.75 | 257.47 | 247.41 |

The first two columns use the standard runtime. The next two link identical
self-hosted LLVM against a Clang 18 core built at `-O3 -mavx2`. The scalar
build disables explicit SIMD and automatic vectorization throughout the
core. All 192 outputs matched.

### First and repeated 4K filters

[The runtime diagnostic](blur_repeat.py) alternates the two versions
and the AVX2 and SSE2 paths on logical CPU 14. Each of the eight seeds
runs in a fresh process for each build. A first call and two settling
calls precede seven repeats. Each call allocates a fresh output. Every
byte including the border matched the reference on all 320 calls.
The repeat column uses the median of the seven repeats per seed, then
the median across seeds. Two other cores were compiling during this run.
The [raw rows](results/5.60.0/blur-repeat.csv) include the settling calls.

| Path | 5.59 first ms | 5.60 first ms | 5.59 repeat ms | 5.60 repeat ms | Faster repeat seeds |
| --- | ---: | ---: | ---: | ---: | ---: |
| AVX2 | 2.914 | 2.589 | 0.860 | 0.842 | 4 / 8 |
| SSE2 | 4.508 | 3.622 | 2.329 | 1.417 | 8 / 8 |

Repeated SSE2 filtering took 39% less time. The AVX2 repeat result is
inconclusive. The separate Rust and Rattle comparison uses a single call,
and their loops have preallocated output.

```bash
python3 "$bench/blur_repeat.py" --cpu 14 --previous "$work/previous" --out "$work/blur-repeat.csv"
```
