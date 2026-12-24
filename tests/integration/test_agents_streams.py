"""Agents and streams run the same on both compilers.

Each program is compiled by the Python compiler (to LLVM at MIR -O0 and -O2,
and to C as ``mapanare run`` does) and by the native compiler, linked against
a runtime built with AddressSanitizer, UndefinedBehaviorSanitizer and
LeakSanitizer, and run. The output must match and the run must be clean; the
C backend never frees memory, so its runs skip the leak check. The programs
stay inside what the Python compiler
supports (see ``_check_agent`` and the stream notes in mapanare/lower.py)
and avoid the Python backend's known leaks: owned lists or strings passed to
a function it cannot prove only reads them, and a temporary list literal
rebuilt on each pass of a loop.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_c, _compile_to_llvm_ir
from mapanare.mir_opt import MIROptLevel

ROOT = Path(__file__).resolve().parents[2]

AGENTS = (
    """
agent Doubler:
    input value: Int
    output result: Int
    fn handle(value: Int) -> Int:
        return value * 2

agent Upper:
    input text: String
    output shout: String
    fn handle(text: String) -> String:
        return text + "!"

agent Half:
    input n: Int
    output total: Float
    fn handle(n: Int) -> Float:
        return float(n) / 2.0

agent Flag:
    input b: Bool
    output s: String
    fn handle(b: Bool) -> String:
        if b: return "yes"
        return "no"

agent Printer:
    input line: String
    fn handle(line: String):
        print("line " + line)

fn ask(d: Doubler, n: Int) -> Int:
    d.value <- n
    return sync d.result

fn spin(h: Half, upto: Int) -> Float:
    let mut last: Float = 0.0
    for i in 0..upto: h.n <- i
    for i in 0..upto: last = sync h.total
    return last

// Releasing the printer at return waits for it to finish its queue.
fn shout_all():
    let p = spawn Printer()
    for w in ["x", "y", "z"]: p.line <- w + "!"

fn main():
    let d = spawn Doubler()
    d.value <- 21
    d.value <- 7
    print(str(sync d.result))
    print(str(sync d.result))
    print(str(ask(d, 50)))
    let u = spawn Upper()
    let mut w: String = "a"
    w = w + "b"
    u.text <- w
    print(sync u.shout)
    u.text <- "c" + str(1)
    print(sync u.shout)
    u.stop()
    let h = spawn Half()
    print(str(spin(h, 1000)))
    for i in 0..3:
        let f = spawn Flag()
        f.b <- i % 2 == 0
        print(sync f.s)
    shout_all()
    print("done")
""",
    "42\n14\n100\nab!\nc1!\n499.5\nyes\nno\nyes\nline x!\nline y!\nline z!\ndone\n",
)

STREAMS = (
    """
fn even(x: Int) -> Bool:
    print("even " + str(x))
    return x % 2 == 0

fn half(x: Int) -> Float = float(x) / 2.0

fn sum(xs: List<Int>) -> Int:
    let mut t = 0
    for x in xs: t = t + x
    return t

fn total(xs: List<Int>) -> Int = stream(xs).fold(0, (acc, x) => acc + x)

fn main():
    // Lazy: take(2) stops pulling once it has 4 and 8, so 5 and 6 are never tested.
    let src: List<Int> = [1, 2, 3, 4, 5, 6]
    let a: List<Int> = stream(src).filter(even).map((x) => x * 2).take(2).collect()
    print(str(len(a)) + " " + str(sum(a)))
    let empty: List<Int> = []
    let e: List<Int> = stream(empty).map((x) => x * 2).collect()
    print(str(len(e)))
    let b: List<Int> = Stream::from([5, 6, 7, 8]).skip(1).take(2).collect()
    print(str(b[0]) + " " + str(b[1]))
    let nums: List<Int> = [4, 5, 6]
    print(str(total(nums)))
    let hs: List<Float> = stream([1, 2, 3]).map(half).collect()
    print(str(hs[0]) + " " + str(hs[2]))
    let flags: List<Bool> = stream([1, 2, 3]).map((x) => x > 1).collect()
    print(str(flags[0]) + " " + str(flags[1]))
    let s = stream([7, 8, 9, 10]).map((x) => x + 1)
    for v in s:
        if v == 9: continue
        if v == 11: break
        print("v " + str(v))
    let mut n = 0
    while n < 3:
        let pair: List<Int> = [n, n + 1]
        let c: List<Int> = stream(pair).map((x) => x * 10).collect()
        print(str(sum(c)))
        n = n + 1
    let mut m: List<Int> = [1, 2, 3]
    print(str(stream(m).map((x) => x + 1).fold(0, (p, q) => p + q)))
    m.push(4)
    print(str(len(m)))
