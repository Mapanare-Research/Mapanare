"""Cross-backend arithmetic checks, including operations discarded by the caller."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_c, _compile_to_llvm_ir
from mapanare.mir_opt import MIROptLevel as OptLevel

NATIVE = Path(__file__).resolve().parents[2] / "runtime" / "native"
ARCHIVE = NATIVE / "libmapanare_rt.a"


@pytest.mark.parametrize("level", [OptLevel.O0, OptLevel.O2])
@pytest.mark.parametrize("backend", ["llvm", "c"])
@pytest.mark.parametrize(
    ("body", "status", "expected"),
    [
        (
            "print(7 / -3)\n    print(-7 % 4)\n    print(7 % -3)\n"
            "    print(-7 / 4)\n    print(9007199254740995 / 3)\n"
            "    print(rem(-7, 4))\n    print(quot(-7, 3))",
            0,
            "-2\n-3\n1\n-1\n3002399751580331\n-3\n-2",
        ),
        ("let unused = 12 / 0", 1, "MN-R0003: integer division by zero"),
        ("let unused = rem(12, 0)", 1, "MN-R0003: integer division by zero"),
        ("let unused = quot(-9223372036854775807 - 1, -1)", 1, "integer division overflow"),
        ("print((-9223372036854775807 - 1) % -1)", 1, "integer division overflow"),
    ],
)
def test_signed_arithmetic(
    tmp_path: Path, level: OptLevel, backend: str, body: str, status: int, expected: str
) -> None:
    source = (
        "pub fn rem(a: Int, b: Int) -> Int:\n    return a % b\n"
        "pub fn quot(a: Int, b: Int) -> Int:\n    return a / b\n"
        f"fn main():\n    {body}\n"
    )
    emit = _compile_to_c if backend == "c" else _compile_to_llvm_ir
    emitted = emit(source, "arithmetic.mn", opt_level=level)
    if backend == "llvm":
        assert "srem i64" in emitted
        assert "sdiv i64" in emitted
        assert emitted.count("define private void @.mn.check.div(") == 1
    clang = shutil.which("clang")
    if not clang or not ARCHIVE.exists() or sys.platform != "linux":
        pytest.skip("v5.54.2 arithmetic execution needs Linux, clang and libmapanare_rt.a")
    src = tmp_path / ("program.c" if backend == "c" else "program.ll")
    src.write_text(emitted, encoding="utf-8")
    exe = tmp_path / "program"
    built = subprocess.run(
        [
            clang,
            f"-O{level.value}",
            "-I",
            str(NATIVE),
            str(src),
            str(ARCHIVE),
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert built.returncode == 0, built.stderr
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=10)
    assert run.returncode == status, (run.stdout, run.stderr)
    if status == 0:
        assert run.stdout.strip() == expected
        assert not run.stderr
    else:
        assert not run.stdout
        assert run.stderr.strip() == f"mapanare panic: {expected}"


def test_float_identities_preserve_nan_and_signed_zero() -> None:
    source = """\
pub fn zero_product(x: Float) -> Float:
    return x * 0.0
pub fn difference(x: Float) -> Float:
    return x - x
pub fn negate(x: Float) -> Float:
    return -x
pub fn unequal(x: Float) -> Bool:
    return x != x
"""
    ir = _compile_to_llvm_ir(source, "floats.mn", opt_level=OptLevel.O2)
    for op in ("fmul double", "fsub double", "fneg double", "fcmp une"):
        assert op in ir
    assert "willreturn" not in ir
