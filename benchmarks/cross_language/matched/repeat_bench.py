"""Compare uncached and incremental LLVM emission on identical inputs."""

import argparse
import csv
import hashlib
import os
import site
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DRIVER = ROOT / "scripts/incremental_llvm.py"


def measure_repeats(mnc: Path, output: Path, work: Path) -> None:
    source = work / "tasks.mn"
    original = (HERE / source.name).read_bytes()
    env = dict(os.environ, HOME=str(work), PYTHONPATH=str(ROOT), MAPANARE_RELEASE="1")
    env["MAPANARE_FORCE_PYTHON"] = "1"
    env["PYTHONUSERBASE"] = site.getuserbase()
    env.pop("MAPANARE_NO_PARSER_CACHE", None)
    configurations = [
        (compiler, mode)
        for compiler in ("Mapanare", "Bootstrap")
        for mode in ("fresh", "hit", "miss")
    ]
    with output.open("x", newline="") as results:
        writer = csv.writer(results)
        writer.writerow(["compiler", "mode", "trial", "position", "ns", "ir_sha256"])
        for trial in range(9):
            # A comment edit invalidates the whole module but keeps the program
            # and emitted IR unchanged. Verify the digest against a fresh build.
            order = configurations[trial % 6 :] + configurations[: trial % 6]
            if trial == 8:
                order = configurations[1:] + configurations[:1]
                order.reverse()
            seen: dict[str, set[str]] = {}
            for pos, (compiler, mode) in enumerate(order):
                native = compiler == "Mapanare"
                ir = work / f"{trial}-{pos}.ll"
                flags = ["tasks.mn", "-O0"]
                data = original
                if mode == "miss":
                    data += f"\n// Edit {trial}\n".encode()
                source.write_bytes(data)
                if mode == "fresh":
                    if native:
                        # Native emission always uses its default MIR setting.
                        command = [str(mnc), "emit-llvm", flags[0]]
                    else:
                        command = [sys.executable, "-m", "mapanare", "emit-llvm", *flags]
                        command += ["-o", ir.name]
                else:
                    # The native driver uses only the Python standard library.
                    command = [sys.executable, "-S"] if native else [sys.executable]
                    command += [str(DRIVER), *flags, "-o", ir.name, "--cache-dir", "cache"]
                    if native:
                        command += ["--mnc", str(mnc)]
                t0 = time.perf_counter_ns()
                result = subprocess.run(command, cwd=work, env=env, capture_output=True, check=True)
                if native and mode == "fresh":
                    ir.write_bytes(result.stdout)
                elapsed = time.perf_counter_ns() - t0
                if mode != "fresh":
                    expected = "miss" if trial == 0 else mode
                    if f"incremental: {expected}".encode() not in result.stderr:
                        raise RuntimeError(result.stderr.decode(errors="replace"))
                digest = hashlib.sha256(ir.read_bytes()).hexdigest()
                seen.setdefault(compiler, set()).add(digest)
                if not trial:
                    subprocess.run(["llvm-as", ir, "-o", os.devnull], check=True)
                else:
                    writer.writerow([compiler, mode, trial, pos, elapsed, digest])
            if any(len(values) != 1 for values in seen.values()):
                raise RuntimeError(f"Fresh and cached output differed in trial {trial}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mnc", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    options = parser.parse_args()
    os.sched_setaffinity(0, {options.cpu})
    with tempfile.TemporaryDirectory(prefix="mapanare-repeat-") as temp:
        measure_repeats(options.mnc.resolve(), options.out.resolve(), Path(temp))
