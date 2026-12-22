"""Cross-check the 3×3 filter across available runtime feature sets."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / "runtime/native"


@pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("clang"),
    reason="Linux Clang and sanitizers required",
)
@pytest.mark.parametrize(
    "flags",
    [[], ["-DMN_PACKED_NO_AVX2=1"], ["-DMN_PACKED_SCALAR=1"]],
    ids=["runtime-dispatch", "baseline", "scalar"],
)
def test_blur_dispatch(tmp_path: Path, flags: list[str]) -> None:
    exe = tmp_path / "blur"
    subprocess.run(
        [
            "clang",
            "-O2",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            "-no-pie",
            "-ffunction-sections",
            "-Wl,--gc-sections",
            *flags,
            "-I",
            str(NATIVE),
            str(NATIVE / "mapanare_core.c"),
            str(ROOT / "tests/native/fixtures/blur_dispatch.c"),
            "-lm",
            "-o",
            str(exe),
        ],
        check=True,
        timeout=90,
    )
    subprocess.run([exe], check=True, timeout=30)
