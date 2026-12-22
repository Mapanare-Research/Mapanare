# Mapanare on matched Rattle, Rust and C workloads

This is a local reproduction of the five application kernels in
[Arjay McCandless's comparison](https://github.com/arjaythedev/rattle-rust-c-benchmarks/tree/89620a4caf077aabd7fe805491d1100e516b73e4).
It adds a Mapanare implementation and compares both Mapanare compilers.
The reference project supplies the C and Rust sources, seeded data generator,
Python oracles and recorded hashes. See its [methodology](https://github.com/arjaythedev/rattle-rust-c-benchmarks/blob/89620a4caf077aabd7fe805491d1100e516b73e4/METHODOLOGY.md).

## One local run

Median milliseconds across eight trials on one logical CPU of an AMD Ryzen 9
7950X, Ubuntu 24.04 under WSL2. Lower is faster. All 384 timed application
outputs matched. The 48 development builds were measured separately.

| Workload | Mapanare | Bootstrap | Rust | Rattle | GCC | Clang |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sum 2,097,152 CSV rows | 38.11 | 39.46 | 18.44 | 15.79 | 16.16 | 18.12 |
| Sort 1,048,576 random IDs | 78.98 | 146.16 | 74.74 | 69.79 | 61.61 | 60.58 |
| Sort the same IDs in order | 25.15 | 101.84 | 21.20 | 14.59 | 12.39 | 12.94 |
| Search 4,096 keys | 25.59 | 13.59 | 21.42 | 21.23 | 23.07 | 20.91 |
| Search 16,777,216 keys | 629.46 | 880.36 | 341.14 | 444.22 | 275.95 | 286.08 |
| Blur a 4K grayscale image | 97.35 | 128.54 | 1.75 | 2.14 | 1.67 | 1.45 |
| Count bytes in 64 MiB | 98.64 | 324.24 | 22.86 | 15.88 | 18.35 | 15.06 |
| Count bytes with 93.75% zeros expected | 101.13 | 340.10 | 86.09 | 84.66 | 82.80 | 88.96 |
| Development build | 375.29 | 1780.37 | 409.44 | 27.49 | 274.95 | 202.29 |

- **Mapanare** uses the self-hosted 5.56.0 compiler from commit
  `8a8f3559`. **Bootstrap** uses the Python compiler at the same commit.
  Both emit LLVM IR and link native executables with Clang 18.1.3.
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
- MNC 5.56.0 rejects the five external helper declarations during semantic
  checking. The runner generates temporary signatures with bodies, then
  uses `llvm-extract --delete` to leave just those five external declarations
  in the IR. It checks the declarations before scoring the executable.
  This adaptation preserves the timed algorithm source. Development timing
  includes LLVM extraction and linking, excludes prebuilt libraries and
  the setup of source files. Development binaries run all eight pilot cases.
- The small seed-17 pilots are excluded. Measured seeds are 101 through
  808 in steps of 101. Six builds rotate through all positions, followed by
  two complementary orders. For every input the runner compares both SHA-256
  digests against all four published records, then checks the length and
  digest of each program's entire output against the Python oracle.
  Exact output agreement on these data does not establish a formal proof.

## Repeat on x86-64 Linux

Use a clean Mapanare 5.56.0 checkout at the above commit, with the four
benchmark source files in this directory. Use Bash, an AVX2-capable CPU,
Python 3.12 with the project's compiler dependencies, GNU make, Clang,
LLVM tools including `llvm-extract`, GCC, Rust and a few GiB of temporary
disk space. Set `bench` to the folder containing `run.py` if using the zip.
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
MNC_BUILD_OPT=-O0 python3 scripts/build_stage1.py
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
Each variant and a fresh Rust control occupy all four positions twice.

```bash
python3 "$bench/tune.py" "${common[@]}" --core runtime/native/mapanare_core.c \
    --out "$work/tuned.csv"
```

| Median ms | Stock archive | Clang O3 core | Clang O3 core with LTO | Rust |
| --- | ---: | ---: | ---: | ---: |
| CSV | 35.17 | 32.99 | 39.62 | 17.74 |
| Random IDs | 73.62 | 69.27 | 75.69 | 69.23 |

The alternate builds compile `mapanare_core.c` with Clang and AVX2 and link
with gold. The archive supplies any remaining runtime symbols. Comparing
these two alternate builds isolates link-time optimization. Comparing
the stock archive against either alternate changes several build settings.
All 64 additional outputs matched. The small sort gap between the Clang
core and Rust falls well inside the observed timing variation.