""",
    "even 1\neven 2\neven 3\neven 4\n2 12\n0\n6 7\n15\n0.5 1.5\nfalse true\n"
    "v 8\nv 10\n10\n30\n50\n9\n4\n",
)

CASES = {"agents": AGENTS, "streams": STREAMS}


@pytest.fixture(scope="module")
def sanitized_runtime(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    clang = shutil.which("clang")
    if sys.platform != "linux" or not clang:
        pytest.skip("requires Linux/WSL and clang sanitizers")
    out = tmp_path_factory.mktemp("agent-runtime")
    objects = []
    for name in ("mapanare_core", "mapanare_runtime"):
        obj = out / f"{name}.o"
        run = subprocess.run(
            [
                clang,
                "-O1",
                "-g",
                "-fsanitize=address,undefined",
                "-fno-sanitize-recover=all",
                "-c",
                str(ROOT / f"runtime/native/{name}.c"),
                "-o",
                str(obj),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert run.returncode == 0, run.stderr
        objects.append(obj)
    return objects


def _native_ir(path: Path) -> str:
    compiler = Path(os.environ.get("MAPANARE_TEST_COMPILER", ROOT / "mapanare/self/mnc-stage1"))
    if not compiler.exists():
        pytest.skip("requires the native compiler")
    emitted = subprocess.run(
        [str(compiler), "emit-llvm", str(path)], capture_output=True, text=True, timeout=60
    )
    assert emitted.returncode == 0, emitted.stderr
    return emitted.stdout


_SANITIZE = ["-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]


def _run_c(c_source: str, runtime: list[Path], tmp_path: Path) -> subprocess.CompletedProcess[str]:
    program = tmp_path / "program.c"
    program.write_text(c_source)
    exe = tmp_path / "program"
    built = subprocess.run(
        ["clang", *_SANITIZE, f"-I{ROOT / 'runtime/native'}", str(program)]
        + [*map(str, runtime), "-lm", "-lpthread", "-ldl", "-o", str(exe)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert built.returncode == 0, built.stderr
    return subprocess.run(
        [str(exe)],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0:halt_on_error=1"},
    )


def _run(llvm: str, runtime: list[Path], tmp_path: Path) -> subprocess.CompletedProcess[str]:
    ir = tmp_path / "program.ll"
    ir.write_text(llvm)
    exe = tmp_path / "program"
    linked = subprocess.run(
        [
            "clang",
            "-O1",
            "-g",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            "-Wno-override-module",
            str(ir),
            *map(str, runtime),
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert linked.returncode == 0, linked.stderr
    return subprocess.run(
        [str(exe)],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
    )


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("backend", ["python-O0", "python-O2", "python-C", "native"])
def test_same_output(
    case: str, backend: str, sanitized_runtime: list[Path], tmp_path: Path
) -> None:
    source, expected = CASES[case]
    path = tmp_path / f"{case}.mn"
    path.write_text(source)
    if backend == "python-C":
        run = _run_c(_compile_to_c(source, str(path)), sanitized_runtime, tmp_path)
    elif backend == "native":
        run = _run(_native_ir(path), sanitized_runtime, tmp_path)
    else:
        level = MIROptLevel.O0 if backend == "python-O0" else MIROptLevel.O2
        llvm = _compile_to_llvm_ir(source, str(path), opt_level=level)
        run = _run(llvm, sanitized_runtime, tmp_path)
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == expected
