# Mapanare on matched Rattle, Rust and C workloads

This is a local reproduction of the five application kernels in
[Arjay McCandless's comparison](https://github.com/arjaythedev/rattle-rust-c-benchmarks/tree/89620a4caf077aabd7fe805491d1100e516b73e4).
It adds a Mapanare implementation and compares both Mapanare compilers.
The reference project supplies the C and Rust sources, seeded data generator,
Python oracles and recorded hashes. See its [methodology](https://github.com/arjaythedev/rattle-rust-c-benchmarks/blob/89620a4caf077aabd7fe805491d1100e516b73e4/METHODOLOGY.md).

## Mapanare 5.57.0

Open the [interactive report](results/5.57.0/report.html) locally to inspect
every trial, compare both compilers and see paired wins. Raw results include
[the main run](results/5.57.0/all.csv), [link settings](results/5.57.0/tuned.csv)
and [packed library tests](results/5.57.0/packed.csv). The
[5.56.0 baseline](results/5.56.0/) is preserved with its
[original runner and instructions](https://github.com/Mapanare-Research/Mapanare/tree/47f94c3edca9866498843a1ff83e6c7edc6abb85/benchmarks/cross_language/matched).

Median milliseconds across eight trials on one logical CPU of an AMD Ryzen 9
7950X, Ubuntu 24.04 under WSL2. Lower is faster. All 384 timed application
outputs matched. The 48 development builds were measured separately.

| Workload | Mapanare | Bootstrap | Rust | Rattle | GCC | Clang |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sum 2,097,152 CSV rows | 16.27 | 15.79 | 18.11 | 16.80 | 17.75 | 21.26 |
| Sort 1,048,576 random IDs | 81.95 | 88.65 | 74.38 | 68.08 | 64.97 | 66.80 |
| Sort the same IDs in order | 29.20 | 33.69 | 19.63 | 18.15 | 14.08 | 15.13 |
| Search 4,096 keys | 25.79 | 11.08 | 20.36 | 20.75 | 23.93 | 20.16 |
| Search 16,777,216 keys | 681.05 | 1046.96 | 435.49 | 483.26 | 381.03 | 352.72 |
| Blur a 4K grayscale image | 33.79 | 37.23 | 1.63 | 2.10 | 1.49 | 1.13 |
| Count bytes in 64 MiB | 30.03 | 72.94 | 24.47 | 18.06 | 18.96 | 16.62 |
| Count bytes with 93.75% zeros expected | 80.50 | 105.26 | 84.71 | 93.29 | 83.25 | 84.92 |
| Development build | 421.59 | 955.15 | 403.22 | 30.23 | 301.78 | 203.31 |

Bootstrap beat both Rust and Rattle on all eight small search inputs.
Both Mapanare compilers had lower CSV medians than Rust and Rattle,
but each beat both rivals on only four of eight individual CSV inputs.
Earlier runs reversed the CSV order. The small search lead held throughout.
Self-hosted Mapanare beat both on five of eight skewed histograms.
Rust and Rattle stayed faster on uniform histograms, sorting, large
searches and the ordinary image loop.

Between 5.56.0 and 5.57.0 the self-hosted CSV median fell from 38.11 to
16.27 ms and bootstrap from 39.46 to 15.79 ms. The bootstrap development
build fell from 1,780.37 to 955.15 ms. Self-hosted development builds rose
from 375.29 to 421.59 ms in this run. Control timings also varied across
sessions. Compare languages within the same run for narrow margins.

### Measurement details

- **Mapanare** uses the self-hosted 5.57.0 compiler. **Bootstrap** uses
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
  Only Mapanare code implements the timed algorithms in `tasks.mn`.
  The runner binds stdin to the same regular file that Mapanare opens
  as `input.bin` for byte workloads.
- Both compilers build `tasks.mn` directly and use the same five external
  declarations. Development timing includes compilation and linking,
  excludes prebuilt libraries and uses the warm bootstrap grammar cache.
  Development binaries run all eight pilot cases. The 5.56.0 self-hosted
  time included a separate step to extract C declarations.
- The small seed-17 pilots are excluded. Measured seeds are 101 through
  808 in steps of 101. Six builds rotate through all positions, followed by
  two complementary orders. For every input the runner compares both SHA-256
  digests against all four published records, then checks the length and
  digest of each program's entire output against the Python oracle.
  Exact output agreement on these data does not establish a formal proof.

## Repeat on x86-64 Linux

Use a clean Mapanare 5.57.0 checkout, Bash, an AVX2-capable CPU,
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
| CSV | 16.88 | 17.05 | 14.34 | 18.07 | 19.34 | 17.88 |
| Random IDs | 81.71 | 82.96 | 81.90 | 94.77 | 77.16 | 69.88 |

The alternate builds compile `mapanare_core.c` with Clang and AVX2 and link
with gold. The archive supplies any remaining runtime symbols. Comparing
these two alternate builds isolates link-time optimization. Comparing
the stock archive against either alternate changes several build settings.
All 96 additional outputs matched. With the alternate LTO build,
self-hosted Mapanare took 14.34 ms on CSV and beat both Rust and
Rattle on six of eight inputs. The two alternate builds had similar sort
times, and both trailed Rust and Rattle on median sort time.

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
| Blur 4K | 5.23 | 8.73 | 12.44 | 4.04 | 1.77 | 1.96 | 1.59 | 1.40 |
| Search 4,096 keys | 28.81 | 29.28 | 30.18 | 30.20 | 22.96 | 23.65 | 23.39 | 22.99 |
| Search 16,777,216 keys | 535.41 | 538.77 | 580.32 | 530.78 | 423.37 | 487.25 | 373.03 | 357.61 |

The first two columns use the standard runtime. The next two link identical
self-hosted IR against a Clang 18 core built at `-O3 -mavx2`. The scalar build
disables explicit SIMD and automatic vectorization throughout the core.
Vectorization reduced median blur time from 12.44 to 4.04 ms. The filter
still trailed both Rust and Rattle. Lookup uses scalar reads. Packing cut
the key storage in half and the larger search took less time than in the
main run. Small searches slowed down, especially for bootstrap.
