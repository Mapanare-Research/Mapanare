"""Verify automatic batched lower bounds and the original scalar fallback."""

import bisect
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

PROGRAM = """\
fn search(n: Int, count: Int):
    let mut keys: List<Int> = []
    let mut targets: List<Int> = []
    let mut out: List<Int> = []
    for i in 0..n:
        keys.push(i / 3 - 17)
    for j in 0..count:
        targets.push(j - 24)
        out.push(-1)
    for q in 0..count:
        let needle: Int = targets[q]
        let mut lo: Int = 0
        let mut hi: Int = n
        while lo < hi:
            let mid: Int = lo + (hi - lo) / 2
            if keys[mid] < needle:
                lo = mid + 1
            else:
                hi = mid
        out[q] = lo
    for k in 0..count:
        print(out[k])

fn main():
    search(1, 0)
    search(0, 40)
    search(17, 4)
    search(190, 135)
"""


@pytest.mark.parametrize("compiler", ["bootstrap", "native"])
@pytest.mark.parametrize("opt", ["-O0", "-O3"])
def test_search_loop(tmp_path: Path, compiler: str, opt: str) -> None:
    if not RT.is_file() or (compiler == "native" and not MNC.is_file()):
        pytest.skip("native compiler and runtime required")
    cmd = [str(MNC)] if compiler == "native" else [sys.executable, "-m", "mapanare"]
    for name, program in [
        ("ordinary", PROGRAM),
        (
            "appended",
            PROGRAM.replace("targets.push", "keys.push").replace("targets[q]", "keys[n + q]"),
        ),
        ("upper", PROGRAM.replace("keys[mid] <", "keys[mid] <=")),
        ("effect", PROGRAM.replace("out[q] = lo", "out[q] = lo\n        print(hi)")),
        ("alias", PROGRAM.replace("out[q] = lo", "targets[q] = lo")),
        ("shifted", PROGRAM.replace("targets[q]", "targets[q + 1]")),
        ("changed", PROGRAM.replace("hi = mid", "hi = mid - 1")),
    ]:
        (tmp_path / "case.mn").write_text(program, encoding="utf-8")
        args = [*cmd, "emit-llvm", "case.mn", opt]
        ll = tmp_path / "case.ll"
        if compiler == "bootstrap":
            subprocess.run([*args, "-o", ll.name], cwd=tmp_path, check=True, timeout=45)
        else:
            ll.write_bytes(subprocess.check_output(args, cwd=tmp_path, timeout=45))
        optimized = name in ("ordinary", "appended")
        assert ("call i64 @__mn_vec_lower_bounds_i64(" in ll.read_text()) == optimized, name
        if not optimized:
            continue
        subprocess.run(
            [
                "clang",
                opt,
                "-no-pie",
                "-fsanitize=address",
                ll.name,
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
        output = subprocess.check_output(["./program"], cwd=tmp_path, text=True, timeout=15)
        expected: list[int] = []
        for n, count in ((1, 0), (0, 40), (17, 4), (190, 135)):
            keys = [i // 3 - 17 for i in range(n)]
            expected.extend(bisect.bisect_left(keys, q - 24) for q in range(count))
        assert [int(value) for value in output.splitlines()] == expected


def test_search_runtime(tmp_path: Path) -> None:
    native = ROOT / "runtime/native"
    subprocess.run(
        [
            "clang",
            "-O2",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=undefined",
            "-ffunction-sections",
            "-Wl,--gc-sections",
            "-I",
            str(native),
            str(native / "mapanare_core.c"),
            str(ROOT / "tests/native/fixtures/auto_search.c"),
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            "fixture",
        ],
        cwd=tmp_path,
        check=True,
        timeout=90,
    )
    subprocess.run(["./fixture"], cwd=tmp_path, check=True, timeout=30)
