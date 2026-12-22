# Mapanare on matched Rattle, Rust and C workloads

This is a local reproduction of the five application kernels in
[Arjay McCandless's comparison](https://github.com/arjaythedev/rattle-rust-c-benchmarks/tree/89620a4caf077aabd7fe805491d1100e516b73e4).
It adds a Mapanare implementation and compares both Mapanare compilers.
The reference project supplies the C and Rust sources, seeded data generator,
Python oracles and recorded hashes. See its [methodology](https://github.com/arjaythedev/rattle-rust-c-benchmarks/blob/89620a4caf077aabd7fe805491d1100e516b73e4/METHODOLOGY.md).

## Mapanare 5.59.0

Open the [interactive report](results/5.59.0/report.html) locally to
compare trials and see paired wins. Download the raw rows for
[the main run](results/5.59.0/all.csv), [sorting](results/5.59.0/sort.csv),
[compiler emission](results/5.59.0/emit.csv), [runtime options](results/5.59.0/tuned.csv),
[packed storage](results/5.59.0/packed.csv) or [repeat builds](results/5.59.0/repeat.csv). The
[5.58.0](results/5.58.0/), [5.57.0](results/5.57.0/) and [5.56.0](results/5.56.0/) results are preserved.

Medians in milliseconds over eight trials per build, pinned to logical CPU 8
on an AMD Ryzen 9 7950X running Ubuntu 24.04 under WSL2. Lower is faster.
All 800 timed application outputs matched the reference. The remaining 128
timings cover 48 development builds and 80 compiler-only runs.

| Median ms | Mapanare | Rust | Rattle |
| --- | ---: | ---: | ---: |
| Sum 2,097,152 CSV rows | 14.42 | 18.41 | 16.83 |
| Sort 1,048,576 random IDs | 13.96 | 11.57 | 66.52 |
| Search 4,096 keys (packed) | 7.06 | 23.05 | 22.98 |
| Search 16,777,216 keys (packed) | 82.51 | 314.58 | 344.47 |
| Blur a 4K image (packed) | 2.19 | 1.42 | 1.70 |
| Histogram, uniform bytes | 17.17 | 24.56 | 15.28 |
| Histogram, 93.75% zeros expected | 28.07 | 80.20 | 86.73 |
| Development build | 299.34 | 339.39 | 24.44 |

Each task has one Mapanare median, always from the self-hosted compiler.
The search and image rows use the packed library. The sort row uses
`sort_ints`, Rust's `sort_unstable` and Rattle's original merge sort.
The other rows use the original loops. These are implementation choices,
so the tables below also show the unchanged algorithms and both compilers.

Mapanare beat Rust and Rattle on all eight inputs for CSV, the skewed
histogram and both packed searches. For 524,288 queries over 16.8 million
keys the batched library took 82.51 ms, compared with 480.90 ms for
Mapanare's original loop. The 5.58 packed experiment read one key at a
time. The new library interleaves queries, so its gain includes a change
of algorithm. Rust and Rattle retain the original sequential loops.
The 4K filter fell from 31.39 ms in the original loop to 2.19 ms in the
packed library. Rust and Rattle were both faster on this task.

A separate optimized compiler build ran on logical CPU 16 during the
measurements. The processes can still share memory bandwidth and power
limits. Compare trials within each run and treat small differences with
care.

In a [second run](results/5.59.0/optimized.md) with the self-hosted
compiler itself built at `-O2`, the compiler emitted identical LLVM for
the benchmark. Rattle led CSV by 0.81 ms in that session, reversing the
first result. Treat CSV as close. The skewed histogram remained faster
in Mapanare. The [extra measurements](results/5.59.0/optimized.csv) are
separate from the medians above.

### Original algorithms, both compilers

| Median ms | Mapanare | Bootstrap | Rust | Rattle | GCC | Clang |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sum 2,097,152 CSV rows | 14.42 | 17.34 | 18.41 | 16.83 | 17.15 | 19.68 |
| Merge sort 1,048,576 random IDs | 78.83 | 84.05 | 72.36 | 67.91 | 62.01 | 60.81 |
| Merge sort ordered IDs | 19.86 | 31.87 | 19.34 | 14.05 | 11.81 | 12.84 |
| Search 4,096 keys | 25.27 | 11.55 | 20.37 | 21.09 | 22.43 | 21.16 |
| Search 16,777,216 keys | 480.90 | 693.20 | 303.71 | 332.26 | 268.24 | 252.88 |
| Blur a 4K image | 31.39 | 35.79 | 1.49 | 1.62 | 1.28 | 1.10 |
| Histogram, uniform bytes | 17.17 | 17.01 | 24.56 | 15.28 | 20.40 | 17.61 |
| Histogram, 93.75% zeros expected | 28.07 | 28.12 | 80.20 | 86.73 | 81.76 | 85.46 |
| Development build | 299.34 | 762.34 | 339.39 | 24.44 | 248.04 | 195.39 |

| Faster than Rust and Rattle | Mapanare | Bootstrap |
| --- | ---: | ---: |
| Sum 2,097,152 CSV rows | 8 / 8 | 0 / 8 |
| Merge sort 1,048,576 random IDs | 0 / 8 | 0 / 8 |
| Merge sort ordered IDs | 0 / 8 | 0 / 8 |
| Search 4,096 keys | 0 / 8 | 8 / 8 |
| Search 16,777,216 keys | 0 / 8 | 0 / 8 |
| Blur a 4K image | 0 / 8 | 0 / 8 |
| Histogram, uniform bytes | 4 / 8 | 4 / 8 |
| Histogram, 93.75% zeros expected | 8 / 8 | 8 / 8 |

A paired win means the executable ran faster than both controls on the
same seed. Median rankings can differ from these counts. Treat small gaps
as uncertain, especially across separate sessions.

### Measurement details

- **Mapanare** uses the self-hosted 5.59.0 compiler. **Bootstrap** uses
  the Python compiler from the same tree. Both emit LLVM IR and link native executables with Clang 18.1.3.
  The self-hosted compiler itself was rebuilt locally with `MNC_BUILD_OPT=-O0`.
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

Use a clean Mapanare 5.59.0 checkout, Bash, an AVX2-capable CPU,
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
MNC_BUILD_OPT=-O0 bash scripts/rebuild.sh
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
| Random IDs | 13.96 | 14.84 | 17.39 | 11.57 | 72.01 | 66.52 | 61.15 | 67.49 |
| Ordered IDs | 3.00 | 2.63 | 0.32 | 0.32 | 18.96 | 14.42 | 13.30 | 14.14 |

[The separate Mapanare program](sort_app.mn) calls
[`sort_ints`](../../../stdlib/sort.mn). Timing includes copying the input
and allocating scratch space. Both compilers use the same stable radix
sort for large random inputs. Ordered input takes the check-and-copy path.
Rust's standard library sorts operate in place on unsigned 32-bit keys.
The runner substitutes each Rust call in a temporary copy of the same
program, keeping the timer, input and output code. Rattle and both C
builds use the original merge sort. All eight builds rotate through all
timing positions. All 128 outputs matched.

On random IDs, Mapanare's median fell between Rust's two library sorts.
It beat Rust's unstable sort in three of eight trials and Rattle's merge
sort in all eight. Rust's library led on ordered data.

## Compiler startup and LLVM emission

| Compiler | 5.58.0 ms | 5.59.0 ms | Time saved | Faster trials |
| --- | ---: | ---: | ---: | ---: |
| Mapanare | 143.04 | 127.07 | 11.2% | 4 / 8 |
| Bootstrap | 731.29 | 750.20 | -2.6% | 3 / 8 |

[The compiler script](compile_bench.py) uses a separate home directory for
each version, warms each compiler once, then rotates all four builds
through eight fresh processes each. It verifies the warm-up modules with
`llvm-as` and compares each output digest with its own warm-up. Times
include startup, parsing, lowering and writing LLVM at `-O0`. The main
development benchmark also compiles that LLVM and links an executable.

```bash
git worktree add --detach "$work/previous" 12d2968bf49903d74bc15bfb364c213eb0d92c2d
(
    cd "$work/previous"
    export PYTHONPATH="$PWD"
    make build-rt
    MNC_BUILD_OPT=-O0 bash scripts/rebuild.sh
)
python3 "$bench/compile_bench.py" --previous "$work/previous" --out "$work/emit.csv"
```

### Incremental emission

| Median ms | Normal | Unchanged | Edited |
| --- | ---: | ---: | ---: |
| Mapanare | 185.00 | 72.81 | 302.53 |
| Bootstrap | 944.86 | 358.00 | 1463.08 |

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
| CSV | 14.09 | 15.48 | 15.56 | 16.36 | 19.52 | 16.65 |
| Random IDs | 80.36 | 79.88 | 78.69 | 89.40 | 74.25 | 66.71 |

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
| Blur 4K | 2.19 | 2.15 | 11.83 | 2.24 | 1.42 | 1.70 | 1.24 | 1.03 |
| Search 4,096 keys | 7.06 | 5.87 | 24.92 | 3.23 | 23.05 | 22.98 | 25.12 | 21.28 |
| Search 16,777,216 keys | 82.51 | 80.90 | 105.92 | 92.82 | 314.58 | 344.47 | 274.88 | 244.25 |

The first two columns use the standard runtime. The next two link identical
self-hosted LLVM against a Clang 18 core built at `-O3 -mavx2`. The scalar
build disables explicit SIMD and automatic vectorization throughout the
core. All 192 outputs matched.
