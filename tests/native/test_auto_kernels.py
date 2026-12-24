"""Exercise guarded LLVM loop kernels from ordinary source with both compilers."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MNC = Path(os.getenv("MAPANARE_TEST_MNC", ROOT / "mapanare/self/mnc-stage1")).resolve()
RT = Path(os.getenv("MAPANARE_TEST_RUNTIME", ROOT / "runtime/native/libmapanare_rt.a")).resolve()
pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("clang"), reason="requires Linux clang"
)

MERGE = """\
fn combine(n: Int, step: Int):
    let mut values: List<Int> = [-7, 4, 9, -8, 3, 9, 7, 8, 11, -1, 8]
    let mut result: List<Int> = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 101]
    let mut start: Int = 0
    while start < n:
        let mut mid: Int = start + step
        if mid > n:
            mid = n
        let mut stop: Int = start + step * 2
        if stop > n:
            stop = n
        let mut a: Int = start
        let mut b: Int = mid
        let mut k: Int = start
        while k < stop:
            let mut pick: Bool = b == stop
            if b < stop && a < mid:
                pick = values[a] <= values[b]
            if pick:
                result[k] = values[a]
                a = a + 1
            else:
                result[k] = values[b]
                b = b + 1
            k = k + 1
        start = stop
    print(start)
    if n > 0:
        for i in 0..12:
            print(result[i])
        for j in 0..11:
            print(values[j])

fn main():
    combine(0, 3)
    combine(11, 3)
"""

BLUR = """\
fn filter_image(cols: Int, rows: Int):
    let image: String = read_file("sample.bin")
    let size: Int = cols * rows
    let mut dst: List<Int> = []
    for i in 0..size:
        dst.push(-17)
    let mut row: Int = 1
    while row < rows - 1:
        let mut col: Int = 1
        while col < cols - 1:
            let at: Int = row * cols + col + 5
            let u = image.byte_at(at-cols-1) + image.byte_at(at-cols) + image.byte_at(at-cols+1)
            let v: Int = image.byte_at(at - 1) + image.byte_at(at) + image.byte_at(at + 1)
            let t = image.byte_at(at+cols-1) + image.byte_at(at+cols) + image.byte_at(at+cols+1)
            dst[at - 5] = (u + v + t) / 9
            col = col + 1
        row = row + 1
    print(row)
    for k in 0..size:
        print(dst[k])

fn main():
    filter_image(2, 5)
    filter_image(3, 3)
    filter_image(67, 8)
