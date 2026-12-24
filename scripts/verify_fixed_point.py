#!/usr/bin/env python3
"""Strict Linux/WSL self-host validation; build stage1 first.

Regenerates concatenated source and runtime, checks both compilers, and retains
isolated artifacts plus a manifest under build/fixed-point-* even on failure.

With --update-seed, a run that passes also writes the second compiler's LLVM IR
to bootstrap/seed. Nothing else should write there.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# These must always have a recorded output. Every other fixture with an
# expected file is executed as well.
EXECUTABLE_GOLDENS = (
    "01_hello",
    "02_arithmetic",
    "07_enum_match",
    "11_closure",
    "14_nested_struct",
    "26_generics",
    "28_traits",
    "29_generic_impl",
    "30_nested_generics",
    "31_generic_multi",
    "104_for_continue",
)
SEED = ROOT / "bootstrap/seed"
SEED_TARGETS = {
    "mnc-sysv.ll.gz": "x86_64-unknown-linux-gnu",
    "mnc-win64.ll.gz": "x86_64-w64-windows-gnu",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_checked(command: list[str], output: Path, timeout: int = 300) -> None:
    """Reject nonzero exit even when a crashing compiler wrote valid output."""
    with output.open("wb") as stdout, Path(str(output) + ".stderr").open("wb") as stderr:
        result = subprocess.run(command, cwd=ROOT, stdout=stdout, stderr=stderr, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"exit {result.returncode}: {command!r}; see {output}.stderr")


def validate_ir(path: Path) -> None:
    if not path.is_file() or not path.stat().st_size:
        raise RuntimeError(f"empty or missing LLVM IR: {path}")
    run_checked(["llvm-as", str(path), "-o", os.devnull], path.with_suffix(".validation.log"))


def require_fixed_point(stage2: Path, stage3: Path) -> None:
    if not stage2.read_bytes() or stage2.read_bytes() != stage3.read_bytes():
        raise RuntimeError(f"strict fixed point failed: {stage2} != {stage3}")


def expected_output(name: str) -> Path:
    return ROOT / "tests/integration/expected" / (name + ".expected")


def require_output(actual: Path, expected: Path) -> None:
    """Compare bytes. Leading and trailing whitespace and the final newline count."""
    got, want = actual.read_bytes(), expected.read_bytes()
    if got != want:
        at = next(
            (i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want))
        )
        raise RuntimeError(
            f"wrong executable output: {expected.stem}; first difference at byte {at}: "
            f"got {got[at : at + 40]!r}, expected {want[at : at + 40]!r}; see {actual}"
        )


def check_golden(compiler: Path, directory: Path, runtime: Path, source: Path) -> bool:
    """Compile one program, and run it if its output is recorded."""
    ir = directory / (source.stem + ".ll")
    run_checked([str(compiler), "emit-llvm", str(source)], ir, timeout=60)
    validate_ir(ir)
    expected = expected_output(source.stem)
    if not expected.is_file():
        return False
    executable = directory / source.stem
    libraries = ["-lm", "-lpthread", "-ldl"]
    run_checked(
        ["clang", "-O2", str(ir), str(runtime), *libraries, "-o", str(executable)],
        directory / (source.stem + ".link.log"),
    )
    output = directory / (source.stem + ".stdout")
    run_checked([str(executable)], output, timeout=30)
    require_output(output, expected)
    return True


def check_goldens(compiler: Path, directory: Path, runtime: Path) -> dict[str, int]:
    directory.mkdir()
    sources = sorted((ROOT / "tests/golden").glob("*.mn"))
    if not sources:
        raise RuntimeError("golden corpus is empty")
    recorded = {path.stem for path in (ROOT / "tests/integration/expected").glob("*.expected")}
    unrecorded = set(EXECUTABLE_GOLDENS) - recorded
    if unrecorded:
        raise RuntimeError(f"required fixtures without a recorded output: {sorted(unrecorded)}")
    missing = recorded - {source.stem for source in sources}
    if not recorded or missing:
        raise RuntimeError(f"recorded outputs without a program: {sorted(missing)}")

    def check(source: Path) -> tuple[bool, str]:
        try:
            return check_golden(compiler, directory, runtime, source), ""
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            return False, f"{source.stem}: {error}"

    with ThreadPoolExecutor(max_workers=max(1, (os.cpu_count() or 2) - 2)) as pool:
        results = list(pool.map(check, sources))
    failures = [failure for _, failure in results if failure]
    if failures:
        raise RuntimeError(f"{len(failures)} golden(s) failed:\n" + "\n".join(failures))
    return {"llvm_valid": len(sources), "executed": sum(ran for ran, _ in results)}


def write_seed(compiler: Path, source: Path, work: Path, manifest: dict[str, object]) -> None:
    """Replace the seed with what a verified compiler emits for each target."""
    packed: dict[str, bytes] = {}
    for name, target in SEED_TARGETS.items():
        ir = work / name.removesuffix(".gz")
        run_checked([str(compiler), "emit-llvm", str(source), "--target", target], ir)
        validate_ir(ir)
        # A fixed timestamp keeps the archive reproducible.
        packed[name] = gzip.compress(ir.read_bytes(), compresslevel=9, mtime=0)
    SEED.mkdir(parents=True, exist_ok=True)
    for name, data in packed.items():
        (SEED / name).write_bytes(data)
    sums = {name: hashlib.sha256(data).hexdigest() for name, data in packed.items()}
    (SEED / "SHA256SUMS").write_text(
        "".join(f"{digest}  {name}\n" for name, digest in sorted(sums.items())), newline="\n"
    )
    record = {
        "version": (ROOT / "VERSION").read_text().strip(),
        "files": {name: {"sha256": sums[name], "target": SEED_TARGETS[name]} for name in sums},
        **{
            key: manifest[key]
            for key in (
                "source_sha256",
                "stage2_ir_sha256",
                "runtime_sha256",
                "clang",
                "stage1_goldens",
                "stage2_goldens",
            )
        },
    }
    (SEED / "manifest.json").write_text(json.dumps(record, indent=2) + "\n", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage1", type=Path, default=ROOT / "mapanare/self/mnc-stage1")
    parser.add_argument("--keep", action="store_true", help="artifacts are always retained")
    parser.add_argument(
        "--update-seed", action="store_true", help="write bootstrap/seed after everything passes"
    )
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("requires Linux/WSL and clang/llvm-as")
    (ROOT / "build").mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="fixed-point-", dir=ROOT / "build"))
    print(f"Validation artifacts: {work}", flush=True)
    manifest: dict[str, object] = {"status": "running", "work_dir": str(work)}
    try:
        compiler = args.stage1.resolve()
        if not compiler.is_file():
            raise RuntimeError(f"build stage1 first: {compiler}")
        manifest["source_revision"] = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            text=True,
        ).strip()
        seeds = SEED / "SHA256SUMS"
        manifest["seed_sums"] = seeds.read_text() if seeds.is_file() else None
        manifest["working_tree"] = subprocess.check_output(
            ["git", "status", "--short"],
            cwd=ROOT,
            text=True,
        )
        manifest["stage1_sha256"] = sha256(compiler)
        manifest["clang"] = subprocess.check_output(["clang", "--version"], text=True).splitlines()[
            0
        ]
        source = work / "mnc_all.mn"
        run_checked([sys.executable, "scripts/concat_self.py", str(source)], work / "concat.log")
        manifest["source_sha256"] = sha256(source)
        run_checked(["make", "build-rt"], work / "runtime.log")
        runtime = ROOT / "runtime/native/libmapanare_rt.a"
        manifest["runtime_sha256"] = sha256(runtime)
        print("Checking stage1 goldens and outputs...", flush=True)
        manifest["stage1_goldens"] = check_goldens(compiler, work / "stage1-goldens", runtime)
        stage2 = work / "stage2.ll"
        print("Emitting and compiling stage2...", flush=True)
        run_checked([str(compiler), "emit-llvm", str(source)], stage2)
        validate_ir(stage2)
        stage2_object = work / "stage2.o"
        run_checked(
            ["clang", "-O2", "-c", str(stage2), "-o", str(stage2_object)],
            work / "compile.log",
            1800,
        )
        successor = work / "mnc-stage2"
        # The compiler exports void mn_main(), whereas the application wrapper
        # expects i32. The compiler wrapper also provisions a larger stack.
        run_checked(
            [
                "clang",
                "-O2",
                "mapanare/self/mnc_main.c",
                str(stage2_object),
                str(runtime),
                "-no-pie",
                "-rdynamic",
                "-lm",
                "-lpthread",
                "-ldl",
                "-o",
                str(successor),
            ],
            work / "link.log",
        )
        manifest["stage2_sha256"] = sha256(successor)
        print("Checking stage2 goldens and outputs...", flush=True)
        manifest["stage2_goldens"] = check_goldens(successor, work / "stage2-goldens", runtime)
        stage3 = work / "stage3.ll"
        print("Emitting stage3 and requiring exact equality...", flush=True)
        run_checked([str(successor), "emit-llvm", str(source)], stage3)
        validate_ir(stage3)
        require_fixed_point(stage2, stage3)
        manifest["stage2_ir_sha256"] = sha256(stage2)
        manifest["stage3_ir_sha256"] = sha256(stage3)
        if args.update_seed:
            write_seed(successor, source, work, manifest)
            print(f"Wrote {SEED}", flush=True)
        manifest["status"] = "passed"
        print("PASS: both compilers pass goldens; stage2.ll == stage3.ll", flush=True)
        return 0
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        manifest["status"] = "failed"
        manifest["error"] = str(error)
        print(f"FAIL: {error}", file=sys.stderr, flush=True)
        return 1
    finally:
        (work / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
