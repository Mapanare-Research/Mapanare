"""Measure two released compiler/runtime pairs against identical application inputs."""

import argparse
import csv
import os
import shutil
import subprocess
import tempfile
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

import run


def measure_releases(options) -> None:
    current = options.current
    options.mnc = current / "mapanare/self/mnc-stage1"
    options.runtime = current / "runtime/native/libmapanare_rt.a"
    options.pilot = False
    fixtures = run.prepare(options)
    os.sched_setaffinity(0, {options.cpu})
    builds = []
    versions = set()
    for index, tree in enumerate((options.previous, current)):
        version = (tree / "VERSION").read_text().strip()
        mnc = tree / "mapanare/self/mnc-stage1"
        if version in versions or version not in subprocess.check_output(
            [mnc, "--version"], text=True
        ):
            raise ValueError(f"Expected two distinct release builds, check {tree}")
        versions.add(version)
        shutil.copy2(mnc, "mnc")
        shutil.copyfile(tree / "runtime/native/libmapanare_rt.a", "runtime.a")
        home = Path.cwd() / version
        home.mkdir()
        with patch.dict(
            os.environ,
            HOME=str(home),
            PYTHONPATH=str(tree),
            MAPANARE_FORCE_PYTHON="1",
            MAPANARE_RELEASE="1",
        ):
            for name in ("Mapanare", "Bootstrap"):
                exe, _ = run.build(options, name, 3, index)
                for case in run.CASES:
                    run.measure(exe, case, 17, fixtures[17][case])
                builds.append((version, name, exe))

    with options.out.open("x", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(
            [
                "version",
                "compiler",
                "case",
                "seed",
                "position",
                "ns",
                "input_sha256",
                "output_sha256",
            ]
        )
        for case in run.CASES:
            for i, seed in enumerate(run.SEEDS):
                offset = i % len(builds)
                info = fixtures[seed][case]
                for pos, (version, name, exe) in enumerate(builds[offset:] + builds[:offset]):
                    elapsed = run.measure(exe, case, seed, info)
                    writer.writerow(
                        [
                            version,
                            name,
                            case,
                            seed,
                            pos,
                            elapsed,
                            info["input_sha256"],
                            info["expected"],
                        ]
                    )
            out.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("previous", "reference", "rattle", "out"):
        parser.add_argument("--" + arg, required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--current", type=lambda s: Path(s).resolve(), default=Path.cwd())
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mapanare-runtime-") as work, chdir(work):
        measure_releases(args)
