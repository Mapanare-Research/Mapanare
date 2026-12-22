# Mapanare on matched Rattle, Rust and C workloads

This is a local reproduction of the five application kernels in
[Arjay McCandless's comparison](https://github.com/arjaythedev/rattle-rust-c-benchmarks/tree/89620a4caf077aabd7fe805491d1100e516b73e4).
It adds a Mapanare implementation and compares both Mapanare compilers.
The reference project supplies the C and Rust sources, seeded data generator,
Python oracles and recorded hashes. See its [methodology](https://github.com/arjaythedev/rattle-rust-c-benchmarks/blob/89620a4caf077aabd7fe805491d1100e516b73e4/METHODOLOGY.md).

## Mapanare 5.61.0

Open the [interactive report](results/5.61.0/report.html) locally to
compare trials and see paired wins. Download the raw rows for
[the main run](results/5.61.0/all.csv), [sorting](results/5.61.0/sort.csv),
[compiler emission](results/5.61.0/emit.csv), [runtime options](results/5.61.0/tuned.csv),
[packed storage](results/5.61.0/packed.csv), [paired builds](results/5.61.0/dev.csv),
[prepared images](results/5.61.0/reserved.csv) and [repeat builds](results/5.61.0/repeat.csv). The
[earlier results](results/) include 5.56.0 through 5.60.0.

Medians in milliseconds over eight trials per build, pinned to logical CPU 8
on an AMD Ryzen 9 7950X running Ubuntu 24.04 under WSL2. Lower is faster.
All 864 timed application outputs matched the reference. The remaining 160
timings cover 80 development builds and 80 compiler-only runs.

| Median ms | Mapanare | Rust | Rattle |
| --- | ---: | ---: | ---: |
| Sum 2,097,152 CSV rows | 14.45 | 18.10 | 16.07 |
| Sort 1,048,576 random IDs | 7.44 | 12.09 | 63.12 |
| Search 4,096 keys (packed) | 6.06 | 19.98 | 20.44 |
| Search 16,777,216 keys (packed) | 82.39 | 296.56 | 334.54 |
| Blur a 4K image (prepared) | 1.00 | 1.36 | 1.50 |
| Histogram, uniform bytes | 16.61 | 25.72 | 16.73 |
| Histogram, 93.75% zeros expected | 28.23 | 78.38 | 84.50 |
| Development build | 129.66 | 107.63 | 24.07 |

Each task has one Mapanare median, always from the self-hosted compiler.
The search and image rows use the packed library. All languages prepare
image output before starting the timer in this table. The allocating
filter is measured separately below. The sort row uses
`sort_ints`, Rust's `sort_unstable` and Rattle's original merge sort.
The other rows use the original loops. These are implementation choices,
so the tables below also show the unchanged algorithms and both compilers.

Mapanare led both Rust and Rattle on seven of the eight rows above. On the
eight original runtime cases below, it led on five, up from three in
[5.60.0](results/5.60.0/all.csv). Both search loops beat both controls on
all eight seeds with either compiler. The self-hosted large-index loop
fell from 468.85 to 135.25 ms. The bootstrap version fell from 669.38 to
128.91 ms. Neither required a change to the benchmark source.

The prepared filter led on six seeds. Including allocation, it took
2.35 ms and trailed both controls. The uniform histogram margin was
small, with five paired wins. Rattle had the fastest development build.

The comparison uses Linux tool directories on PATH for every language.
The historical 5.60.0 build timings included Windows directories under WSL,
which added time to tool discovery. Use the paired build table below to
isolate version changes. The original-loop table runs the unchanged
[program](tasks.mn). Both compilers can now recognize its search loop
and batch independent queries after checking bounds and ownership.

### Original algorithms, both compilers

| Median ms | Mapanare | Bootstrap | Rust | Rattle | GCC | Clang |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sum 2,097,152 CSV rows | 14.45 | 13.72 | 18.10 | 16.07 | 15.89 | 18.42 |
| Merge sort 1,048,576 random IDs | 73.91 | 83.30 | 70.14 | 64.50 | 60.02 | 59.52 |
| Merge sort ordered IDs | 20.84 | 30.43 | 19.58 | 14.29 | 11.92 | 13.84 |
| Search 4,096 keys | 7.71 | 7.50 | 19.99 | 20.12 | 21.23 | 19.98 |
| Search 16,777,216 keys | 135.25 | 128.91 | 266.75 | 346.57 | 245.99 | 250.31 |
| Blur a 4K image | 34.62 | 34.95 | 1.27 | 1.42 | 1.14 | 0.85 |
| Histogram, uniform bytes | 16.61 | 16.50 | 25.72 | 16.73 | 19.75 | 15.07 |
| Histogram, 93.75% zeros expected | 28.23 | 28.34 | 78.38 | 84.50 | 81.14 | 84.30 |
| Development build | 129.66 | 306.57 | 107.63 | 24.07 | 40.33 | 68.38 |

| Faster than Rust and Rattle | Mapanare | Bootstrap |
| --- | ---: | ---: |
| Sum 2,097,152 CSV rows | 8 / 8 | 8 / 8 |
| Merge sort 1,048,576 random IDs | 0 / 8 | 0 / 8 |
| Merge sort ordered IDs | 0 / 8 | 0 / 8 |
| Search 4,096 keys | 8 / 8 | 8 / 8 |
| Search 16,777,216 keys | 8 / 8 | 8 / 8 |
| Blur a 4K image | 0 / 8 | 0 / 8 |
| Histogram, uniform bytes | 5 / 8 | 4 / 8 |
| Histogram, 93.75% zeros expected | 8 / 8 | 8 / 8 |

A paired win means the executable ran faster than both controls on the
same seed. Median rankings can differ from these counts. Treat small gaps
as uncertain, especially across separate sessions.

### Measurement details

- **Mapanare** uses the self-hosted 5.61.0 compiler. **Bootstrap** uses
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

Use a clean Mapanare 5.61.0 checkout, Bash, an AVX2-capable CPU,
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

## Library sorting

```bash
python3 "$bench/sort_bench.py" "${common[@]}" --sort-module stdlib/sort.mn \
    --out "$work/sort.csv"
```

| Median ms | Mapanare | Bootstrap | Rust stable | Rust unstable | Rust merge | Rattle merge | GCC merge | Clang merge |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Random IDs | 7.44 | 6.90 | 16.18 | 12.09 | 70.57 | 63.12 | 59.66 | 60.29 |
| Ordered IDs | 3.55 | 2.52 | 0.29 | 0.26 | 19.37 | 14.90 | 11.67 | 12.98 |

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

The library sort beat Rust’s unstable sort and Rattle’s reference on
seven of eight random inputs. Rust still led on already ordered inputs.
Mapanare’s unchanged merge sort trailed both controls on both workloads.

## Fresh development builds

| Compiler | 5.60.0 ms | 5.61.0 ms | Time saved | Faster trials |
| --- | ---: | ---: | ---: | ---: |
| Mapanare | 127.66 | 126.34 | 1.0% | 5 / 8 |
| Bootstrap | 303.01 | 297.50 | 1.8% | 4 / 8 |

[The paired test](dev_bench.py) uses the same source, host, tool search path,
CPU affinity and linker commands for both versions. It rotates four builds
through each position twice. Each trial emits LLVM and links a new executable.
After timing, the program must pass all eight pilot inputs. The warm-up is
excluded. These separate trials can differ from the six-language comparison.
The paired changes in full build time were small and inconsistent across
trials. Bootstrap LLVM emission improved more consistently, winning seven
of eight comparisons. Rattle still led on a full development build.

## Compiler startup and LLVM emission

| Compiler | 5.60.0 ms | 5.61.0 ms | Time saved | Faster trials |
| --- | ---: | ---: | ---: | ---: |
| Mapanare | 44.50 | 43.59 | 2.1% | 5 / 8 |
| Bootstrap | 227.79 | 210.95 | 7.4% | 7 / 8 |

[The compiler script](compile_bench.py) uses a separate home directory for
each version, warms each compiler once, then rotates all four builds
through eight fresh processes each. It verifies the warm-up modules with
`llvm-as` and compares each output digest with its own warm-up. Times
include startup, parsing, lowering and writing LLVM at `-O0`. The main
development benchmark also compiles that LLVM and links an executable.

```bash
git worktree add --detach "$work/previous" 34f5317f0c7636ad1415f9384c6b8a339a9fb94a
(
    cd "$work/previous"
    export PYTHONPATH="$PWD"
    make build-rt
    MNC_BUILD_OPT=-Oz bash scripts/rebuild.sh
)
python3 "$bench/dev_bench.py" --reference "$work/ref" --rattle "$work/rattle" --previous "$work/previous" --cpu 8 --out "$work/dev.csv"
python3 "$bench/compile_bench.py" --cpu 8 --previous "$work/previous" --out "$work/emit.csv"
```

### Compiler size and self-compilation

| Stripped Linux compiler | 5.60.0 | 5.61.0 |
| --- | ---: | ---: |
| Python bootstrap | 8.29 MiB | 8.37 MiB |
| Seed bootstrap | 8.10 MiB | 8.19 MiB |

Both builds use `-Oz` and fit within the [10 MiB limit](../../../tests/bench/bench_compile.sh).
The Python bootstrap emitted 893,758 lines of LLVM before compaction.
Both bootstrap paths produced identical LLVM when compiling
the complete Mapanare source. SHA-256 was
`25edd97d9c0289d399efceb86d646c8ce221d898d53a29ffbb35266362e2de44`.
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
| Mapanare | 44.13 | 29.90 | 76.33 |
| Bootstrap | 196.43 | 40.95 | 254.58 |

```bash
python3 "$bench/repeat_bench.py" --cpu 8 --mnc mapanare/self/mnc-stage1 --out "$work/repeat.csv"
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
| CSV | 14.73 | 16.13 | 16.73 | 13.34 | 17.63 | 15.72 |
| Random IDs | 73.90 | 73.44 | 71.85 | 82.49 | 70.15 | 65.07 |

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
| Blur 4K | 2.35 | 2.20 | 12.34 | 1.98 | 1.40 | 1.81 | 1.26 | 1.18 |
| Search 4,096 keys | 6.06 | 5.73 | 22.16 | 3.20 | 19.98 | 20.44 | 21.39 | 20.02 |
| Search 16,777,216 keys | 82.39 | 74.52 | 101.12 | 87.69 | 296.56 | 334.54 | 252.92 | 249.00 |

The first two columns use the standard runtime. The next two link identical
self-hosted LLVM against a Clang 18 core built at `-O3 -mavx2`. The scalar
build disables explicit SIMD and automatic vectorization throughout the
core. All 192 outputs matched.

### 4K blur with prepared output

| Median ms | Mapanare | Bootstrap | Rust | Rattle | GCC | Clang |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 4K, output prepared | 1.00 | 0.87 | 1.36 | 1.50 | 1.16 | 0.88 |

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
medians. Every byte matched on all 320 calls. The [raw data](results/5.61.0/blur-repeat.csv)
also include the settling calls.

| Path | 5.60 first ms | 5.61 first ms | 5.60 repeat ms | 5.61 repeat ms | Faster repeat seeds |
| --- | ---: | ---: | ---: | ---: | ---: |
| AVX2 | 2.879 | 2.947 | 0.769 | 0.774 | 3 / 8 |
| SSE2 | 3.612 | 3.528 | 1.449 | 1.388 | 5 / 8 |
