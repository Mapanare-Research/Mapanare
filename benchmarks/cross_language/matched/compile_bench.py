"""Compare fresh-process LLVM emission on two local Mapanare checkouts."""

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


def measure_compilers(previous: Path, current: Path, work: Path, output: Path) -> None:
    source = Path(__file__).with_name("tasks.mn")
    shutil.copyfile(source, work / "tasks.mn")
    configs = []
    for tree in (previous, current):
        version = (tree / "VERSION").read_text().strip()
        home = work / version
        home.mkdir()
        env = dict(os.environ, PYTHONPATH=str(tree), HOME=str(home), MAPANARE_RELEASE="1")
        env.pop("MAPANARE_NO_PARSER_CACHE", None)
        mnc = tree / "mapanare/self/mnc-stage1"
        if version not in subprocess.check_output([mnc, "--version"], text=True, env=env):
            raise ValueError(f"Check the compiler version in {tree}")
        for compiler in ("Mapanare", "Bootstrap"):
            configs.append((version, env, mnc, compiler))

    digests: dict[tuple[str, str], str] = {}
    with output.open("x", newline="") as results:
        writer = csv.writer(results)
        writer.writerow(["version", "compiler", "trial", "position", "ns", "ir_sha256"])
        for trial in range(9):
            start = trial % len(configs)
            for pos, (version, env, mnc, compiler) in enumerate(configs[start:] + configs[:start]):
                ir = work / f"{trial}-{pos}.ll"
                flags = ["emit-llvm", "tasks.mn", "-O0"]
                if compiler == "Mapanare":
                    with ir.open("xb") as stream:
                        t0 = time.perf_counter_ns()
                        subprocess.run([mnc, *flags], env=env, cwd=work, check=True, stdout=stream)
                        elapsed = time.perf_counter_ns() - t0
                else:
                    args = [sys.executable, "-m", "mapanare", *flags, "-o", ir.name]
                    t0 = time.perf_counter_ns()
                    subprocess.run(args, env=env, cwd=work, check=True)
                    elapsed = time.perf_counter_ns() - t0
                digest = hashlib.sha256(ir.read_bytes()).hexdigest()
                key = version, compiler
                if not trial:
                    subprocess.run(["llvm-as", ir, "-o", os.devnull], check=True)
                    digests[key] = digest
                else:
                    if digest != digests[key]:
                        raise RuntimeError(f"IR changed across trials for {key}")
                    writer.writerow([version, compiler, trial, pos, elapsed, digest])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--current", type=Path, default=Path.cwd())
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    args = parser.parse_args()
    os.sched_setaffinity(0, {args.cpu})
    with tempfile.TemporaryDirectory(prefix="mapanare-emit-") as temp:
        measure_compilers(args.previous.resolve(), args.current.resolve(), Path(temp), args.out)
