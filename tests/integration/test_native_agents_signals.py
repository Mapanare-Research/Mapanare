"""Run the bootstrap fixtures through a freshly built self-hosted compiler."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.integration.test_bootstrap_signals import CASES, NATIVE, ROOT
from tests.llvm.test_agent_roundtrip import DOUBLER, MIXED, QUEUED, STORED

MNC = Path(os.environ.get("MAPANARE_TEST_MNC", ROOT / "mapanare/self/mnc-stage1")).resolve()
RUNTIME = NATIVE / "libmapanare_rt.a"
pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or (not MNC.is_file() and "MAPANARE_TEST_MNC" not in os.environ),
    reason="build mnc-stage1 on Linux/WSL or set MAPANARE_TEST_MNC",
)

RETURNED = DOUBLER.split("fn main")[0] + """fn make() -> Doubler:
    let a = spawn Doubler()
    return a
fn main():
    let d = make()
    d.messages <- 21
    print(sync d.results)
"""
TEXT_SIGNAL = """fn main():
    let mut s = signal("text")
    s.value = s.value + str(1)
    print(s.value)
"""

PROGRAMS = {
    **CASES,
    "doubler": (DOUBLER, "42\n"),
    "queued": (QUEUED, "".join(f"request-{i}\n" for i in range(32))),
    "respawn": (MIXED, "true\nfalse\n" * 3),
    "stored": (STORED, "empty\nmsg-0\nmsg-1\nmsg-2\nmsg-3\n"),
    "returned-agent": (RETURNED, "42\n"),
    "text-signal": (TEXT_SIGNAL, "text1\n"),
}


@pytest.mark.parametrize("case", PROGRAMS)
@pytest.mark.parametrize("opt", ["-O0", "-O2"])
def test_native_agents_signals(case: str, opt: str, tmp_path: Path) -> None:
    clang = shutil.which("clang")
    if not clang or not RUNTIME.is_file():
        pytest.skip("requires clang and make build-rt")
    source, expected = PROGRAMS[case]
    src = tmp_path / "program.mn"
    src.write_text(source, encoding="utf-8")
    emitted = subprocess.run(
        [str(MNC), "emit-llvm", str(src), opt], capture_output=True, text=True, timeout=30
    )
    assert emitted.returncode == 0, emitted.stderr
    ir = tmp_path / "program.ll"
    ir.write_text(emitted.stdout, encoding="utf-8")
    exe = tmp_path / "program"
    linked = subprocess.run(
        [
            clang,
            opt,
            "-fsanitize=address",
            "-no-pie",
            str(ir),
            str(RUNTIME),
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert linked.returncode == 0, linked.stderr
    run = subprocess.run(
        [str(exe)],
        capture_output=True,
        text=True,
        timeout=10,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1:symbolize=0"},
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == expected
    assert not run.stderr


@pytest.mark.parametrize(
    ("source", "error"),
    [
        (DOUBLER.replace("messages <-", "bad <-"), "agent doubler has no input 'bad'"),
        (DOUBLER.replace("sync d.results", "sync d.bad"), "agent doubler has no output 'bad'"),
        (
            DOUBLER.replace("output results: Int", "output results: Bool"),
            "'handle' of agent doubler returns int, but output 'results' is bool",
        ),
        (DOUBLER.replace("fn handle", "fn other"), "handle"),
        (
            "fn main() { let mut s = signal(1)\n s.value = false }",
            "expected int but the value is bool",
        ),
    ],
)
def test_native_rejects_invalid_program(source: str, error: str, tmp_path: Path) -> None:
    src = tmp_path / "invalid.mn"
    src.write_text(source, encoding="utf-8")
    emitted = subprocess.run(
        [str(MNC), "emit-llvm", str(src)], capture_output=True, text=True, timeout=30
    )
    assert emitted.returncode > 0
    assert error in emitted.stderr.lower()
