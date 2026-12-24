"""The acceptance list of the December 2026 language review, in one place.

docs/audits/2026-12-16/reviews/07-coral.md names one small test for each
promise the project makes. Every program here is compiled by the Python
compiler at -O0 and -O2 and by the native compiler, linked against a runtime
with AddressSanitizer and UndefinedBehaviorSanitizer, and run. The last test
installs a package twice; that is the same code for both compilers.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from stdlib import pkg
from tests.integration.both_compilers import (
    BACKENDS,
    ROOT,
    Refused,
    build_runtime,
    compile_program,
    link_program,
    run_program,
)
from tests.integration.test_typed_ai_results import DECODED, PROGRAM, REPLY

DOUBLER = """
agent Doubler:
    input value: Int
    output result: Int
    fn handle(value: Int) -> Int:
        return value * 2
"""

TYPED_AGENT = DOUBLER + """
fn main():
    let d = spawn Doubler()
    d.value <- 21
    d.value <- 7
    print(str(sync d.result))
    print(str(sync d.result))
    d.stop()
"""

STRING_TO_AGENT = DOUBLER + """
fn main():
    let d = spawn Doubler()
    d.value <- "21"
    print(str(sync d.result))
"""

# The queue holds 256 messages, so a sender that did not wait would lose some.
FULL_QUEUE = DOUBLER + """
fn main():
    let d = spawn Doubler()
    for i in 0..1000: d.value <- i
    let mut in_order: Int = 0
    for i in 0..1000:
        let reply: Int = sync d.result
        if reply == i * 2: in_order = in_order + 1
    print(str(in_order))
    d.stop()
"""

# Only the native compiler has try_send and recv_timeout. The first message
# keeps the agent busy while the queue fills up.
REFUSED_WHEN_FULL = """
agent Quiet:
    input ask: Int
    output reply: Int
    fn handle(ask: Int) -> Int:
        return ask

agent Slow:
    input wait: Int
    output done: Int
    fn handle(wait: Int) -> Int:
        let quiet = spawn Quiet()
        match quiet.reply.recv_timeout(wait):
            Some(_) => return 0 - 1
            None => return wait

fn main():
    let slow = spawn Slow()
    slow.wait <- 500
    let mut queued: Int = 0
    for i in 0..300:
        if slow.wait.try_send(0): queued = queued + 1
    print(str(queued >= 255 && queued <= 256))
    let mut sum: Int = 0
    for i in 0..queued + 1:
        let reply: Int = sync slow.done
        sum = sum + reply
    print(str(sum))
    slow.stop()
    print(str(slow.wait.try_send(1)))
"""

# stop() finishes the message in progress and drops the rest of the queue.
SHUTDOWN = """
agent Worker:
    input n: Int
    output seen: Int
    fn handle(n: Int) -> Int:
        print("tick")
        return fib(n)

fn fib(n: Int) -> Int:
    if n < 2: return n
    return fib(n - 1) + fib(n - 2)

fn main():
    let w = spawn Worker()
    w.n <- 10
    print(str(sync w.seen))
    for i in 0..200: w.n <- 27
    w.stop()
    print("stopped")
"""

SIGNAL = """
fn main():
    let mut count = signal(1)
    let twice = signal { count.value * 2 }
    let large = signal { twice.value > 5 }
    print(str(twice.value) + " " + str(large.value))
    count.value = 2
    print(str(twice.value) + " " + str(large.value))
    count.value = 3
    print(str(twice.value) + " " + str(large.value))
"""

ASSIGNED_COMPUTED_SIGNAL = """
fn main():
    let mut count = signal(1)
    let mut twice = signal { count.value * 2 }
    twice.value = 5
    print(str(twice.value))
"""

# Each call of the filter prints, so the output shows how far it was pulled.
STREAM = """
fn even(x: Int) -> Bool:
    print("even " + str(x))
    return x % 2 == 0

