"""Separate library sorts from the unchanged merge-sort comparison."""

import argparse
import csv
import os
import shutil
import tempfile
from pathlib import Path

import run


def compare_sorts(args: argparse.Namespace) -> None:
    run.CASES = ["sort", "sorted"]
    fixtures = run.prepare(args)
    os.sched_setaffinity(0, {args.cpu})
    shutil.copyfile(run.HERE / "sort_app.mn", "tasks.mn")
    shutil.copyfile(args.sort_module, "sort.mn")
    binaries = {name: run.build(args, name, 3, 0)[0] for name in run.PROGRAMS}

    # Reuse the pinned Rust harness, including the original input, timer
    # and result serializer. Only the integer ordering algorithm changes.
    source = Path("tasks.rs")
    original = source.read_text(encoding="utf-8")
    start = original.index("        let mut width=1usize;")
    end = original.index("    } else if op==3 {", start)
    for variant, method in enumerate(["sort", "sort_unstable"], 1):
        source.write_text(
            original[:start] + f"        data.{method}();\n" + original[end:], encoding="utf-8"
        )
        binaries["Rust-" + method] = run.build(args, "Rust", 3, variant)[0]
    for case in run.CASES:
        for binary in binaries.values():
            run.measure(binary, case, 17, fixtures[17][case])
    if args.pilot:
        print("All sorting pilots passed.")
        return
    with args.out.open("x", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(
            ["case", "seed_or_trial", "compiler", "position", "ns", "input_sha256", "output_sha256"]
        )
        names = list(binaries)
        for case in run.CASES:
            times: dict[str, list[int]] = {name: [] for name in binaries}
            for offset, seed in enumerate(run.SEEDS):
                info = fixtures[seed][case]
                for pos, name in enumerate(names[offset:] + names[:offset]):
                    elapsed = run.measure(binaries[name], case, seed, info)
                    times[name].append(elapsed)
                    writer.writerow(
                        [case, seed, name, pos, elapsed, info["input_sha256"], info["expected"]]
                    )
                output.flush()
            run.report(case, times)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["reference", "runtime", "mnc", "rattle", "out", "sort-module"]:
        parser.add_argument("--" + arg, required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--pilot", action="store_true")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mapanare-sort-") as work:
        os.chdir(work)
        compare_sorts(options)
