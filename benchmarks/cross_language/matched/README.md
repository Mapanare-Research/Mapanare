# Mapanare on matched Rattle, Rust and C workloads

This is a local reproduction of the five application kernels in
[Arjay McCandless's comparison](https://github.com/arjaythedev/rattle-rust-c-benchmarks/tree/89620a4caf077aabd7fe805491d1100e516b73e4).
It adds a Mapanare implementation and compares both Mapanare compilers.
The reference project supplies the C and Rust sources, seeded data generator,
Python oracles and recorded hashes. See its [methodology](https://github.com/arjaythedev/rattle-rust-c-benchmarks/blob/89620a4caf077aabd7fe805491d1100e516b73e4/METHODOLOGY.md).

## Mapanare 5.58.0

Open the [interactive report](results/5.58.0/report.html) locally to
compare trials and see paired wins. Download the raw rows for
[the main run](results/5.58.0/all.csv), [sorting](results/5.58.0/sort.csv),
[compiler emission](results/5.58.0/emit.csv), [runtime options](results/5.58.0/tuned.csv)
or [packed storage](results/5.58.0/packed.csv). The
[5.57.0](results/5.57.0/) and [5.56.0](results/5.56.0/) results are preserved.

Medians in milliseconds over eight trials per build, pinned to logical CPU 8
on an AMD Ryzen 9 7950X running Ubuntu 24.04 under WSL2. Lower is faster.
All 800 timed application outputs matched the reference. The remaining 80
timings cover 48 development builds and 32 compiler-only runs.

| Median ms | Mapanare | Bootstrap | Rust | Rattle | GCC | Clang |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sum 2,097,152 CSV rows | 16.57 | 13.69 | 18.55 | 16.01 | 16.36 | 18.29 |
| Merge sort 1,048,576 random IDs | 76.96 | 85.45 | 73.24 | 64.67 | 59.34 | 60.44 |
| Merge sort ordered IDs | 19.21 | 31.12 | 17.89 | 14.47 | 11.91 | 13.03 |
| Search 4,096 keys | 25.06 | 11.20 | 20.44 | 20.56 | 22.04 | 20.58 |
| Search 16,777,216 keys | 374.38 | 513.19 | 249.71 | 269.50 | 224.37 | 219.63 |
| Blur a 4K image | 31.91 | 36.23 | 1.30 | 1.32 | 1.17 | 0.96 |
| Histogram, uniform bytes | 15.56 | 15.34 | 23.70 | 15.57 | 18.64 | 15.31 |
| Histogram, 93.75% zeros expected | 29.43 | 28.61 | 81.52 | 86.49 | 80.87 | 87.69 |
| Development build | 268.50 | 627.13 | 305.92 | 20.69 | 226.31 | 160.55 |

Both Mapanare compilers beat Rust and Rattle on all eight skewed histograms.
For the same workload, the self-hosted median fell from 80.50 ms in the
5.57.0 session to 29.43 ms and bootstrap from 105.26 to 28.61 ms.
The four independent counter tables shorten the dependency chain when
one byte dominates. On uniform inputs each compiler beat both controls
on five of eight seeds. The 0.01 ms difference between self-hosted
Mapanare and Rattle is too small to call a reliable lead.

Bootstrap beat both on all eight CSV inputs and small searches.
The self-hosted development build was faster than Rust in six of eight
trials. Rattle built faster every time. Both Mapanare compilers trailed
Rust and Rattle on median merge sort, large search and image blur times.
The controls also moved between 5.57.0 and 5.58.0, particularly for
large searches. Use the paired measurements below for comparisons.

| Faster than Rust and Rattle | Mapanare | Bootstrap |
| --- | ---: | ---: |
| Sum 2,097,152 CSV rows | 2 / 8 | 8 / 8 |
| Merge sort 1,048,576 random IDs | 0 / 8 | 0 / 8 |
| Merge sort ordered IDs | 0 / 8 | 0 / 8 |
| Search 4,096 keys | 0 / 8 | 8 / 8 |
| Search 16,777,216 keys | 0 / 8 | 0 / 8 |
| Blur a 4K image | 0 / 8 | 0 / 8 |
| Histogram, uniform bytes | 5 / 8 | 5 / 8 |
| Histogram, 93.75% zeros expected | 8 / 8 | 8 / 8 |

A paired win means the executable ran faster than both controls on the
same seed. Median rankings can differ from these counts. Treat small gaps
as uncertain, especially across separate sessions.

### Measurement details

- **Mapanare** uses the self-hosted 5.58.0 compiler. **Bootstrap** uses
  the Python compiler from the same tree. Both emit LLVM IR and link native executables with Clang 18.1.3.
  The compiler itself was rebuilt locally with `MNC_BUILD_OPT=-O0`.
  That setting affects development build time. Timed programs use Clang
  `-O3 -mavx2`. The self-hosted frontend uses its default MIR settings.
- **Rattle** 3237c1496 compiled the same `tasks.rs` as Rust 1.94.1,
  in its Rust dialect, with proofs disabled. The original author's Rattle
  application used a proof-enabled build. GCC 13.3 and Clang 18.1.3
  compiled the same `tasks.c`. No proof checker ran for any language here.
  The compression library and proof-build comparisons require separate
  experiments and are excluded.
- CSV data consists of unquoted ASCII shop IDs and amounts in cents.
  The program computes 4,096 totals. Sorting is bottom-up stable merge sort.
  Each search performs 524,288 lower-bound queries. Both Mapanare backends
  hold the unsigned 32-bit values in 64-bit `Int` slots. The blurred output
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

Use a clean Mapanare 5.58.0 checkout, Bash, an AVX2-capable CPU,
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
| Random IDs | 9.46 | 8.76 | 15.27 | 11.47 | 70.50 | 62.90 | 59.02 | 59.31 |
| Ordered IDs | 1.84 | 1.93 | 0.27 | 0.23 | 17.78 | 13.98 | 11.52 | 13.23 |

[The separate Mapanare program](sort_app.mn) calls
[`sort_ints`](../../../stdlib/sort.mn). Timing includes copying the input
and allocating scratch space. Both compilers use the same stable radix
sort for large random inputs. Ordered input takes the check-and-copy path.
Rust's standard library sorts operate in place on unsigned 32-bit keys.
The runner substitutes each Rust call in a temporary copy of the same
program, keeping the timer, input and output code. Rattle and both C
builds use the original merge sort. All eight builds rotate through all
timing positions. All 128 outputs matched.

Both Mapanare builds beat both Rust library variants on all eight
random inputs. On ordered inputs both Rust variants were faster in all
eight trials. The result depends on the input distribution and the
cost of copying. Mapanare returns a fresh list even for ordered data.

## Compiler startup and LLVM emission

| Compiler | 5.57.0 ms | 5.58.0 ms | Time saved | Faster trials |
| --- | ---: | ---: | ---: | ---: |
| Mapanare | 106.64 | 91.49 | 14.2% | 8 / 8 |
| Bootstrap | 494.56 | 442.78 | 10.5% | 8 / 8 |

[The compiler script](compile_bench.py) uses a separate home directory for
each version, warms each compiler once, then rotates all four builds
through eight fresh processes each. It verifies the warm-up modules with
`llvm-as` and compares each output digest with its own warm-up. Times
include startup, parsing, lowering and writing LLVM at `-O0`. The main
development benchmark also compiles that LLVM and links an executable.

```bash
git worktree add --detach "$work/previous" ae72a3096dc10e49802d99d945dc88c429f40901
(
    cd "$work/previous"
    export PYTHONPATH="$PWD"
    make build-rt
    MNC_BUILD_OPT=-O0 bash scripts/rebuild.sh
)
python3 "$bench/compile_bench.py" --previous "$work/previous" --out "$work/emit.csv"
```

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
| CSV | 15.67 | 14.80 | 15.61 | 13.65 | 18.06 | 16.11 |
| Random IDs | 74.59 | 74.43 | 73.33 | 86.02 | 71.70 | 65.19 |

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

This experiment replaces the Mapanare application with [packed_app.mn](packed_app.mn).
It uses [packed.mn](../../../stdlib/packed.mn) for four-byte keys and queries,
keeping 64-bit result slots. The image filter runs in the C runtime and includes
output allocation and border copying. The ordinary application loop uses a
preallocated output. All eight executables rotate through each position once.
All 192 outputs matched.

| Median ms | Mapanare | Bootstrap | Scalar core | SIMD core | Rust | Rattle | GCC | Clang |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Blur 4K | 3.48 | 5.24 | 11.46 | 2.80 | 1.30 | 1.24 | 1.13 | 0.86 |
| Search 4,096 keys | 25.85 | 28.02 | 26.68 | 26.58 | 20.25 | 20.36 | 21.97 | 20.60 |
| Search 16,777,216 keys | 280.49 | 280.21 | 274.82 | 276.17 | 238.88 | 259.91 | 221.26 | 201.18 |

The first two columns use the standard runtime. The next two link identical
self-hosted LLVM against a Clang 18 core built at `-O3 -mavx2`. The scalar
build disables explicit SIMD and automatic vectorization throughout the
core.
