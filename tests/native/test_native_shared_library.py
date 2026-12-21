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