"""


def _compile(
    tmp_path: Path, compiler: str, opt: str, source: str, helper: str, eligible: bool
) -> Path:
    if not RT.is_file() or (compiler == "native" and not MNC.is_file()):
        pytest.skip("requires a compiler build and native runtime")
    (tmp_path / "example.mn").write_text(source, encoding="utf8")
    ir = _emit(tmp_path, compiler, opt)
    assert ir.read_text().count(f"call i64 @__mn_vec_{helper}_i64(") == int(eligible), source
    return ir


def _emit(tmp_path: Path, compiler: str, opt: str) -> Path:
    path = tmp_path / "example.mn"
    ir = tmp_path / "example.ll"
    args = ["emit-llvm", path.name, opt]
    if compiler == "native":
        ir.write_bytes(subprocess.check_output([MNC, *args], cwd=tmp_path, timeout=60))
    else:
        subprocess.run(
            [sys.executable, "-m", "mapanare", *args, "-o", ir.name],
            cwd=tmp_path,
            env={**os.environ, "MAPANARE_FORCE_PYTHON": "1", "PYTHONPATH": str(ROOT)},
            check=True,
            timeout=60,
        )
    return ir


def _run(ir: Path, opt: str) -> list[int]:
    subprocess.run(
        [
            "clang",
            opt,
            "-fsanitize=address",
            "-no-pie",
            ir,
            RT,
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            "example",
        ],
        cwd=ir.parent,
        check=True,
        timeout=60,
    )
    result = subprocess.check_output(["./example"], cwd=ir.parent, timeout=15, text=True)
    return [int(x) for x in result.splitlines()]


@pytest.mark.parametrize("compiler", ["bootstrap", "native"])
@pytest.mark.parametrize("opt", ["-O0", "-O3"])
def test_merge(tmp_path: Path, compiler: str, opt: str) -> None:
    ir = _compile(tmp_path, compiler, opt, MERGE, "merge", True)
    # Test just one pass. Both input and scratch list, including its unused
    # tail, and the final counter are observable outside the loop.
    original = [-7, 4, 9, -8, 3, 9, 7, 8, 11, -1, 8]
    assert _run(ir, opt) == [0, 11, *sorted(original[:6]), *sorted(original[6:]), 101, *original]
    # A variable outside the loop is not the one of the same name inside it.
    hidden = MERGE.replace("let mut start", "let mut mid: Int = 17\n    let mut start")
    hidden = hidden.replace("print(start)", "print(start)\n    print(mid)")
    (tmp_path / "example.mn").write_text(hidden, encoding="utf8")
    printed = _run(_emit(tmp_path, compiler, opt), opt)
    assert [printed.pop(3), printed.pop(1)] == [17, 17]
    assert printed == [0, 11, *sorted(original[:6]), *sorted(original[6:]), 101, *original]
    for variant in [
        MERGE.replace("<= values", "< values"),
        MERGE.replace("start: Int = 0", "start: Int = 1"),
        MERGE.replace("b = b + 1", "b = b + 2"),
        MERGE.replace("k = k + 1", "print(a)\n            k = k + 1"),
        MERGE.replace("mid = n", "mid = n - 1"),
        MERGE.replace("result[k] =", "values[k] ="),
        MERGE.replace("let mut mid: Int =", "mid =")
        .replace("let mut start", "let mut mid: Int = 17\n    let mut start")
        .replace("print(start)", "print(start)\n    print(str(mid))"),
    ]:
        _compile(tmp_path, compiler, opt, variant, "merge", False)


@pytest.mark.parametrize("compiler", ["bootstrap", "native"])
@pytest.mark.parametrize("opt", ["-O0", "-O3"])
def test_blur(tmp_path: Path, compiler: str, opt: str) -> None:
    data = bytes((i * 37 + (i >> 2) * 91) % 256 for i in range(67 * 8))
    expected: list[int] = []
    for w, h in ((2, 5), (3, 3), (67, 8)):
        frame = [-17] * (w * h)
        for y in range(1, h - 1):
            for x in range(1, w - 1):
                frame[y * w + x] = (
                    sum(data[j * w + i] for j in range(y - 1, y + 2) for i in range(x - 1, x + 2))
                    // 9
                )
        expected.extend([h - 1, *frame])
    for header, program in [
        (b"head!", BLUR),
        (b"", BLUR.replace("col + 5", "col").replace("at - 5", "at")),
        (b"", BLUR.replace("col + 5", "col + 0").replace("at - 5", "at - 0")),
    ]:
        (tmp_path / "sample.bin").write_bytes(header + data)
        ir = _compile(tmp_path, compiler, opt, program, "blur", True)
        assert _run(ir, opt) == expected

    # A column counter of the same name outside the loops is another variable.
    hidden = BLUR.replace("let mut row", "let mut col: Int = 99\n    let mut row")
    hidden = hidden.replace("print(row)", "print(row)\n    print(col)")
    (tmp_path / "example.mn").write_text(hidden, encoding="utf8")
    (tmp_path / "sample.bin").write_bytes(b"head!" + data)
    printed = _run(_emit(tmp_path, compiler, opt), opt)
    assert [printed[i] for i in (1, 13, 24)] == [99, 99, 99]
    assert [n for i, n in enumerate(printed) if i not in (1, 13, 24)] == expected

    # Neither does a function with the name of the string method.
    named = "fn byte_at(s: String, at: Int) -> Int:\n    return 7\n\n" + BLUR
    (tmp_path / "example.mn").write_text(named, encoding="utf8")
    assert _run(_emit(tmp_path, compiler, opt), opt) == expected

    for variant in [
        BLUR.replace(" / 9", " / 8"),
        BLUR.replace("at+cols-1", "at+cols+1"),
        BLUR.replace("at - 5", "at - 4"),
        BLUR.replace("row: Int = 1", "row: Int = 2"),
        BLUR.replace("row = row + 1", "print(row)\n        row = row + 1"),
        BLUR.replace("let mut col: Int = 1", "col = 1")
        .replace("let mut row", "let mut col: Int = 99\n    let mut row")
        .replace("print(row)", "print(row)\n    print(str(col))"),
    ]:
        _compile(tmp_path, compiler, opt, variant, "blur", False)
