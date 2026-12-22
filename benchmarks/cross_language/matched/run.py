"""Run McCandless's five application loops and check full outputs before scoring."""

import argparse
import csv
import hashlib
import os
import platform
import re
import shutil
import statistics
import subprocess as sp
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

PIN = "89620a4caf077aabd7fe805491d1100e516b73e4"
RATTLE_SHA = "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0"
HERE = Path(__file__).resolve().parent
PROGRAMS = ["gcc", "clang", "Rattle", "Rust", "Mapanare", "Bootstrap"]
SEEDS = [101, 202, 303, 404, 505, 606, 707, 808]
CASES = ["csv", "sort", "sorted", "lookup16K", "lookup64M", "blur", "hist", "histSkew"]
HELPERS = ["bench_start", "bench_stop", "bench_read_u32", "bench_write_u32", "bench_write_u8"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def generate(seed):
    # Import the original fixture generator only after checking the checkout.
    sys.path.insert(0, str(Path.cwd()))
    import everyday

    result = {}
    for name in CASES:
        folder = Path(str(seed), name)
        folder.mkdir(parents=True)
        everyday.fixture = folder / "input.bin"
        result[name] = everyday.write(*everyday.make(name, seed, small=seed == 17))
    return seed, result


def prepare(args):
    def git(*options):
        return sp.check_output(["git", "-C", args.reference, *options]).decode().strip()

    if git("rev-parse", "HEAD") != PIN or git("status", "--porcelain", "--untracked-files=no"):
        raise RuntimeError("Expected a clean reference checkout at " + PIN)
    for name in ["everyday.py", "tasks.rs", "tasks.c", "ops.c"]:
        shutil.copyfile(args.reference / "src" / name, name)
    shutil.copyfile(HERE / "tasks.mn", "tasks.mn")
    shutil.copyfile(HERE / "bench.c", "bench.c")
    shutil.copyfile(args.runtime, "runtime.a")
    shutil.copy2(args.mnc, "mnc")
    if sha((args.rattle / "bin/rattle").read_bytes()) != RATTLE_SHA:
        raise RuntimeError("Unexpected Rattle compiler hash")
    # MNC 5.56 does not register extern fn declarations during semantic checking.
    # Supply signatures with non-inlineable bodies, then turn ONLY the five
    # helpers into external declarations with llvm-extract before linking.
    source = Path("tasks.mn").read_text()
    stub = (
        r"\1 { let mut marker: Int = 0\n"
        r" while marker < 1 { marker = marker + 1 }\n return marker\n}"
    )
    adapted, count = re.subn(r'^extern "C" (fn .+)$', stub, source, flags=re.M)
    if count != len(HELPERS):
        raise ValueError("Unexpected FFI declarations")
    Path("native.mn").write_text(adapted)
    sp.run(["clang", "-O2", "-c", "bench.c", "-o", "bench.o"], check=True)
    seeds = [17] if args.pilot else [17, *SEEDS]
    with ProcessPoolExecutor(max_workers=4) as pool:
        fixtures = dict(pool.map(generate, seeds))
    with (args.reference / "results/matched.csv").open() as source_file:
        references = list(csv.DictReader(source_file))
    for seed in seeds[1:]:
        for case, info in fixtures[seed].items():
            ref = [r for r in references if r["case"] == case and int(r["seed"]) == seed]
            if len(ref) != 4 or any(
                r["input_sha256"] != info["input_sha256"] or r["sha"] != info["expected"]
                for r in ref
            ):
                raise RuntimeError(f"Published digest mismatch for {case} {seed}")
    return fixtures


def build(args, program, opt, iteration):
    directory = Path("bin", f"{program}-{opt}-{iteration}").absolute()
    directory.mkdir(parents=True)
    exe = directory / "app"
    ll = directory / "program.ll"
    raw = directory / "raw.ll"
    flag = f"-O{opt}"
    vector = ["-mavx2"] if opt else []
    commands = []
    if program in ("clang", "gcc"):
        commands.append(([program, "-std=c17", flag, *vector, "tasks.c", "-o", exe], None))
    elif program == "Rust":
        features = ["-C", "target-feature=+avx2", "-C", "codegen-units=1"] if opt else []
        commands.append(
            (
                [
                    "rustc",
                    "--edition=2021",
                    "-C",
                    "debuginfo=0",
                    "-C",
                    f"opt-level={opt}",
                    *features,
                    "tasks.rs",
                    "-o",
                    exe,
                ],
                None,
            )
        )
    elif program == "Rattle":
        libs = "core,os,access,heap,global,alloc,std"
        root = args.rattle / "toolchain/root/bazel-out/k8-fastbuild/bin/library"
        commands.append(
            (
                [
                    args.rattle / "bin/rattle",
                    "build",
                    "--unproved",
                    "--crate-name",
                    "app",
                    "--output",
                    exe,
                    "--library-crates",
                    libs,
                    "--threads",
                    "12",
                    *[f"{lib}={root}/{lib}/{lib}.rti" for lib in libs.split(",")],
                    f"app={Path('tasks.rs').resolve()},core,std",
                    *(["-O3"] if opt else []),
                ],
                None,
            )
        )
    else:
        if program == "Mapanare":
            commands.append((["./mnc", "emit-llvm", "native.mn", flag], raw))
            commands.append(
                (
                    [
                        "llvm-extract",
                        "--delete",
                        *["--func=" + h for h in HELPERS],
                        raw,
                        "-S",
                        "-o",
                        ll,
                    ],
                    None,
                )
            )
        else:
            commands.append(
                ([sys.executable, "-m", "mapanare", "emit-llvm", "tasks.mn", flag, "-o", ll], None)
            )
        commands.append(
            (
                [
                    "clang",
                    flag,
                    *vector,
                    ll,
                    "bench.o",
                    "runtime.a",
                    "-lm",
                    "-lpthread",
                    "-ldl",
                    "-o",
                    exe,
                ],
                None,
            )
        )
    start = time.monotonic_ns()
    for cmd, redirect in commands:
        if redirect:
            with redirect.open("wb") as stdout:
                sp.run(cmd, check=True, stdout=stdout)
        else:
            sp.run(cmd, check=True, stdout=sp.DEVNULL)
    elapsed = time.monotonic_ns() - start
    if program == "Mapanare":
        ir = ll.read_text()
        for name in HELPERS:
            if not re.search(r"declare .*@" + name + r"\(", ir):
                raise RuntimeError("Lost external declaration " + name)
    return exe, elapsed


def measure(exe, case, seed, info):
    folder = Path(str(seed), case)
    with (folder / "input.bin").open("rb") as stdin:
        process = sp.run([exe], stdin=stdin, cwd=folder, capture_output=True, timeout=120)
    timing = re.fullmatch(rb"ns=(\d+)\s*", process.stderr)
    digest = sha(process.stdout)
    if (
        process.returncode
        or not timing
        or int(timing[1]) <= 0
        or len(process.stdout) != info["output_bytes"]
        or digest != info["expected"]
    ):
        raise RuntimeError(
            (
                exe,
                case,
                seed,
                process.returncode,
                process.stderr[:400],
                len(process.stdout),
                digest,
                info,
            )
        )
    return int(timing[1])


def order(i):
    # Six positions once, then two complementary orders to balance early/late slots.
    offset = i % len(PROGRAMS) if i < 6 else 2
    items = PROGRAMS[offset:] + PROGRAMS[:offset]
    return items[::-1] if i == 7 else items


def report(label, rows):
    print(
        label,
        " ".join(f"{name} {statistics.median(group) / 1e6:.2f}ms" for name, group in rows.items()),
        flush=True,
    )


def run(args):
    fixtures = prepare(args)
    os.sched_setaffinity(0, {args.cpu})
    print("Prepared and checked inputs. Pinned to", os.sched_getaffinity(0), flush=True)
    binaries = {}
    for program in PROGRAMS:
        exe, _ = build(args, program, 3, 0)
        binaries[program] = exe
        for case in CASES:
            measure(exe, case, 17, fixtures[17][case])
        print("Pilot passed", program, flush=True)

    with args.out.open("x", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(
            ["case", "seed_or_trial", "compiler", "position", "ns", "input_sha256", "output_sha256"]
        )
        times = {name: [] for name in PROGRAMS}
        for i in range(-1, 0 if args.pilot else 8):
            for pos, name in enumerate(order(i)):
                exe, elapsed = build(args, name, 0, i)
                for case in CASES:
                    measure(exe, case, 17, fixtures[17][case])
                if i >= 0:
                    writer.writerow(["dev", i + 1, name, pos, elapsed, "", ""])
                    times[name].append(elapsed)
        if args.pilot:
            print("All development and release pilots passed.")
            return
        output.flush()
        report("dev", times)
        for case in CASES:
            times = {name: [] for name in PROGRAMS}
            for i, seed in enumerate(SEEDS):
                info = fixtures[seed][case]
                for pos, name in enumerate(order(i)):
                    elapsed = measure(binaries[name], case, seed, info)
                    writer.writerow(
                        [case, seed, name, pos, elapsed, info["input_sha256"], info["expected"]]
                    )
                    times[name].append(elapsed)
                output.flush()
            report(case, times)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["reference", "runtime", "mnc", "rattle", "out"]:
        parser.add_argument("--" + arg, required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--pilot", action="store_true")
    options = parser.parse_args()
    if (
        sys.byteorder != "little"
        or platform.machine() != "x86_64"
        or options.cpu not in os.sched_getaffinity(0)
    ):
        parser.error("Need x86-64 Linux and an available logical CPU")
    with tempfile.TemporaryDirectory(prefix="mapanare-matched-") as work:
        os.chdir(work)
        run(options)
