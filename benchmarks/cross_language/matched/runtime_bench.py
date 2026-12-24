"""Measure two compiler/runtime pairs against identical application inputs.

Both compilers of each checkout build the unchanged tasks.mn. The checkouts are
called baseline and candidate, so they may carry the same version. Four rounds
put every executable in every position for every seed.
"""

import argparse
import csv
import os
import shutil
import statistics
import tempfile
from contextlib import chdir
from pathlib import Path

import run
from trees import load_pair, write_metadata

COMPILERS = ("Mapanare", "Bootstrap")


def summarize(times) -> list[str]:
    """Compare medians and count seeds and rounds in which the candidate won."""
    lines = []
    for case in dict.fromkeys(key[0] for key in times):
        for compiler in COMPILERS:
            old, new = times[case, "baseline", compiler], times[case, "candidate", compiler]
            a, b = statistics.median(old), statistics.median(new)
            wins = sum(y < x for x, y in zip(old, new))
            lines.append(
                f"{case:10} {compiler:10} baseline {a / 1e6:9.3f} ms  candidate {b / 1e6:9.3f} ms"
                f"  time {100 * (b / a - 1):+6.1f}%  faster {wins}/{len(old)}"
            )
    return lines


def measure_trees(options) -> None:
    trees = load_pair(options.previous, options.current)
    options.trees = trees
    options.mnc, options.runtime = trees[1].mnc, trees[1].runtime
    fixtures = run.prepare(options)
    os.sched_setaffinity(0, {options.cpu})
    builds = []
    for tree in trees:
        Path(tree.label).mkdir()
        shutil.copy2(tree.mnc, f"{tree.label}/mnc")
        shutil.copyfile(tree.runtime, f"{tree.label}/runtime.a")
        prefix = "Baseline-" if tree is trees[0] else ""
        for name in COMPILERS:
            exe, _ = run.build(options, prefix + name, 3, 0)
            for case in options.cases:
                run.measure(exe, case, 17, fixtures[17][case])
            builds.append((tree, name, exe))
    if options.pilot:
        print("All four builds passed the pilot inputs.")
        return

    write_metadata(
        options.out,
        rounds=options.rounds,
        native_mir=options.native_mir,
        bootstrap_mir="-O3",
        clang="-O3 -mavx2",
        trees={tree.label: tree.identity() for tree in trees},
        executables={f"{t.label}/{n}": run.sha(exe.read_bytes()) for t, n, exe in builds},
    )
    times = {}
    with options.out.open("x", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(
            ["build", "version", "compiler", "case", "seed", "round", "position", "ns"]
            + ["input_sha256", "output_sha256"]
        )
        for case in options.cases:
            for turn in range(options.rounds):
                for i, seed in enumerate(run.SEEDS):
                    offset = (i + turn) % len(builds)
                    info = fixtures[seed][case]
                    digests = [info["input_sha256"], info["expected"]]
                    for pos, (tree, name, exe) in enumerate(builds[offset:] + builds[:offset]):
                        elapsed = run.measure(exe, case, seed, info)
                        times.setdefault((case, tree.label, name), []).append(elapsed)
                        writer.writerow(
                            [tree.label, tree.version, name, case, seed, turn + 1, pos, elapsed]
                            + digests
                        )
                out.flush()
    print("\n".join(summarize(times)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("previous", "reference", "out"):
        parser.add_argument("--" + arg, required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--rattle", type=lambda s: Path(s).resolve(), help="optional here")
    parser.add_argument("--current", type=lambda s: Path(s).resolve(), default=Path.cwd())
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--cases", nargs="+", choices=run.CASES, default=run.CASES)
    parser.add_argument("--native-mir", default="default", choices=["default", *"0123"])
    parser.add_argument("--pilot", action="store_true", help="build and check, without timing")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    with tempfile.TemporaryDirectory(prefix="mapanare-runtime-") as work, chdir(work):
        measure_trees(args)
