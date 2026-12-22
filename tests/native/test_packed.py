"""Native packed storage, vector tails and the two compiler ABIs."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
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


def _run(command: list[str], cwd: Path) -> str:
    result = subprocess.run(
        command,
        cwd=cwd,
        text=True,
        capture_output=True,
        timeout=90,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize("scalar", [False, True])
def test_packed_numeric_kernels(tmp_path: Path, scalar: bool) -> None:
    _run(
        [
            "clang",
            "-O2",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            "-no-pie",
            "-ffunction-sections",
            "-Wl,--gc-sections",
            *(["-DMN_PACKED_SCALAR=1"] if scalar else []),
            "-I",
            str(NATIVE),
            str(NATIVE / "mapanare_core.c"),
            str(ROOT / "tests/native/fixtures/packed_numeric.c"),
            "-lm",
            "-o",
            "kernels",
        ],
        tmp_path,
    )
    _run(["./kernels"], tmp_path)


def test_blur_reservation(tmp_path: Path) -> None:
    _run(
        [
            "clang",
            "-O2",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            "-no-pie",
            "-ffunction-sections",
            "-Wl,--gc-sections",
            "-fno-builtin-realloc",
            "-Wl,--wrap=realloc",
            "-pthread",
            "-I",
            str(NATIVE),
            str(NATIVE / "mapanare_core.c"),
            str(ROOT / "tests/native/fixtures/blur_reservation.c"),
            "-lm",
            "-o",
            "reserve",
        ],
        tmp_path,
    )
    _run(["./reserve"], tmp_path)


PROGRAM = """\
import packed {u32_fill, u32_at, u32_sum, u32_add, u32_with, blur3_reserve, blur3_u8}
fn main():
    let a: String = u32_fill(7, 4294967295)
    let b: String = u32_fill(7, 1)
    let c: String = u32_add(a, b)
    let d: String = u32_with(c, 4, 305419896)
    print(len(a))
    print(u32_at(a, 1))
    print(u32_sum(a))
    print(u32_at(c, 4))
    print(u32_at(d, 4))
    print(d.byte_at(16))
    print(u32_sum(d))
    print(u32_at(a, -1))
    print(u32_at(a, 7))
    print(u32_at("abc", 0))
    print(len(u32_fill(-1, 4)))
    print(len(u32_fill(5, 4294967296)))
    print(len(u32_with(a, 7, 1)))
    print(len(u32_add(a, "abcd")))
    let gray: String = blur3_u8("000090000", 3, 3)
    print(gray.byte_at(4))
    print(len(blur3_u8("abc", 10, 5)))
    let pixels: String = read_file("pixels.bin")
    print(blur3_reserve(-1, 13))
    print(blur3_reserve(99, 13))
    let blurred: String = blur3_u8(pixels, 99, 13)
    print(blur3_reserve(0, 0))
    for i in 0..len(blurred):
        print(pixels.byte_at(i))
        print(blurred.byte_at(i))
"""


@pytest.mark.parametrize("compiler", ["bootstrap", "native"])
@pytest.mark.parametrize("opt", ["-O0", "-O3"])
def test_packed_import(tmp_path: Path, compiler: str, opt: str) -> None:
    if not RT.is_file() or (compiler == "native" and not MNC.is_file()):
        pytest.skip("requires a compiled runtime and the selected compiler")
    shutil.copyfile(ROOT / "stdlib/packed.mn", tmp_path / "packed.mn")
    (tmp_path / "program.mn").write_text(PROGRAM, encoding="utf-8")
    # 97 interior columns and 11 rows exercise overlapping SIMD tails
    # and the three remaining rows after two four-row groups.
    w, h = 99, 13
    pixels = bytes((i * 47 + i // 7 + (i // w) * 73) % 256 for i in range(w * h))
    (tmp_path / "pixels.bin").write_bytes(pixels)
    expected = bytearray(pixels)
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            total = sum(sum(pixels[k * w + x - 1 : k * w + x + 2]) for k in range(y - 1, y + 2))
            expected[y * w + x] = total // 9
    cmd = [str(MNC)] if compiler == "native" else [sys.executable, "-m", "mapanare"]
    _run([*cmd, "emit-llvm", "program.mn", "-o", "program.ll", opt], tmp_path)
    _run(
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
        tmp_path,
    )
    output = _run(["./program"], tmp_path)
    values = [int(s) for s in output.splitlines()]
    assert values[: -2 * len(pixels)] == [
        28,
        4294967295,
        30064771065,
        0,
        305419896,
        120,
        305419896,
        -1,
        -1,
        -1,
        0,
        0,
        0,
        0,
        49,
        0,
        0,
        1,
        1,
    ]
    image = values[-2 * len(pixels) :]
    assert bytes(image[::2]) == pixels
    assert bytes(image[1::2]) == expected
