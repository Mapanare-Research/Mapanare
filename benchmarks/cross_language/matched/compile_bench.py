"""Compare fresh-process LLVM emission on two local Mapanare checkouts.

The checkouts are called baseline and candidate and may carry the same version.
Bootstrap emits at -O0. The native compiler uses its own default MIR setting.
"""

import argparse
import csv
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from trees import load_pair, write_metadata


def measure_compilers(
    previous: Path, current: Path, work: Path, output: Path, trials: int = 8
) -> None:
    source = Path(__file__).with_name("tasks.mn")
    shutil.copyfile(source, work / "tasks.mn")
    configs = []
    trees = load_pair(previous, current)
    for tree in trees:
        home = work / tree.label
        home.mkdir()
        for compiler in ("Mapanare", "Bootstrap"):
            configs.append((tree, tree.env(home), compiler))
    write_metadata(
        output,
        trials=trials,
        native_mir="default",
        bootstrap_mir="-O0",
        trees={tree.label: tree.identity() for tree in trees},
    )

    digests: dict[tuple[str, str], str] = {}
    with output.open("x", newline="") as results:
        writer = csv.writer(results)
        writer.writerow(["build", "version", "compiler", "trial", "position", "ns", "ir_sha256"])
        for trial in range(trials + 1):
            start = trial % len(configs)
            for pos, (tree, env, compiler) in enumerate(configs[start:] + configs[:start]):
                ir = work / f"{trial}-{pos}.ll"
                flags = ["emit-llvm", "tasks.mn"]
                if compiler == "Mapanare":
                    with ir.open("xb") as stream:
                        t0 = time.perf_counter_ns()
                        subprocess.run(
                            [tree.mnc, *flags], env=env, cwd=work, check=True, stdout=stream
                        )
                        elapsed = time.perf_counter_ns() - t0
                else:
                    args = [sys.executable, "-m", "mapanare", *flags, "-O0", "-o", ir.name]
                    t0 = time.perf_counter_ns()
                    subprocess.run(args, env=env, cwd=work, check=True)
                    elapsed = time.perf_counter_ns() - t0
                digest = hashlib.sha256(ir.read_bytes()).hexdigest()
                key = tree.label, compiler
                if not trial:
                    subprocess.run(["llvm-as", ir, "-o", os.devnull], check=True)
                    digests[key] = digest
                else:
                    if digest != digests[key]:
                        raise RuntimeError(f"IR changed across trials for {key}")
                    writer.writerow(
                        [tree.label, tree.version, compiler, trial, pos, elapsed, digest]
                    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--current", type=Path, default=Path.cwd())
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--trials", type=int, default=8, help="after one warm-up")
    args = parser.parse_args()
    os.sched_setaffinity(0, {args.cpu})
    with tempfile.TemporaryDirectory(prefix="mapanare-emit-") as temp:
        measure_compilers(args.previous, args.current, Path(temp), args.out.resolve(), args.trials)
