"""Tests for the opt-in incremental LLVM driver on both compiler paths."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DRIVER = ROOT / "scripts/incremental_llvm.py"
MNC = Path(os.getenv("MAPANARE_TEST_MNC", ROOT / "mapanare/self/mnc-stage1")).resolve()


def _emit(folder: Path, *flags: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [
            sys.executable,
            DRIVER,
            "main.mn",
            "--cache-dir",
            "cache",
            "-o",
            "out.ll",
            *flags,
        ],
        cwd=folder,
        capture_output=True,
        timeout=60,
        check=check,
    )


@pytest.mark.parametrize("native", [False, True])
def test_incremental_llvm(tmp_path: Path, native: bool) -> None:
    if native and not MNC.is_file():
        pytest.skip("requires mnc")
    source = tmp_path / "main.mn"
    output = tmp_path / "out.ll"
    code = 'extern "C" fn clock() -> Int\nfn main():\n    print(4828)\n'
    source.write_text(code, encoding="utf-8")
    flags = ["--mnc", str(MNC)] if native else []
    assert b"incremental: miss" in _emit(tmp_path, *flags, "-O0").stderr
    first = output.read_bytes()
    assert b"4828" in first
    output.unlink()
    assert b"incremental: hit" in _emit(tmp_path, *flags, "-O0").stderr
    assert first == output.read_bytes()
    if shutil.which("llvm-as"):
        subprocess.run(["llvm-as", output, "-o", os.devnull], check=True, timeout=30)

    # A truncated artifact must never be replayed on a cache hit.
    (entry,) = (tmp_path / "cache").glob("*.ir")
    entry.write_bytes(entry.read_bytes()[:60])
    assert b"incremental: miss" in _emit(tmp_path, *flags, "-O0").stderr
    assert first == output.read_bytes()

    assert b"incremental: miss" in _emit(tmp_path, *flags, "-O3").stderr
    saved = source.stat()
    source.write_text(code.replace("4828", "9329"), encoding="utf-8")
    os.utime(source, ns=(saved.st_atime_ns, saved.st_mtime_ns))
    assert b"incremental: miss" in _emit(tmp_path, *flags, "-O0").stderr
    second = output.read_bytes()
    assert b"9329" in second and second != first

    source.write_text("fn main():\n    print(unknown_name)\n", encoding="utf-8")
    count = len(list(entry.parent.glob("*.ir")))
    assert _emit(tmp_path, *flags, "-O0", check=False).returncode
    assert output.read_bytes() == second
    assert len(list(entry.parent.glob("*.ir"))) == count


@pytest.mark.parametrize("keyword", ["import", "usa"])
def test_incremental_llvm_imports(tmp_path: Path, keyword: str) -> None:
    (tmp_path / "main.mn").write_text(
        f"{keyword} dependency {{answer}}\nfn main():\n    print(answer())\n",
        encoding="utf-8",
    )
    dep = tmp_path / "dependency.mn"
    for n in [7232, 9423]:
        dep.write_text(f"pub fn answer() -> Int = {n}\n", encoding="utf-8")
        assert b"incremental: bypass" in _emit(tmp_path).stderr
        assert str(n).encode() in (tmp_path / "out.ll").read_bytes()
    assert not (tmp_path / "cache").exists()


@pytest.mark.skipif(os.name == "nt", reason="requires POSIX permissions")
def test_incremental_llvm_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "main.mn").write_text("fn main():\n    print(42)\n", encoding="utf-8")
    compiler = tmp_path / "compiler"
    compiler.write_text("#!/bin/sh\necho 'first'\n", encoding="utf-8")
    compiler.chmod(0o700)
    flags = ["--mnc", str(compiler)]
    assert b"incremental: miss" in _emit(tmp_path, *flags).stderr
    assert b"incremental: hit" in _emit(tmp_path, *flags).stderr
    compiler.write_text("#!/bin/sh\necho 'other'\n", encoding="utf-8")
    assert b"incremental: miss" in _emit(tmp_path, *flags).stderr
    assert (tmp_path / "out.ll").read_bytes() == b"other\n"
    monkeypatch.setenv("MAPANARE_PATH", str(tmp_path))
    assert b"incremental: miss" in _emit(tmp_path, *flags).stderr

    cache = tmp_path / "cache"
    assert not cache.stat().st_mode & 0o077
    cache.chmod(0o755)
    assert b"incremental: bypass" in _emit(tmp_path, *flags).stderr
    cache.rename(tmp_path / "real")
    cache.symlink_to(tmp_path / "real")
    assert b"incremental: bypass" in _emit(tmp_path, *flags).stderr


def test_incremental_llvm_targets(tmp_path: Path) -> None:
    (tmp_path / "main.mn").write_text("fn main():\n    print(42)\n", encoding="utf-8")
    for target, triple in [
        ("x86_64-linux-gnu", b"x86_64-unknown-linux-gnu"),
        ("aarch64-apple-macos", b"aarch64-apple-macos14.0"),
    ]:
        assert b"incremental: miss" in _emit(tmp_path, "--target", target).stderr
        assert triple in (tmp_path / "out.ll").read_bytes()
        assert b"incremental: hit" in _emit(tmp_path, "--target", target).stderr
