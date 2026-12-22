"""Pair Clang builds with and without link-time optimization on the same IR."""

import argparse
import csv
import os
import subprocess as sp
import tempfile
from pathlib import Path

import run


def experiment(args):
    run.CASES = ["csv", "sort"]
    fixtures = run.prepare(args)
    os.sched_setaffinity(0, {args.cpu})
    baseline, _ = run.build(args, "Mapanare", 3, 0)
    variants = {"stock": baseline}
    for name, flags in [("clang", []), ("clang-lto", ["-flto"])]:
        exe = baseline.parent / name
        obj = name + ".o"
        sp.run(
            [
                "clang",
                "-O3",
                "-mavx2",
                "-fPIC",
                *flags,
                '-DMAPANARE_VERSION="5.58.0"',
                "-c",
                args.core,
                "-o",
                obj,
            ],
            check=True,
        )
        sp.run(
            [
                "clang",
                "-O3",
                "-mavx2",
                "-fuse-ld=gold",
                *flags,
                baseline.parent / "program.ll",
                "bench.o",
                obj,
                "runtime.a",
                "-lm",
                "-lpthread",
                "-ldl",
                "-o",
                exe,
            ],
            check=True,
        )
        variants[name] = exe
    for control in ("Rust", "Rattle", "Bootstrap"):
        variants[control], _ = run.build(args, control, 3, 0)
    for case in run.CASES:
        for binary in variants.values():
            run.measure(binary, case, 17, fixtures[17][case])
    if args.pilot:
        print("All tuning pilots passed.")
        return

    with args.out.open("x", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(
            ["case", "seed_or_trial", "compiler", "position", "ns", "input_sha256", "output_sha256"]
        )
        for case in run.CASES:
            times = {key: [] for key in variants}
            for i, seed in enumerate(run.SEEDS):
                info = fixtures[seed][case]
                names = list(variants)
                # Rotate through each position, then add two mirrored orders.
                offset = i if i < len(names) else 2
                order = names[offset:] + names[:offset]
                if i == len(names) + 1:
                    order.reverse()
                for pos, name in enumerate(order):
                    elapsed = run.measure(variants[name], case, seed, info)
                    times[name].append(elapsed)
                    writer.writerow(
                        [case, seed, name, pos, elapsed, info["input_sha256"], info["expected"]]
                    )
                output.flush()
            run.report(case, times)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["reference", "runtime", "mnc", "rattle", "out", "core"]:
        parser.add_argument("--" + arg, required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--pilot", action="store_true")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mapanare-lto-") as work:
        os.chdir(work)
        experiment(options)
