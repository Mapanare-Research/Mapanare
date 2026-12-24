"""Separate packed storage and grayscale filter control. See README.md."""

import argparse
import csv
import os
import shutil
import subprocess as sp
import tempfile
from pathlib import Path

import run


def library_comparison(args):
    run.CASES = ["blur"] if args.reserve else ["blur", "lookup16K", "lookup64M"]
    fixtures = run.prepare(args)
    os.sched_setaffinity(0, {args.cpu})
    # Change only the Mapanare application for this separate experiment.
    app = "reserved_blur.mn" if args.reserve else "packed_app.mn"
    shutil.copyfile(run.HERE / app, "tasks.mn")
    shutil.copyfile(args.packed, "packed.mn")
    binaries = {name: run.build(args, name, 3, 0)[0] for name in run.PROGRAMS}
    for name, flags in [
        ("scalar", ["-DMN_PACKED_SCALAR=1", "-fno-vectorize", "-fno-slp-vectorize"]),
        ("simd", []),
    ]:
        # Matched flags, core source, linker and program IR for the scalar/SIMD pair.
        exe = Path(name).absolute()
        sp.run(
            [
                "clang",
                "-O3",
                "-mavx2",
                *flags,
                "-c",
                args.core,
                "-o",
                name + ".o",
            ],
            check=True,
        )
        sp.run(
            [
                "clang",
                "-O3",
                "-mavx2",
                binaries["Mapanare"].parent / "program.ll",
                "bench.o",
                name + ".o",
                "runtime.a",
                "-lm",
                "-lpthread",
                "-ldl",
                "-o",
                exe,
            ],
            check=True,
        )
        binaries[name] = exe
    for case in run.CASES:
        for binary in binaries.values():
            run.measure(binary, case, 17, fixtures[17][case])
    if args.pilot:
        print("All packed pilots passed.")
        return
    with args.out.open("x", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(
            ["case", "seed_or_trial", "compiler", "position", "ns", "input_sha256", "output_sha256"]
        )
        for case in run.CASES:
            times = {key: [] for key in binaries}
            for i, seed in enumerate(run.SEEDS):
                names = list(binaries)
                info = fixtures[seed][case]
                for pos, name in enumerate(names[i:] + names[:i]):
                    elapsed = run.measure(binaries[name], case, seed, info)
                    times[name].append(elapsed)
                    writer.writerow(
                        [case, seed, name, pos, elapsed, info["input_sha256"], info["expected"]]
                    )
                output.flush()
            run.report(case, times)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["reference", "runtime", "mnc", "rattle", "out", "core", "packed"]:
        parser.add_argument("--" + arg, required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument(
        "--reserve", action="store_true", help="Measure blur with output storage prepared up front"
    )
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mapanare-packed-") as work:
        os.chdir(work)
        library_comparison(options)
