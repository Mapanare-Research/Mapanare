"""Exercise the bootstrap's worker ABI from source through the actual native scheduler."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare import cli
from mapanare.cli import _compile_to_c, _compile_to_llvm_ir
from mapanare.mir_opt import MIROptLevel

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "runtime/native/libmapanare_rt.a"
DOUBLER = (ROOT / "examples/agents/doubler.mn").read_text(encoding="utf-8")

QUEUED = """\
agent Echo:
    input messages: String
    output replies: String
    fn handle(x: String) -> String:
        return x

fn main():
    let e = spawn Echo()
    for i in 0..32:
        e.messages <- "request-" + str(i)
    for i in 0..32:
        let reply = sync e.replies
        print(reply)
    e.messages <- "discard at shutdown"
"""

STORED = """\
agent Echo:
    input messages: String
    output replies: String
    fn handle(x: String) -> String:
        return x

fn main():
    let e = spawn Echo()
    let mut old = "empty"
    for i in 0..4:
        e.messages <- "msg-" + str(i)
        let now = sync e.replies
        print(old)
        old = now
    print(old)
"""

MIXED = """\
agent Positive:
    input values: Float
    output answers: Bool
    fn handle(x: Float) -> Bool:
        return x > 0.0

fn main():
    for i in 0..3:
        let d = spawn Positive()
        d.values <- 1.5
        d.values <- -1.5
        let yes = sync d.answers
        let no = sync d.answers
        print(yes)
        print(no)
"""


def test_bootstrap_run_example(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A fresh source clone can run the example before make build-rt."""
    if sys.platform != "linux" or not (shutil.which("gcc") or shutil.which("clang")):
        pytest.skip("requires a host C compiler on Linux")
    for name in ("core.c", "core.h", "runtime.c", "runtime.h", "platform.h"):
        shutil.copyfile(RUNTIME.parent / f"mapanare_{name}", tmp_path / f"mapanare_{name}")
    monkeypatch.setattr(cli, "_runtime_native_dir", lambda: str(tmp_path))
    with pytest.raises(SystemExit) as status:
        cli._run_c_source(_compile_to_c(DOUBLER, "doubler.mn"), "doubler.mn")
    stdout, stderr = capfd.readouterr()
    assert status.value.code == 0, stderr
    assert stdout == "42\n"


@pytest.mark.parametrize("backend", ["llvm", "c"])
@pytest.mark.parametrize("level", [MIROptLevel.O0, MIROptLevel.O2])
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(DOUBLER, "42\n", id="doubler"),
        pytest.param(QUEUED, "".join(f"request-{i}\n" for i in range(32)), id="fifo"),
        pytest.param(MIXED, "true\nfalse\n" * 3, id="respawn"),
        pytest.param(STORED, "empty\nmsg-0\nmsg-1\nmsg-2\nmsg-3\n", id="stored"),
    ],
)
def test_agent_roundtrip(
    backend: str, source: str, expected: str, level: MIROptLevel, tmp_path: Path
) -> None:
    emit = _compile_to_c if backend == "c" else _compile_to_llvm_ir
    code = emit(source, "agent.mn", opt_level=level)
    if backend == "llvm":
        assert "call ptr @mapanare_agent_new_worker(ptr @__mn_worker_" in code
        assert "call void @mapanare_agent_send_copy(" in code
        assert "call void @mapanare_agent_recv_blocking_copy(" in code
        assert "call void @mapanare_agent_close(" in code
    else:
        assert "mapanare_agent_new_worker(__mn_worker_" in code
        assert "mapanare_agent_send_copy(" in code
        assert "mapanare_agent_recv_blocking_copy(" in code
        assert "mapanare_agent_close(" in code
    clang = shutil.which("clang")
    if not clang or not RUNTIME.is_file() or sys.platform != "linux":
        pytest.skip("agent execution needs Linux, clang and libmapanare_rt.a")
    src = tmp_path / ("agent.c" if backend == "c" else "agent.ll")
    src.write_text(code, encoding="utf-8")
    exe = tmp_path / "agent"
    build = subprocess.run(
        [
            clang,
            f"-O{level.value}",
            "-I",
            str(RUNTIME.parent),
            str(src),
            str(RUNTIME),
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            str(exe),
        ],
        timeout=60,
        capture_output=True,
        text=True,
    )
    assert build.returncode == 0, build.stderr
    result = subprocess.run([str(exe)], timeout=10, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == expected
    assert result.stderr == ""


@pytest.mark.parametrize("backend", ["llvm", "c"])
@pytest.mark.parametrize(
    ("source", "error"),
    [
        (DOUBLER.replace("messages <-", "unknown <-"), "unknown agent input channel"),
        (DOUBLER.replace("sync d.results", "sync d.unknown"), "unknown agent output channel"),
        (DOUBLER.replace("output results: Int", "output results: Bool"), "handle signature"),
        (DOUBLER.replace("fn handle", "fn missing"), "stateless handle method"),
        (
            DOUBLER.split("    d.messages <-")[0].replace("messages: Int", "messages: List<Int>"),
            "channels support",
        ),
    ],
)
def test_invalid_agent_shape(backend: str, source: str, error: str) -> None:
    emit = _compile_to_c if backend == "c" else _compile_to_llvm_ir
    with pytest.raises(ValueError, match=error):
        emit(source, "invalid.mn")


@pytest.mark.parametrize("backend", ["llvm", "c"])
@pytest.mark.parametrize("level", [MIROptLevel.O0, MIROptLevel.O2])
@pytest.mark.parametrize(
    "body",
    [
        """fn make() -> Doubler:
    return spawn Doubler()

fn main():
    let d = make()
    d.messages <- 21
    print(sync d.results)
""",
        """fn make() -> Doubler:
    let d = spawn Doubler()
    let alias = d
    return alias

fn main():
    let d = make()
    d.messages <- 21
    print(sync d.results)
""",
        """fn main():
    let mut old = spawn Doubler()
    for i in 0..3:
        let now = spawn Doubler()
        old.messages <- 21
        print(sync old.results)
        old = now
""",
    ],
    ids=["returned", "returned-alias", "loop-carried"],
)
def test_agent_handle_escape(backend: str, body: str, level: MIROptLevel) -> None:
    source = DOUBLER.split("fn main():")[0] + body
    emit = _compile_to_c if backend == "c" else _compile_to_llvm_ir
    with pytest.raises(ValueError, match="agent handle"):
        emit(source, "escape.mn", opt_level=level)
