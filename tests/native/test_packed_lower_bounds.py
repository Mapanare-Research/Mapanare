"""Packed lower bounds, including compiler ownership of both input buffers."""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
from bisect import bisect_left
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / "runtime/native"
MNC = Path(os.environ.get("MAPANARE_TEST_MNC", ROOT / "mapanare/self/mnc-stage1")).resolve()
RT = Path(os.environ.get("MAPANARE_TEST_RUNTIME", NATIVE / "libmapanare_rt.a")).resolve()
pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("clang"),
    reason="Linux Clang and sanitizers required",
)


def test_packed_lower_bounds(tmp_path: Path) -> None:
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
            str(ROOT / "tests/native/fixtures/packed_lower_bounds.c"),
            "-lm",
            "-o",
            "kernels",
        ],
        cwd=tmp_path,
        check=True,
        timeout=90,
    )
    subprocess.run(["./kernels"], cwd=tmp_path, check=True, timeout=30)


PROGRAM = """\
import packed {u32_lower_bounds, u32_at}

fn main():
    let keys: String = read_file("keys.bin")
    let queries: String = read_file("queries.bin")
    let positions: String = u32_lower_bounds(keys, queries)
    print(len(positions))
    for j in 0..(len(positions) / 4):
        print(u32_at(positions, j))
    print(u32_at(keys, 2))
    print(u32_at(queries, 3))
"""


@pytest.mark.parametrize("compiler", ["bootstrap", "native"])
@pytest.mark.parametrize("opt", ["-O0", "-O3"])
def test_packed_lower_bounds_import(tmp_path: Path, compiler: str, opt: str) -> None:
    if not RT.is_file() or (compiler == "native" and not MNC.is_file()):
        pytest.skip("requires a compiled runtime and the selected compiler")
    shutil.copyfile(ROOT / "stdlib/packed.mn", tmp_path / "packed.mn")
    (tmp_path / "program.mn").write_text(PROGRAM, encoding="utf-8")
    keys = [0, 0, 2, 4, 4, 4, 9, 1 << 31, 0xFFFFFFFF]
    queries = [9, 1, 0x80000000, 0, 4, 2, 0xFFFFFFFF, 6, 3, 0x80000001] * 7
    for name, values in (("keys", keys), ("queries", queries)):
        (tmp_path / f"{name}.bin").write_bytes(struct.pack(f"<{len(values)}I", *values))
    args = ["emit-llvm", "program.mn", opt]
    if compiler == "native":
        ir = subprocess.check_output([str(MNC), *args], cwd=tmp_path, timeout=45)
        (tmp_path / "program.ll").write_bytes(ir)
    else:
        subprocess.run(
            [sys.executable, "-m", "mapanare", *args, "-o", "program.ll"],
            cwd=tmp_path,
            check=True,
            timeout=45,
        )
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
        check=True,
        timeout=60,
    )
    out = subprocess.check_output(
        ["./program"],
        cwd=tmp_path,
        text=True,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
        timeout=10,
    )
    assert list(map(int, out.splitlines())) == [
        len(queries) * 4,
        *(bisect_left(keys, query) for query in queries),
        keys[2],
        queries[3],
    ]
