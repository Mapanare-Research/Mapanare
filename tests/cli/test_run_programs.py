"""``mapanare run`` and ``mapanare build`` give the same program, with or without clang."""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from mapanare import cli, toolchain

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = str(ROOT / "runtime" / "native")

TOOLCHAIN = toolchain.detect_toolchain()
needs_compiler = pytest.mark.skipif(TOOLCHAIN is None, reason="no C compiler")
needs_clang = pytest.mark.skipif(
    TOOLCHAIN is None or TOOLCHAIN.clang is None, reason="clang is not installed"
)
# A program with imports goes through LLVM IR, or through C when clang is missing.
PATHS = [pytest.param(True, marks=needs_clang, id="clang"), pytest.param(False, id="no-clang")]


def _mapanare(
    monkeypatch: pytest.MonkeyPatch, clang: bool, folder: Path, *arguments: str
) -> int | None:
    """Run a command in this process, which can pretend that clang is missing."""
    assert TOOLCHAIN is not None
    found = TOOLCHAIN if clang else replace(TOOLCHAIN, clang=None)
    monkeypatch.setattr(toolchain, "detect_toolchain", lambda: found)
    monkeypatch.setattr(sys, "argv", ["mapanare", *arguments])
    monkeypatch.chdir(folder)
    try:
        cli.main()
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) or stop.code is None else 1
    return 0


def _run_and_build(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    clang: bool,
    folder: Path,
    source: str,
) -> tuple[str, str]:
    """What a program prints when it is run, and when it is built and started."""
    (folder / "program.mn").write_text(source, encoding="utf-8")
    capfd.readouterr()
    status = _mapanare(monkeypatch, clang, folder, "run", "program.mn")
    ran = capfd.readouterr()
    assert not status, ran.err

    binary = folder / "program.exe"
    status = _mapanare(monkeypatch, clang, folder, "build", "program.mn", "-o", str(binary))
    assert not status and binary.is_file(), capfd.readouterr().err
    built = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
    assert built.returncode == 0, built.stderr
    return ran.out.replace("\r\n", "\n"), built.stdout


HELPER = """pub struct Pair:
    left: Int
    right: Int

pub fn pair(left: Int, right: Int) -> Pair: return Pair(left, right)

pub fn split(text: String) -> Result<Pair, String>:
    if len(text) < 2: return Err("too short")
    return Ok(pair(len(text), 2))

pub fn pairs(n: Int) -> List<Pair>:
    let mut found: List<Pair> = []
    for i in 0..n: found.push(pair(i, i * i))
    return found
"""

IMPORTS = {
    "standard library": (
        'import math\n\nfn main():\n    print("root ${mn_sqrt(16.0)}")\n',
        "root 4\n",
    ),
    "types of a module inside other types": (
        """import helper

fn main():
    match split("abc"):
        Ok(p) => print("${p.left} ${p.right}")
        Err(e) => print(e)
    match split("a"):
        Ok(p) => print("${p.left}")
        Err(e) => print(e)
    let mut sum = 0
    for p in pairs(4): sum = sum + p.right
    print(sum)
""",
        "3 2\ntoo short\n14\n",
    ),
    "json": (
        """import encoding::json

fn main():
    match decode("[1, 2, 3]"):
        Ok(value) => print(encode(value))
        Err(e) => print("failed")
""",
        "[1,2,3]\n",
    ),
}


