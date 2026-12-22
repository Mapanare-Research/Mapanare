"""Exercise a fresh scheduler build even when the optional bridge is unavailable."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from runtime.native import build_native


def test_shared_runtime_loads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not shutil.which(os.environ.get("CC", "cc")):
        pytest.skip("C compiler required for the shared runtime")

    # Use a private output directory. An installed library may be stale or in use.
    native = tmp_path / "native"
    native.mkdir()
    monkeypatch.setattr(build_native, "NATIVE_DIR", native)
    build_native.build()
    shutil.copyfile(Path(__file__).parents[2] / "runtime/native_bridge.py", tmp_path / "bridge.py")

    # A missing symbol or an invalid free must fail this test, even when the
    # rest of the native tests are skipped. Keep any crash in the child process.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import time
import bridge

@bridge.HANDLER_FN
def echo(data, msg, out):
    out[0] = msg
    return 0

agent = bridge.NativeAgent("unread", echo)
agent.spawn()
try:
    assert agent.send(42)
    deadline = time.monotonic() + 5
    while not agent.messages_processed and time.monotonic() < deadline:
        time.sleep(0.001)
    assert agent.messages_processed == 1
finally:
    agent.destroy()  # Leave the integer response in the outbox.
""",
        ],
        cwd=tmp_path,
        check=True,
        timeout=15,
    )


@pytest.mark.skipif(sys.platform != "linux", reason="The Docker images use Linux glibc")
def test_bookworm_runtime_symbols(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Building on a newer runner must not import glibc's C23-only symbols."""
    gcc = shutil.which("gcc")
    if not gcc or not shutil.which("nm") or not shutil.which("make"):
        pytest.skip("GCC, nm and make required")
    probe = subprocess.run(
        [gcc, "-std=gnu2x", "-x", "c", "-fsyntax-only", "-"], input=b"", capture_output=True
    )
    if probe.returncode:
        pytest.skip("GCC must support -std=gnu2x to simulate a C23 default")

    # A real compiler with a C23 default also exercises hosts still using GCC 13.
    wrapper = tmp_path / "gcc"
    wrapper.write_text('#!/bin/sh\nexec "$REAL_GCC" -std=gnu2x "$@"\n')
    wrapper.chmod(0o755)
    monkeypatch.setenv("REAL_GCC", gcc)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("CC", str(wrapper))
    monkeypatch.setattr(build_native, "NATIVE_DIR", tmp_path)
    shared = build_native.build()
    archive = tmp_path / "libmapanare_rt.a"
    subprocess.run(
        ["make", "build-rt", f"RT_OUTPUT={archive}"],
        cwd=Path(__file__).parents[2],
        check=True,
        timeout=120,
    )
    for library in (archive, shared):
        symbols = subprocess.check_output(["nm", "-u", library], text=True)
        assert "__isoc23_" not in symbols, library
