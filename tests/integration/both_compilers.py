"""Build and run a program with the Python compiler and with the native one.

Programs may import the standard library. Each is linked against a runtime
built with AddressSanitizer and UndefinedBehaviorSanitizer.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_llvm_ir
from mapanare.mir_opt import MIROptLevel
from mapanare.semantic import SemanticErrors

ROOT = Path(__file__).resolve().parents[2]
BACKENDS = ["python-O0", "python-O2", "native"]
_LEVELS = {"python-O0": MIROptLevel.O0, "python-O2": MIROptLevel.O2}
_SANITIZE = ["-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
_RUNTIME = ("core", "runtime", "io", "db", "html", "gpu", "gpu_builtins")


class Refused(Exception):
    """The compiler rejected the program; the message is what it printed."""


def build_runtime(out: Path) -> list[Path]:
    """Compile the C runtime with sanitizers, or skip where that cannot run."""
    if sys.platform != "linux" or not shutil.which("clang"):
        pytest.skip("requires Linux/WSL and clang sanitizers")

    def compile_one(name: str) -> Path:
        source = ROOT / f"runtime/native/mapanare_{name}.c"
        obj = out / f"{name}.o"
        run = subprocess.run(
            ["clang", *_SANITIZE, "-c", str(source), "-o", str(obj)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert run.returncode == 0, run.stderr
        return obj

    with ThreadPoolExecutor() as pool:
        return list(pool.map(compile_one, _RUNTIME))


def compile_program(backend: str, source: str, folder: Path) -> str:
    """The LLVM IR of ``source``, or ``Refused`` with the compiler's message."""
    path = folder / "program.mn"
    path.write_text(source, encoding="utf-8")
    library = folder / "stdlib"
    if not library.exists():
        library.symlink_to(ROOT / "stdlib")
    if backend != "native":
        try:
            return _compile_to_llvm_ir(source, str(path), opt_level=_LEVELS[backend])
        except SemanticErrors as refused:
            raise Refused("\n".join(error.message for error in refused.errors)) from refused
        except (RuntimeError, ValueError) as refused:
            raise Refused(str(refused)) from refused
    compiler = Path(os.environ.get("MAPANARE_TEST_COMPILER", ROOT / "mapanare/self/mnc-stage1"))
    if not compiler.exists():
        pytest.skip("requires the native compiler")
    emitted = subprocess.run(
        [str(compiler), "emit-llvm", str(path)], capture_output=True, text=True, timeout=60
    )
    if emitted.returncode != 0:
        raise Refused(emitted.stdout + emitted.stderr)
    return emitted.stdout


def link_program(
    program: str, runtime: list[Path], folder: Path, *, language: str = "llvm"
) -> Path:
    """Link LLVM IR, or C if ``language`` says so, against the sanitized runtime."""
    ir = folder / ("program.c" if language == "c" else "program.ll")
    ir.write_text(program, encoding="utf-8")
    exe = folder / "program"
    linked = subprocess.run(
        ["clang", *_SANITIZE, "-Wno-override-module", f"-I{ROOT / 'runtime/native'}", str(ir)]
        + [str(obj) for obj in runtime]
        + ["-lm", "-lpthread", "-ldl", "-o", str(exe)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert linked.returncode == 0, linked.stderr
    return exe


def run_program(
    exe: Path, *, leaks: bool = True, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a linked program. ``leaks`` turns LeakSanitizer on."""
    options = f"detect_leaks={int(leaks)}:halt_on_error=1"
    return subprocess.run(
        [str(exe)],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "ASAN_OPTIONS": options, **(env or {})},
    )
