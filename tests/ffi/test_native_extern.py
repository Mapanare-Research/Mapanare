"""Check C declarations with the bootstrap and self-hosted LLVM compilers."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_llvm_ir
from mapanare.parser import parse
from mapanare.semantic import check

ROOT = Path(__file__).resolve().parents[2]
MNC = Path(os.environ.get("MAPANARE_TEST_MNC", ROOT / "mapanare/self/mnc-stage1"))
RUNTIME = Path(os.environ.get("MAPANARE_TEST_RUNTIME", ROOT / "runtime/native/libmapanare_rt.a"))

# Calls precede their declarations to exercise first-pass signature registration.
PROGRAM = """
fn main():
    let result: Int = ffi_sum(ffi_left(), 2)
    ffi_capture(result)

extern "C" fn ffi_left() -> Int
extern "C" fn ffi_sum(a: Int, b: Int) -> Int
extern "C" fn ffi_capture(value: Int)
"""
HELPERS = r"""
#include <stdint.h>
#include <stdio.h>
int64_t ffi_left(void) { return 40; }
int64_t ffi_sum(int64_t a, int64_t b) { return a + b; }
void ffi_capture(int64_t value) { printf("%lld\n", (long long)value); }
"""


def _emit_native(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    if sys.platform != "linux" or not MNC.is_file():
        pytest.skip("requires the Linux self-hosted compiler")
    path = tmp_path / "extern.mn"
    path.write_text(source, encoding="utf-8")
    return subprocess.run(
        [str(MNC), "emit-llvm", str(path)], capture_output=True, text=True, timeout=30
    )


@pytest.mark.parametrize("compiler", ["bootstrap", "native"])
def test_link_external_c_functions(tmp_path: Path, compiler: str) -> None:
    clang = shutil.which("clang")
    if sys.platform != "linux" or not RUNTIME.is_file() or not clang:
        pytest.skip("requires Linux, clang and the static runtime")
    if compiler == "native":
        result = _emit_native(tmp_path, PROGRAM)
        assert result.returncode == 0, result.stderr
        ir = result.stdout
    else:
        ir = _compile_to_llvm_ir(PROGRAM, "extern.mn")
    assert "declare i64 @ffi_left()" in ir
    assert "declare i64 @ffi_sum(i64, i64)" in ir
    assert "declare void @ffi_capture(i64)" in ir

    source = tmp_path / "extern.ll"
    helper = tmp_path / "helper.c"
    binary = tmp_path / "app"
    source.write_text(ir, encoding="utf-8")
    helper.write_text(HELPERS, encoding="utf-8")
    subprocess.run(
        [clang, "-O2", source, helper, RUNTIME, "-lm", "-lpthread", "-ldl", "-o", binary],
        check=True,
        timeout=60,
    )
    assert subprocess.check_output([binary], text=True, timeout=10) == "42\n"


@pytest.mark.parametrize("compiler", ["bootstrap", "native"])
@pytest.mark.parametrize(
    "declaration, call, diagnostic",
    [
        ('extern "C" fn ffi_left() -> Int', "ffi_left(1)", "expects 0 argument"),
        ('extern "C" fn ffi_echo(x: Int) -> Int', "ffi_echo()", "expects 1 argument"),
        ('extern "C" fn ffi_echo(x: Int) -> Int', 'ffi_echo("a")', "expects Int, got String"),
        ('extern "Rust" fn ffi_other()', "print(1)", "Unsupported ABI"),
        ("", "ffi_missing()", "Undefined function 'ffi_missing'"),
    ],
)
def test_extern_errors(
    tmp_path: Path, compiler: str, declaration: str, call: str, diagnostic: str
) -> None:
    source = f"{declaration}\nfn main():\n    {call}\n"
    if compiler == "native":
        result = _emit_native(tmp_path, source)
        assert result.returncode != 0
        assert diagnostic in result.stderr
    else:
        assert any(diagnostic in error.message for error in check(parse(source)))