fn main():
    let numbers: List<Int> = [1, 2, 3, 4, 5, 6]
    let two: List<Int> = stream(numbers).filter(even).map((x) => x * 2).take(2).collect()
    print(str(len(two)) + ": " + str(two[0]) + " " + str(two[1]))
    let zero: List<Int> = stream(numbers).filter(even).take(0).collect()
    print(str(len(zero)))
    let nothing: List<Int> = []
    let empty: List<Int> = stream(nothing).filter(even).collect()
    print(str(len(empty)))
"""

# The view outlives the tensor it was made from. GRID is the type of a two by
# two tensor, which the two compilers spell differently.
TENSOR_VIEW_OUTLIVES_PARENT = """
fn corner() -> GRID:
    let parent = Tensor<Float>[1.0, 2.0, 3.0, 4.0]
    let view = parent.view([2, 2])
    view[1, 1] = 40.0
    print(str(tensor_get_f64(parent, 3)))
    return view

fn main():
    let kept = corner()
    print(str(tensor_size(kept)))
    print(str(tensor_get_f64(kept, 0)) + " " + str(tensor_get_f64(kept, 3)))
"""

TENSOR_WRONG_SHAPE = """
fn main():
    let t = Tensor<Float>[1.0, 2.0, 3.0]
    let bad = t.SHAPE([2, 2])
    print("not reached " + str(tensor_size(bad)))
