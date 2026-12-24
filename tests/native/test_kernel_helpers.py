"""Differential tests for the runtime's automatic merge and image loop helpers."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("clang"), reason="requires Linux clang"
)
@pytest.mark.parametrize("scalar", [False, True])
def test_kernel_helpers(tmp_path: Path, scalar: bool) -> None:
    native = ROOT / "runtime/native"
    exe = tmp_path / "kernels"
    subprocess.run(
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
            str(native),
            str(native / "mapanare_core.c"),
            str(ROOT / "tests/native/fixtures/auto_kernels.c"),
            "-lm",
            "-lpthread",
            "-o",
            str(exe),
        ],
        check=True,
        timeout=90,
    )
    subprocess.run([exe], check=True, timeout=30)
