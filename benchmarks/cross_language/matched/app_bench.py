"""Build and time the application programs in apps/ with both compilers.

These programs are not used to choose optimizations. Each has an independent
Python version whose output is the reference. A checkout that cannot build a
program, or builds one that prints something else, gets a row that says so.
"""

import argparse
import csv
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from trees import Tree, load_pair, write_metadata

APPS = Path(__file__).with_name("apps")


def build(tree: Tree, compiler: str, app: str, folder: Path) -> Path | None:
    source, ir, exe = APPS / f"{app}.mn", folder / f"{app}.ll", folder / app
    if compiler == "Mapanare":
        command = [tree.mnc, "emit-llvm", source, "-o", ir]
    else:
        command = [sys.executable, "-m", "mapanare", "emit-llvm", source, "-O3", "-o", ir]
    env = tree.env(folder)
    link = ["clang", "-w", "-O3", "-mavx2", ir, tree.runtime, "-lm", "-lpthread", "-ldl", "-o", exe]
    for step in (command, link):
        done = subprocess.run(step, cwd=folder, env=env, capture_output=True, text=True)
        if done.returncode:
            return None
    return exe


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--current", type=lambda s: Path(s).resolve(), default=Path.cwd())
    parser.add_argument("--out", required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--rounds", type=int, default=7, help="after one warm-up")
    options = parser.parse_args()
    trees = load_pair(options.previous, options.current)
    write_metadata(
        options.out, rounds=options.rounds, trees={tree.label: tree.identity() for tree in trees}
    )
    apps = sorted(path.stem for path in APPS.glob("*.mn"))
    os.sched_setaffinity(0, {options.cpu})
    with tempfile.TemporaryDirectory(prefix="mapanare-apps-") as temp:
        wanted, programs = {}, []
        for app in apps:
            reference = [sys.executable, APPS / f"{app}.py"]
            wanted[app] = subprocess.run(reference, capture_output=True, check=True).stdout
            for tree in trees:
                for compiler in ("Mapanare", "Bootstrap"):
                    folder = Path(temp) / f"{app}-{tree.label}-{compiler}"
                    folder.mkdir()
                    programs.append((app, tree, compiler, build(tree, compiler, app, folder)))
        with options.out.open("x", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["app", "build", "compiler", "round", "result", "ns"])
            times: dict[int, list[int]] = {}
            results: dict[int, str] = {}
            for turn in range(options.rounds + 1):
                order = list(range(len(programs)))
                shift = turn % len(order)
                for index in order[shift:] + order[:shift]:
                    app, tree, compiler, exe = programs[index]
                    elapsed, result = 0, "does not build"
                    if exe is not None:
                        start = time.perf_counter_ns()
                        try:
                            done = subprocess.run([exe], capture_output=True, timeout=60)
                        except subprocess.TimeoutExpired:
                            done = None
                        elapsed = time.perf_counter_ns() - start
                        matched = done and done.returncode == 0 and done.stdout == wanted[app]
                        result = "correct" if matched else "wrong"
                    results[index] = result
                    if turn:
                        writer.writerow([app, tree.label, compiler, turn, result, elapsed])
                        times.setdefault(index, []).append(elapsed)
    for index, (app, tree, compiler, _) in enumerate(programs):
        value = f"{statistics.median(times[index]) / 1e6:.1f} ms"
        shown = value if results[index] == "correct" else results[index]
        print(f"{app:<12}{tree.label:<11}{compiler:<11}{shown}")


if __name__ == "__main__":
    main()