"""

TENSOR_GOLDENS = ["97_tensor_view_aliasing", "98_tensor_stepped_slice", "99_tensor_reshape_aliased"]


@pytest.fixture(scope="module")
def runtime(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    return build_runtime(tmp_path_factory.mktemp("acceptance-runtime"))


def _run(backend: str, source: str, runtime: list[Path], folder: Path, **how: object) -> str:
    exe = link_program(compile_program(backend, source, folder), runtime, folder)
    run = run_program(exe, **how)  # type: ignore[arg-type]
    assert run.returncode == 0, run.stdout + run.stderr
    return run.stdout


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (TYPED_AGENT, "42\n14\n"),
        (FULL_QUEUE, "1000\n"),
        (SIGNAL, "2 false\n4 false\n6 true\n"),
        (STREAM, "even 1\neven 2\neven 3\neven 4\n2: 4 8\n0\n0\n"),
    ],
    ids=["typed agent", "full queue", "reactive signal", "lazy stream"],
)
def test_program(
    source: str, expected: str, backend: str, runtime: list[Path], tmp_path: Path
) -> None:
    assert _run(backend, source, runtime, tmp_path) == expected


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize(
    ("source", "complaint"),
    [
        (STRING_TO_AGENT, "cannot send String to input 'value'"),
        (ASSIGNED_COMPUTED_SIGNAL, "'twice' is a computed signal"),
    ],
    ids=["string sent to an Int input", "assignment to a computed signal"],
)
def test_refused_program(source: str, complaint: str, backend: str, tmp_path: Path) -> None:
    with pytest.raises(Refused) as refused:
        compile_program(backend, source, tmp_path)
    assert complaint.lower() in str(refused.value).lower()


def test_full_queue_refuses_try_send(runtime: list[Path], tmp_path: Path) -> None:
    assert _run("native", REFUSED_WHEN_FULL, runtime, tmp_path) == "true\n500\nfalse\n"
    with pytest.raises(Exception, match="not supported by the Python compiler; build with mnc"):
        compile_program("python-O2", REFUSED_WHEN_FULL, tmp_path)


@pytest.mark.parametrize("backend", BACKENDS)
def test_shutdown_is_bounded(backend: str, runtime: list[Path], tmp_path: Path) -> None:
    lines = _run(backend, SHUTDOWN, runtime, tmp_path).splitlines()
    assert lines[:2] == ["tick", "55"]
    assert lines[-1] == "stopped"
    assert lines.count("tick") < 200


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("name", TENSOR_GOLDENS)
def test_tensor_examples(name: str, backend: str, runtime: list[Path], tmp_path: Path) -> None:
    source = (ROOT / f"tests/golden/{name}.mn").read_text(encoding="utf-8")
    expected = source.split("// Expected output:\n")[1].replace("// ", "")
    assert _run(backend, source, runtime, tmp_path) == expected


@pytest.mark.parametrize("backend", BACKENDS)
def test_tensor_ownership(backend: str, runtime: list[Path], tmp_path: Path) -> None:
    grid = "Tensor<Float>" if backend == "native" else "Tensor<Float>[2, 2]"
    source = TENSOR_VIEW_OUTLIVES_PARENT.replace("GRID", grid)
    # The Python compiler never frees a tensor that a function returned.
    leaks = backend == "native"
    assert _run(backend, source, runtime, tmp_path, leaks=leaks) == "40\n4\n1 40\n"
    for method in ("view", "reshape"):
        source = TENSOR_WRONG_SHAPE.replace("SHAPE", method)
        exe = link_program(compile_program(backend, source, tmp_path), runtime, tmp_path)
        run = run_program(exe)
        assert run.returncode != 0 and run.stdout == ""
        assert f"cannot {method} size 3 as size 4" in run.stderr


@pytest.mark.parametrize("backend", BACKENDS)
def test_typed_ai_result(backend: str, runtime: list[Path], tmp_path: Path) -> None:
    exe = link_program(compile_program(backend, PROGRAM, tmp_path), runtime, tmp_path)
    fixture = tmp_path / "reply.txt"
    env = {"MAPANARE_AI_PROVIDER": "fixture", "MAPANARE_AI_FIXTURE": str(fixture)}
    replies = {
        REPLY: DECODED,
        REPLY.split('"risk"')[0]: "the JSON object in the reply is not closed\n",
        REPLY.replace('"hours": 6', '"hours": "six"'): "expected integer, got string\n",
        REPLY.replace(', "hours": 6', ""): "owner: missing field 'hours'\n",
    }
    for reply, ending in replies.items():
        fixture.write_text(reply, encoding="utf-8")
        run = run_program(exe, leaks=backend == "native", env=env)
        assert run.returncode == 0, run.stdout + run.stderr
        assert run.stdout.endswith(ending)
        assert run.stdout.startswith("ask: ") == (reply != REPLY)


def test_repeatable_package(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    pkg.save_manifest(pkg.MapanareManifest(name="lib", version="1.0.0"), str(source))
    (source / "mod.mn").write_text("pub fn answer() -> Int = 42\n")
    archive = pkg._build_tarball(str(source))
    checksum = "sha256:" + hashlib.sha256(archive).hexdigest()
    versions = json.dumps({"versions": [{"version": "1.0.0", "checksum": checksum}]}).encode()

    def install(name: str, download: bytes) -> dict[str, bytes]:
        project = tmp_path / name
        if not project.exists():
            project.mkdir()
            wanted = {"lib": pkg.Dependency("lib", "^1.0.0")}
            manifest = pkg.MapanareManifest(name="app", version="1.0.0", dependencies=wanted)
            pkg.save_manifest(manifest, str(project))
        answers = [io.BytesIO(versions), io.BytesIO(download)]
        with patch("urllib.request.urlopen", side_effect=answers):
            pkg.install_all(str(project))
        return installed(name)

    def installed(name: str) -> dict[str, bytes]:
        files = (path for path in (tmp_path / name).rglob("*") if path.is_file())
        return {str(path.relative_to(tmp_path / name)): path.read_bytes() for path in files}

    first = install("first", archive)
    assert any(path.endswith("mod.mn") for path in first) and "mapanare.lock" in first
    assert install("second", archive) == first

    (tmp_path / "second/mapanare.lock").unlink()
    before = installed("second")
    with pytest.raises(pkg.PackageError, match="mismatch"):
        install("second", archive + b"changed")
    assert installed("second") == before
