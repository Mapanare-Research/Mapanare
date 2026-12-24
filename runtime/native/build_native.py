"""Build the native scheduler and its core dependencies for the ctypes bridge."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

NATIVE_DIR = Path(__file__).parent
SRC = NATIVE_DIR / "mapanare_runtime.c"
CORE_SRC = NATIVE_DIR / "mapanare_core.c"


def _lib_name() -> str:
    """Return the expected shared library file name for the current platform."""
    if platform.system() == "Windows":
        return "mapanare_runtime.dll"
    elif platform.system() == "Darwin":
        return "libmapanare_runtime.dylib"
    else:
        return "libmapanare_runtime.so"


def lib_path() -> Path:
    """Absolute path to the built shared library."""
    return NATIVE_DIR / _lib_name()


def build() -> Path:
    """Compile the native runtime and return the path to the shared library."""
    out = lib_path()
    system = platform.system()

    cc = os.environ.get("CC")
    if system == "Windows" and not cc:
        # The scheduler uses GNU atomic builtins. Prefer a compatible driver
        # when available, including clang-cl with the Visual Studio SDK.
        cc = shutil.which("clang-cl") or shutil.which("clang") or shutil.which("gcc") or "cl"
    if system == "Windows" and cc and Path(cc).stem.lower() in {"cl", "clang-cl"}:
        _build_msvc(out, cc)
    else:
        _build_gcc(out, cc or "cc")

    if not out.exists():
        raise RuntimeError(f"Build failed — {out} not found")
    return out


def _build_msvc(out: Path, cc: str) -> None:
    """Compile using the Visual Studio SDK."""
    flags = ["/nologo", "/std:c11", "/O2", "/LD", "/D_CRT_SECURE_NO_WARNINGS"]
    args = [*flags, str(SRC), str(CORE_SRC), f"/Fe:{out}", "/link", "/DLL", "/IMPLIB:runtime.lib"]
    if Path(cc).stem.lower() == "clang-cl":
        # Clang discovers the Visual Studio SDK independently.
        with tempfile.TemporaryDirectory(dir=out.parent) as work:
            subprocess.run([cc, *args], check=True, cwd=work)
        return

    # Find vcvarsall.bat
    _vs_base = r"C:\Program Files\Microsoft Visual Studio"
    _vs_x86 = r"C:\Program Files (x86)\Microsoft Visual Studio"
    _vc_tail = r"VC\Auxiliary\Build\vcvarsall.bat"
    vs_paths = [
        rf"{_vs_base}\2022\Community\{_vc_tail}",
        rf"{_vs_base}\2022\Professional\{_vc_tail}",
        rf"{_vs_base}\2022\Enterprise\{_vc_tail}",
        rf"{_vs_x86}\2019\Community\{_vc_tail}",
    ]
    vcvars = None
    for vs_path in vs_paths:
        if os.path.exists(vs_path):
            vcvars = vs_path
            break

    if vcvars is None:
        raise RuntimeError("Cannot find vcvarsall.bat — install Visual Studio Build Tools")

    cmd = f'"{vcvars}" x64 && cl {subprocess.list2cmdline(args)}'
    with tempfile.TemporaryDirectory(dir=out.parent) as work:
        subprocess.run(cmd, shell=True, check=True, cwd=work)


def _build_gcc(out: Path, cc: str) -> None:
    """Compile with GCC/Clang."""
    system = platform.system()
    flags = ["-O2", "-dynamiclib" if system == "Darwin" else "-shared"]
    if system != "Windows":
        flags.extend(["-fPIC", "-pthread"])
    if system == "Linux":
        # Match build-rt so recent glibc headers keep Bookworm's strtoll ABI.
        flags.append("-std=gnu17")
        # Catch missing runtime dependencies at link time instead of at CDLL load.
        flags.append("-Wl,-z,defs")

    cmd = [cc, *flags, str(SRC), str(CORE_SRC), "-o", str(out)]
    if system != "Windows":
        cmd.append("-lm")
    subprocess.run(cmd, check=True)


if __name__ == "__main__":
    try:
        p = build()
        print(f"Built: {p}")
    except Exception as e:
        print(f"Build failed: {e}", file=sys.stderr)
        sys.exit(1)
