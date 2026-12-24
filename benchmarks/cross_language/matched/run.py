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

from trees import load_pair, native_mir_flags, write_metadata

PIN = "89620a4caf077aabd7fe805491d1100e516b73e4"
RATTLE_SHA = "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0"
HERE = Path(__file__).resolve().parent
PROGRAMS = ["gcc", "clang", "Rattle", "Rust", "Mapanare", "Bootstrap"]
# Added by --baseline: the same two compilers from an earlier checkout.
BASELINE = ["Baseline-Mapanare", "Baseline-Bootstrap"]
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
    # Paired Mapanare runs need no Rattle. The reference data are still checked.
    if args.rattle and sha((args.rattle / "bin/rattle").read_bytes()) != RATTLE_SHA:
        raise RuntimeError("Unexpected Rattle compiler hash")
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
    flag = f"-O{opt}"
    vector = ["-mavx2"] if opt else []
    commands = []
    mnc, runtime, env = "./mnc", "runtime.a", None
    trees = getattr(args, "trees", None)
    if trees and program.removeprefix("Baseline-") in ("Mapanare", "Bootstrap"):
        tree = trees[0] if program.startswith("Baseline-") else trees[1]
        mnc, runtime = f"./{tree.label}/mnc", f"{tree.label}/runtime.a"
        env = tree.env(Path(tree.label).absolute())
    native = program.endswith("Mapanare")
    # Probe before the clock starts. Unsupported requests stop the run here.
    mir = getattr(args, "native_mir", "default")
    mir = native_mir_flags(Path(mnc).absolute(), Path("tasks.mn"), mir) if native else ()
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
        if native:
            commands.append(([mnc, "emit-llvm", "tasks.mn", *mir], ll))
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
                    runtime,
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
                sp.run(cmd, check=True, stdout=stdout, env=env)
        else:
            sp.run(cmd, check=True, stdout=sp.DEVNULL, env=env)
    elapsed = time.monotonic_ns() - start
    if native:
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


def order(i, round=0):
    if len(PROGRAMS) != 6 or round:
        # Eight builds take each position once over eight seeds. Later rounds
        # shift again so that a seed does not always meet the same order.
        offset = (i + 3 * round) % len(PROGRAMS)
        return PROGRAMS[offset:] + PROGRAMS[:offset]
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


def add_baseline(args):
    """Install both checkouts beside the shared inputs and time all eight builds."""
    args.trees = load_pair(args.baseline, args.current)
    for tree in args.trees:
        Path(tree.label).mkdir()
        shutil.copy2(tree.mnc, f"{tree.label}/mnc")
        shutil.copyfile(tree.runtime, f"{tree.label}/runtime.a")
    PROGRAMS.extend(BASELINE)


def run(args):
    if args.baseline:
        add_baseline(args)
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

    write_metadata(
        args.out,
        programs=PROGRAMS,
        native_mir=args.native_mir,
        bootstrap_mir={"dev": "-O0", "release": "-O3"},
        clang={"dev": "-O0", "release": "-O3 -mavx2"},
        rounds=args.rounds,
        mnc_sha256=sha(args.mnc.read_bytes()),
        runtime_sha256=sha(args.runtime.read_bytes()),
        trees={tree.label: tree.identity() for tree in getattr(args, "trees", [])},
    )
    with args.out.open("x", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(
            ["case", "seed_or_trial", "compiler", "position", "ns", "input_sha256", "output_sha256"]
            + ["round"]
        )
        times = {name: [] for name in PROGRAMS}
        for i in range(-1, 0 if args.pilot else 8):
            for pos, name in enumerate(order(i)):
                exe, elapsed = build(args, name, 0, i)
                for case in CASES:
                    measure(exe, case, 17, fixtures[17][case])
                if i >= 0:
                    writer.writerow(["dev", i + 1, name, pos, elapsed, "", "", 1])
                    times[name].append(elapsed)
        if args.pilot:
            print("All development and release pilots passed.")
            return
        output.flush()
        report("dev", times)
        for case in CASES:
            times = {name: [] for name in PROGRAMS}
            for turn in range(args.rounds):
                for i, seed in enumerate(SEEDS):
                    info = fixtures[seed][case]
                    digests = [info["input_sha256"], info["expected"]]
                    for pos, name in enumerate(order(i, turn)):
                        elapsed = measure(binaries[name], case, seed, info)
                        writer.writerow([case, seed, name, pos, elapsed, *digests, turn + 1])
                        times[name].append(elapsed)
                    output.flush()
            report(case, times)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["reference", "rattle", "out"]:
        parser.add_argument("--" + arg, required=True, type=lambda s: Path(s).resolve())
    for arg in ["runtime", "mnc"]:
        parser.add_argument(
            "--" + arg, type=lambda s: Path(s).resolve(), help="default: the one in --current"
        )
    parser.add_argument("--current", type=lambda s: Path(s).resolve(), default=Path.cwd())
    parser.add_argument(
        "--baseline",
        type=lambda s: Path(s).resolve(),
        help="also time both compilers from this built checkout; its version may be the same",
    )
    parser.add_argument("--rounds", type=int, default=1, help="passes over the eight seeds")
    parser.add_argument(
        "--native-mir",
        default="default",
        choices=["default", "0", "1", "2", "3"],
        help="pass -O to native emit-llvm. Stops if that compiler rejects or ignores it",
    )
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--pilot", action="store_true")
    options = parser.parse_args()
    if options.baseline and (options.mnc or options.runtime):
        parser.error("--baseline takes the compiler and runtime from --current")
    options.mnc = options.mnc or options.current / "mapanare/self/mnc-stage1"
    options.runtime = options.runtime or options.current / "runtime/native/libmapanare_rt.a"
    if options.rounds < 1:
        parser.error("--rounds must be positive")
    if (
        sys.byteorder != "little"
        or platform.machine() != "x86_64"
        or options.cpu not in os.sched_getaffinity(0)
    ):
        parser.error("Need x86-64 Linux and an available logical CPU")
    with tempfile.TemporaryDirectory(prefix="mapanare-matched-") as work:
        os.chdir(work)
        run(options)
