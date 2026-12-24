"""Guarded whole-loop reductions on both native backends."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MNC = Path(os.getenv("MAPANARE_TEST_MNC", ROOT / "mapanare/self/mnc-stage1")).resolve()
RT = Path(os.getenv("MAPANARE_TEST_RUNTIME", ROOT / "runtime/native/libmapanare_rt.a")).resolve()

PROGRAM = """\
fn byte_total(data: String, first: Int, stop: Int, initial: Int) -> Int:
    let mut i: Int = first
    let mut total: Int = initial
    while i < stop:
        total = total + data.byte_at(i)
        i = i + 1
    return total + i

fn sum_list(data: List<Int>) -> Int:
    let mut i: Int = 0
    let mut total: Int = 0
    while i < len(data):
        total = total + data[i]
        i = i + 1
    return total

fn main():
    let file: String = read_file("bytes.dat")
    print(byte_total(file, 3, len(file) - 2, 71))
    print(byte_total(file, -2, 7, 9))
    print(byte_total(file, 9, 6, 0))
    print(byte_total(file, 0, len(file) + 1, 0))
    let mut values: List<Int> = []
    for k in 0..261:
        values.push(k - 173)
    print(sum_list(values))
    let mut bins: List<Int> = []
    for k in 0..256:
        bins.push(k)
    let mut pos: Int = 3
    let end: Int = len(file) - 2
    while pos < end:
        let key: Int = file.byte_at(pos)
        bins[key] = bins[key] + 1
        pos = pos + 1
    print(pos)
    for k in 0..256:
        print(bins[k])
"""

UNSAFE = """\
fn main():
    let text: String = read_file("bytes.dat")
    let mut n: Int = len(text)
    let mut total: Int = 0
    let mut i: Int = 0
    while i < n:
        total = total + text.byte_at(i)
        i = i + 2
    let mut j: Int = 0
    while j < n:
        n = n + text.byte_at(j)
        j = j + 1
    let mut k: Int = 0
    while k < n:
        total = total + text.byte_at(k + 1)
        k = k + 1
    let mut bins: List<Int> = []
    for t in 0..256:
        bins.push(t)
    let mut key: Int = 3
    let mut pos: Int = 0
    while pos < n:
        key = text.byte_at(pos)
        bins[key] = bins[key] + 1
        pos = pos + 1
    print(key)
    print(total)
"""


@pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("clang") or not RT.is_file(),
    reason="Linux, clang and runtime required",
)
@pytest.mark.parametrize("compiler", ["bootstrap", "native"])
@pytest.mark.parametrize("opt", ["-O0", "-O3"])
def test_reduction_execution(tmp_path: Path, compiler: str, opt: str) -> None:
    if compiler == "native" and not MNC.is_file():
        pytest.skip("native compiler required")
    command = [str(MNC)] if compiler == "native" else [sys.executable, "-m", "mapanare"]
    for name, program in [("safe", PROGRAM), ("unsafe", UNSAFE)]:
        (tmp_path / (name + ".mn")).write_text(program, encoding="utf-8")
        output_path = tmp_path / (name + ".ll")
        args = [*command, "emit-llvm", name + ".mn", opt]
        if compiler == "native":
            output_path.write_bytes(subprocess.check_output(args, cwd=tmp_path, timeout=45))
        else:
            subprocess.run([*args, "-o", output_path.name], check=True, cwd=tmp_path, timeout=45)
        ir = output_path.read_text(encoding="utf-8")
        if name == "unsafe":
            assert "call i64 @__mn_vec_" not in ir
        else:
            for kind in ("sum_i64", "sum_u8", "hist_u8"):
                assert f"call i64 @__mn_vec_{kind}(" in ir
    subprocess.run(
        [
            "clang",
            opt,
            "-no-pie",
            "-fsanitize=address",
            "safe.ll",
            str(RT),
            "-lm",
            "-ldl",
            "-lpthread",
            "-o",
            "program",
        ],
        cwd=tmp_path,
        check=True,
        timeout=60,
    )
    for size in (18, 36, 37, 38, 1028, 1029, 4374):
        data = bytes((i * 11 + 83) % 256 for i in range(size))
        (tmp_path / "bytes.dat").write_bytes(data)
        output = subprocess.check_output(
            ["./program"],
            cwd=tmp_path,
            text=True,
            timeout=10,
            env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
        )
        expected = [
            sum(data[3:-2]) + 71 + size - 2,
            sum(data[:7]) - 2 + 9 + 7,
            9,
            sum(data) - 1 + size + 1,
            sum(i - 173 for i in range(261)),
            size - 2,
            *(i + data[3:-2].count(i) for i in range(256)),
        ]
        assert [int(v) for v in output.splitlines()] == expected


def test_byte_loop_borrowing_requires_builtin() -> None:
    from mapanare.borrow import runtime_wrapper_borrowers
    from mapanare.lower import lower
    from mapanare.mir import MIRFunction
    from mapanare.parser import parse

    module = lower(parse(PROGRAM))
    assert "byte_total" in runtime_wrapper_borrowers(module)
    module.functions.append(MIRFunction(name="byte_at"))
    assert "byte_total" not in runtime_wrapper_borrowers(module)


@pytest.mark.skipif(sys.platform != "linux" or not MNC.is_file(), reason="native compiler")
def test_native_preserves_generic_length_calls(tmp_path: Path) -> None:
    source = tmp_path / "shadow.mn"
    source.write_text(
        """\
fn len<T>(data: T) -> Int:
    print(77)
    return 3

fn main():
    let text: String = "hello"
    let mut i: Int = 0
    let mut total: Int = 0
    while i < len(text):
        total = total + text.byte_at(i)
        i = i + 1
    print(total)
""",
        encoding="utf-8",
    )
    ir = subprocess.check_output([str(MNC), "emit-llvm", source], text=True, timeout=30)
    assert ir.count("call i64 @len__String(") == 1
    assert "call i64 @__mn_vec_" not in ir