@needs_compiler
@pytest.mark.parametrize("clang", PATHS)
@pytest.mark.parametrize("name", IMPORTS)
def test_a_program_with_imports(
    name: str,
    clang: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    source, expected = IMPORTS[name]
    (tmp_path / "helper.mn").write_text(HELPER, encoding="utf-8")
    ran, built = _run_and_build(monkeypatch, capfd, clang, tmp_path, source)
    assert ran == expected
    assert built == expected


@needs_clang
def test_a_program_links_the_runtime_files_that_it_uses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The clock is in mapanare_time.c, which used to be left out."""
    source = """import time

fn main():
    match datetime_from_epoch(86400):
        Ok(day) => print(datetime_to_rfc3339(day))
        Err(e) => print(e)
    match datetime_now():
        Ok(now) => print("now")
        Err(e) => print(e)
"""
    ran, built = _run_and_build(monkeypatch, capfd, True, tmp_path, source)
    assert ran == built == "1970-01-02T00:00:00+0000\nnow\n"


@needs_compiler
def test_without_clang_a_failure_says_what_to_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "helper.mn").write_text(HELPER, encoding="utf-8")
    (tmp_path / "program.mn").write_text(IMPORTS["types of a module inside other types"][0])
    monkeypatch.setattr(cli, "_compile_to_c", lambda *a, **k: "this is not C")
    for command in ("run", "build"):
        assert _mapanare(monkeypatch, False, tmp_path, command, "program.mn") == 1
        assert "install clang" in capfd.readouterr().err


PIPES = """struct Point:
    x: Int
    y: Int

fn shout(s: String) -> String: return s + "!"
fn wrap(s: String, left: String, right: String) -> String: return left + s + right
fn half(x: Float) -> Float: return x / 2.0
fn is_big(x: Int) -> Bool: return x > 10
fn origin(x: Int) -> Point: return Point(x, x + 1)
fn total(p: Point) -> Int: return p.x + p.y
fn squares(n: Int) -> List<Int>:
    let mut xs: List<Int> = []
    for i in 0..n: xs.push(i * i)
    return xs
fn last(xs: List<Int>) -> Int: return xs[len(xs) - 1]
fn find(x: Int) -> Option<String>:
    if x > 3: return Some("found")
    return none
fn check(x: Int) -> Result<String, String>:
    if x > 3: return Ok("fine")
    return Err("small")
fn set_first(xs: List<Int>): xs[0] = 99
fn apply(f: fn(Int) -> Int, x: Int) -> Int: return x |> f

fn main():
    print("hi" |> shout |> shout)
    print("mid" |> wrap("<", ">") |> shout)
    print(5.0 |> half)
    print(20 |> is_big)
    print(3 |> origin |> total)
    print(5 |> squares |> last)
    print("abc" |> len)
    print(42 |> str |> shout)
    match 5 |> find:
        Some(s) => print(s)
        None => print("nothing")
    match 1 |> check:
        Ok(s) => print(s)
        Err(e) => print(e)
    let mut xs = [1, 2]
    xs |> set_first
    print(xs[0])
    let more = 10
    let add = (x) => x + more
    print(5 |> add)
    print(apply((x) => x * 3, 7))
    "done" |> print
"""
PIPED = "hi!!\n<mid>!\n2.500000\ntrue\n7\n16\n3\n42!\nfound\nsmall\n99\n15\n21\ndone\n"


@needs_compiler
@pytest.mark.parametrize("clang", PATHS)
def test_a_pipe_is_a_call(
    clang: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    assert _run_and_build(monkeypatch, capfd, clang, tmp_path, PIPES) == (PIPED, PIPED)


def _linked(code: str) -> set[str]:
    return {Path(f).name for f in cli._runtime_link_inputs(RUNTIME, None, code) if f[-2:] == ".c"}


def test_only_the_needed_runtime_files_are_compiled(monkeypatch: pytest.MonkeyPatch) -> None:
    # A checkout can hold a built archive, which would be used instead.
    monkeypatch.setattr(cli.os.path, "isfile", lambda path: False)
    base = {"mapanare_core.c", "mapanare_runtime.c"}
    assert _linked("call void @__mn_str_println(ptr %s)") == base
    assert _linked("call i64 @__mn_now_realtime_ns()") == base | {"mapanare_time.c"}


def test_every_runtime_file_can_be_linked() -> None:
    """A file added to the runtime library must be added to the list in cli.py too."""
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    match = re.search(r"^RUNTIME_SOURCES := \\\n((?:\t.*\n)+)", makefile, re.MULTILINE)
    assert match is not None
    sources = set(re.findall(r"\w+\.c", match.group(1)))
    # mn_user_main.c starts programs of the native compiler, which have no main().
    linked = {*cli._BASE_RUNTIME_SOURCES, *cli._EXTRA_RUNTIME_SOURCES}
    assert linked == sources - {"mn_user_main.c"}
