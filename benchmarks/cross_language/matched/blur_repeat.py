"""Measure the first and subsequent 4K blur calls across two runtimes.

Run from a Mapanare checkout on Linux x86-64 with AVX2 and GCC, for example

    python3 benchmarks/cross_language/matched/blur_repeat.py \
        --previous ../mapanare-5.59.0 --cpu 14 --out blur-repeat.csv

The two checkouts are called baseline and candidate and may share a version.

Each process makes a first call, two settling calls, then seven measured
repeats on the same input. All calls allocate fresh results and check every
byte outside the timer. The first call has a fresh process, not cold input.
The summary gives each of eight seeds equal weight. This diagnostic isolates
the shared C runtime and is separate from the language comparisons.
"""

import argparse
import csv
import os
import statistics
import subprocess
import tempfile
from pathlib import Path

from trees import load_pair, write_metadata


def measure_blur_versions(previous: Path, current: Path, work: Path, output: Path) -> None:
    builds = {}
    # Only the C runtime is compiled here, so neither tree needs a compiler.
    trees = load_pair(previous, current, native=False)
    versions = {tree.label: tree.version for tree in trees}
    for tree in trees:
        native = tree.path / "runtime/native"
        for mode in ("avx2", "sse2"):
            exe = work / f"blur-{len(builds)}"
            subprocess.run(
                [
                    "gcc",
                    "-O2",
                    "-fPIC",
                    "-ffunction-sections",
                    "-Wl,--gc-sections",
                    *(["-DMN_PACKED_NO_AVX2=1"] if mode == "sse2" else []),
                    "-I",
                    native,
                    native / "mapanare_core.c",
                    Path(__file__).with_suffix(".c"),
                    "-lm",
                    "-o",
                    exe,
                ],
                check=True,
            )
            builds[tree.label, mode] = exe
    write_metadata(output, trees={tree.label: tree.identity() for tree in trees})
    keys = list(builds)
    first: dict[tuple[str, str], list[int]] = {key: [] for key in keys}
    repeated: dict[tuple[str, str], list[float]] = {key: [] for key in keys}
    with output.open("x", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["build", "version", "mode", "seed", "position", "call", "phase", "ns"])
        for trial in range(8):
            seed = 101 * (trial + 1)
            offset = trial % len(keys)
            order = keys[offset:] + keys[:offset]
            if trial >= len(keys):
                order.reverse()
            for pos, key in enumerate(order):
                raw = subprocess.check_output([builds[key], str(seed)], timeout=30)
                ns = [int(v) for v in raw.splitlines()]
                if len(ns) != 10 or min(ns) <= 0:
                    raise RuntimeError(f"Invalid blur measurements for {key}")
                first[key].append(ns[0])
                repeated[key].append(statistics.median(ns[3:]))
                for call, elapsed in enumerate(ns):
                    phase = "first" if call == 0 else "settle" if call < 3 else "repeat"
                    writer.writerow(
                        [key[0], versions[key[0]], key[1], seed, pos, call + 1, phase, elapsed]
                    )
    for key in keys:
        cold = statistics.median(first[key]) / 1e6
        warm = statistics.median(repeated[key]) / 1e6
        print(*key, f"first {cold:.3f} ms, repeated {warm:.3f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--current", type=Path, default=Path.cwd())
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    args = parser.parse_args()
    os.sched_setaffinity(0, {args.cpu})
    with tempfile.TemporaryDirectory(prefix="mapanare-blur-") as temp:
        measure_blur_versions(args.previous, args.current, Path(temp), args.out.resolve())
