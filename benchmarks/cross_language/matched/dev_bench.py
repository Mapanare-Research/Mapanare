"""Compare fresh development builds from two checkouts on the same Linux PATH."""

import argparse
import csv
import os
import subprocess
import tempfile
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

import run


def measure_development_builds(options, work: Path) -> None:
    # Keep imports, grammar caches, executables and runtime archives version-local.
    configs = []
    versions = set()
    for tree in (options.previous, options.current):
        version = (tree / "VERSION").read_text().strip()
        if version in versions:
            raise ValueError("Expected two distinct versions")
        versions.add(version)
        folder = work / version
        folder.mkdir()
        mnc = tree / "mapanare/self/mnc-stage1"
        if version not in subprocess.check_output([mnc, "--version"], text=True):
            raise ValueError(f"Check compiler version in {tree}")
        args = argparse.Namespace(
            reference=options.reference,
            rattle=options.rattle,
            mnc=mnc,
            runtime=tree / "runtime/native/libmapanare_rt.a",
            pilot=True,
        )
        with chdir(folder):
            pilots = run.prepare(args)[17]
        for name in ("Mapanare", "Bootstrap"):
            configs.append((version, name, folder, tree, args, pilots))

    os.sched_setaffinity(0, {options.cpu})
    with options.out.open("x", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["version", "compiler", "trial", "position", "ns"])
        for trial in range(9):
            offset = trial % len(configs)
            for pos, item in enumerate(configs[offset:] + configs[:offset]):
                version, name, folder, tree, args, pilots = item
                with (
                    chdir(folder),
                    patch.dict(
                        os.environ,
                        HOME=str(folder),
                        PYTHONPATH=str(tree),
                        MAPANARE_FORCE_PYTHON="1",
                        MAPANARE_RELEASE="1",
                    ),
                ):
                    os.environ.pop("MAPANARE_NO_PARSER_CACHE", None)
                    exe, elapsed = run.build(args, name, 0, trial)
                    for case in run.CASES:
                        run.measure(exe, case, 17, pilots[case])
                if trial:
                    writer.writerow([version, name, trial, pos, elapsed])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("previous", "reference", "rattle", "out"):
        parser.add_argument("--" + arg, required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--current", type=lambda s: Path(s).resolve(), default=Path.cwd())
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    with tempfile.TemporaryDirectory(prefix="mapanare-dev-") as temp:
        measure_development_builds(parser.parse_args(), Path(temp))
