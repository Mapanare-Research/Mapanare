"""Compare fresh development builds from two checkouts on the same Linux PATH.

The checkouts are called baseline and candidate and may carry the same version.
"""

import argparse
import csv
import os
import tempfile
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

import run
from trees import load_pair, write_metadata


def measure_development_builds(options, work: Path) -> None:
    # Keep imports, grammar caches, executables and runtime archives apart.
    trees = load_pair(options.previous, options.current)
    configs = []
    for tree in trees:
        folder = work / tree.label
        folder.mkdir()
        args = argparse.Namespace(
            reference=options.reference,
            rattle=options.rattle,
            mnc=tree.mnc,
            runtime=tree.runtime,
            native_mir=options.native_mir,
            pilot=True,
        )
        with chdir(folder):
            pilots = run.prepare(args)[17]
        for name in ("Mapanare", "Bootstrap"):
            configs.append((tree, name, folder, args, pilots))

    os.sched_setaffinity(0, {options.cpu})
    write_metadata(
        options.out,
        trials=options.trials,
        native_mir=options.native_mir,
        bootstrap_mir="-O0",
        clang="-O0",
        trees={tree.label: tree.identity() for tree in trees},
    )
    with options.out.open("x", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["build", "version", "compiler", "trial", "position", "ns"])
        for trial in range(options.trials + 1):
            offset = trial % len(configs)
            for pos, item in enumerate(configs[offset:] + configs[:offset]):
                tree, name, folder, args, pilots = item
                with chdir(folder), patch.dict(os.environ, tree.env(folder), clear=True):
                    exe, elapsed = run.build(args, name, 0, trial)
                    for case in run.CASES:
                        run.measure(exe, case, 17, pilots[case])
                if trial:
                    writer.writerow([tree.label, tree.version, name, trial, pos, elapsed])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("previous", "reference", "out"):
        parser.add_argument("--" + arg, required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--rattle", type=lambda s: Path(s).resolve(), help="optional here")
    parser.add_argument("--current", type=lambda s: Path(s).resolve(), default=Path.cwd())
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--trials", type=int, default=8, help="after one warm-up")
    parser.add_argument("--native-mir", default="default", choices=["default", *"0123"])
    with tempfile.TemporaryDirectory(prefix="mapanare-dev-") as temp:
        measure_development_builds(parser.parse_args(), Path(temp))
