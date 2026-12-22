"""Signed radix sort, independent results and the LLVM runtime boundary."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_llvm_ir
from mapanare.list_ownership import integer_sort_wrappers
from mapanare.lower import lower
from mapanare.mir import Call, MIRFunction, Return
from mapanare.parser import parse

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / "runtime/native"
SORT = ROOT / "stdlib/sort.mn"
MNC = Path(os.environ.get("MAPANARE_TEST_MNC", ROOT / "mapanare/self/mnc-stage1")).resolve()
RT = Path(os.environ.get("MAPANARE_TEST_RUNTIME", NATIVE / "libmapanare_rt.a")).resolve()
requires_clang = pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("clang"),
    reason="Linux Clang and sanitizers required",
)


def test_sort_wrapper_ownership() -> None:
    source = SORT.read_text(encoding="utf-8")
    module = lower(parse(source))
    assert integer_sort_wrappers(module) == {"__mn_sort_ints", "sort_ints"}
    call, ret = module.functions[0].blocks[0].instructions
    assert isinstance(call, Call) and isinstance(ret, Return)
    ret.val = call.args[0]
    assert integer_sort_wrappers(module) == {"__mn_sort_ints"}
    module.functions.append(MIRFunction(name="__mn_sort_ints"))
    assert not integer_sort_wrappers(module)
    assert not integer_sort_wrappers(lower(parse(source.replace("List<Int>", "List<Float>"))))


def test_user_list_factory_keeps_its_own_calling_convention() -> None:
    source = """\
fn __mn_sort_ints() -> List<Int> = [7, 1]
fn main():
    let values: List<Int> = __mn_sort_ints()
    print(values[0])
"""
    ir = _compile_to_llvm_ir(source, "local.mn")
    assert "call void @__mn_sort_ints(" in ir
    assert ".sort.input" not in ir


@requires_clang
def test_signed_sort_runtime(tmp_path: Path) -> None:
    subprocess.run(
        [
            "clang",
            "-O2",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            "-no-pie",
            "-ffunction-sections",
            "-Wl,--gc-sections",
            "-I",
            str(NATIVE),
            str(NATIVE / "mapanare_core.c"),
            str(ROOT / "tests/native/fixtures/integer_sort.c"),
            "-lm",
            "-o",
            "sort",
        ],
        cwd=tmp_path,
        timeout=90,
        check=True,
    )
    subprocess.run(["./sort"], cwd=tmp_path, timeout=10, check=True)


@requires_clang
@pytest.mark.parametrize("compiler", ["bootstrap", "native"])
@pytest.mark.parametrize("opt", ["-O0", "-O3"])
def test_sort_import(compiler: str, opt: str, tmp_path: Path) -> None:
    if not RT.is_file() or (compiler == "native" and not MNC.is_file()):
        pytest.skip("requires the 5.58.0 compiler and runtime archive")
    shutil.copyfile(SORT, tmp_path / "sort.mn")
    source = """\
import sort {sort_ints}
fn main():
    let mut values: List<Int> = []
    let empty: List<Int> = sort_ints(values)
    print(len(empty))
    for i in 0..67:
        values.push((i * 17) % 23 - 11)
    let mut ordered: List<Int> = sort_ints(values)
    let again: List<Int> = sort_ints(ordered)
    ordered[0] = 45
    print(ordered[0])
    print(values[0])
    for j in 0..len(again):
        print(again[j])
"""
    (tmp_path / "program.mn").write_text(source, encoding="utf-8")
    command = [str(MNC)] if compiler == "native" else [sys.executable, "-m", "mapanare"]
    subprocess.run(
        [*command, "emit-llvm", "program.mn", "-o", "program.ll", opt],
        cwd=tmp_path,
        timeout=30,
        check=True,
    )
    ir = (tmp_path / "program.ll").read_text(encoding="utf-8")
    assert "declare void @__mn_sort_ints(ptr sret(" in ir
    assert "call void @__mn_sort_ints(ptr sret(" in ir
    subprocess.run(
        [
            "clang",
            opt,
            "-fsanitize=address",
            "-no-pie",
            "program.ll",
            str(RT),
            "-lm",
            "-ldl",
            "-lpthread",
            "-o",
            "program",
        ],
        cwd=tmp_path,
        timeout=30,
        check=True,
    )
    out = subprocess.check_output(
        ["./program"],
        cwd=tmp_path,
        text=True,
        timeout=10,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
    )
    expected = sorted((i * 17) % 23 - 11 for i in range(67))
    assert list(map(int, out.splitlines())) == [0, 45, -11, *expected]
