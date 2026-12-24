"""Run the same native tool from independent calls, including cold-cache checks."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from mapanare import verified_tools as tools
from mapanare.toolchain import detect_toolchain

TWICE = """\
@requires(x >= 0 && x <= 100)
@ensures(result == x * 2)
fn twice(x: Int) -> Int:
    return x * 2
"""


@pytest.fixture
def cache(tmp_path: Path) -> Path:
    pytest.importorskip("z3")
    if detect_toolchain() is None:
        pytest.skip("a C toolchain is required")
    return tmp_path / "verified"


@pytest.mark.parametrize("name", ["", "../bad", "bad/name", "bad name", "-x", "a" * 65])
def test_verified_tool_invalid_names(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError):
        tools.register_tool(name, TWICE, cache_dir=tmp_path)
    with pytest.raises(ValueError):
        tools.run_tool(name, {"x": 2}, cache_dir=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_verified_tool_rejects_unproved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools, "_build", lambda *args: pytest.fail("compiled unproved source"))
    for source in (
        TWICE.replace("return x * 2", "return x"),
        TWICE.replace("@ensures(result == x * 2)", ""),
        TWICE + "\nfn main():\n    print(1)\n",
    ):
        with pytest.raises(ValueError):
            tools.register_tool("bad", source, cache_dir=tmp_path)
    assert not tools.list_tools(cache_dir=tmp_path)


def test_registered_tool_roundtrip(cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    registration = tools.register_tool("twice", TWICE, cache_dir=cache)
    assert registration["status"] == "proved" and not registration["cached"]
    assert registration["params"] == [{"name": "x", "type": "Int"}]
    assert registration["return_type"] == "Int"
    assert [tool["name"] for tool in tools.list_tools(cache_dir=cache)] == ["twice"]
    monkeypatch.setattr(tools, "_build", lambda *args: pytest.fail("recompiled cached tool"))
    assert tools.register_tool("twice", TWICE, cache_dir=cache)["cached"]
    for x in (0, 21, 100):
        run = tools.run_tool("twice", {"x": x}, cache_dir=cache)
        assert run["cached"] and run["result"] == x * 2


def test_verified_tool_preconditions(cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tools.register_tool("twice", TWICE, cache_dir=cache)
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: pytest.fail("called invalid native tool")
    )
    for args in ({"x": -1}, {"x": 101}, {"x": True}, {"x": "21"}, {}, {"x": 5, "y": 2}):
        with pytest.raises(ValueError):
            tools.run_tool("twice", args, cache_dir=cache)


def test_verified_tool_conflict(cache: Path) -> None:
    tools.register_tool("one", TWICE, cache_dir=cache)
    changed = TWICE.replace("x * 2", "x * 3")
    with pytest.raises(ValueError, match="already"):
        tools.register_tool("one", changed, cache_dir=cache)
    with pytest.raises(ValueError):
        tools.register_tool("one", "invalid", replace=True, cache_dir=cache)
    assert tools.run_tool("one", {"x": 2}, cache_dir=cache)["result"] == 4
    tools.register_tool("one", changed, replace=True, cache_dir=cache)
    assert tools.run_tool("one", {"x": 2}, cache_dir=cache)["result"] == 6


@pytest.mark.parametrize("what", ["source", "binary", "manifest"])
def test_verified_tool_cache_integrity(cache: Path, what: str) -> None:
    tools.register_tool("twice", TWICE, cache_dir=cache)
    manifest = next(cache.glob("*.json"))
    if what == "source":
        doc = json.loads(manifest.read_text(encoding="utf-8"))
        doc["source"] = TWICE.replace("x <= 100", "x <= 1000")
        manifest.write_text(json.dumps(doc), encoding="utf-8")
    elif what == "binary":
        next(cache.glob("*.exe")).write_bytes(b"broken")
    else:
        manifest.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="cache"):
        tools.run_tool("twice", {"x": 5}, cache_dir=cache)


def test_verified_tool_names(cache: Path) -> None:
    # Avoid collisions with C library symbols and MIR temporary names.
    source = """\
@requires(t0 >= 0 && t0 < 100)
@ensures(result == t0 + 1)
fn abs(t0: Int) -> Int:
    let switch = t0 + 1
    return switch
"""
    tools.register_tool("increment", source, cache_dir=cache)
    assert tools.run_tool("increment", {"t0": 4}, cache_dir=cache)["result"] == 5


def test_boolean_tool(cache: Path) -> None:
    source = """\
@ensures(result == (enabled && x > 0))
fn positive(x: Int, enabled: Bool) -> Bool:
    return enabled && x > 0
"""
    tools.register_tool("positive", source, cache_dir=cache)
    for x, enabled, expected in [
        (2**63 - 1, True, True),
        (-(2**63), True, False),
        (1, False, False),
    ]:
        args = {"enabled": enabled, "x": x}
        assert tools.run_tool("positive", args, cache_dir=cache)["result"] is expected


def test_verified_tool_return_type(cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tools.register_tool("twice", TWICE, cache_dir=cache)
    monkeypatch.setattr(tools, "evaluate_call", lambda *_args: 99)
    with pytest.raises(ValueError, match="disagree"):
        tools.run_tool("twice", {"x": 1}, cache_dir=cache)


def test_int_tool(cache: Path) -> None:
    source = """\
// Keep only positive values.
@ensures(result >= 0)
@ensures(x <= 0 || result == x)
fn positive(x: Int) -> Int:
    if x <= 0:
        return 0
    assert(x > 0)
    return x
"""
    tools.register_tool("clip", source, cache_dir=cache)
    for x in (-(2**63), 0, 2**63 - 1):
        assert tools.run_tool("clip", {"x": x}, cache_dir=cache)["result"] == max(x, 0)


def test_verified_tool_bad_arguments(cache: Path) -> None:
    with pytest.raises(ValueError, match=r"twice.*line 2.*Postcondition"):
        tools.register_tool("twice", TWICE.replace("return x * 2", "return x"), cache_dir=cache)
    tools.register_tool("twice", TWICE, cache_dir=cache)
    with pytest.raises(ValueError, match="signed Int"):
        tools.run_tool("twice", {"x": 2**63}, cache_dir=cache)


def test_verified_tool_cache_reuse(cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tools.register_tool("twice", TWICE, cache_dir=cache)
    monkeypatch.setattr(tools, "_implementation", lambda: "changed")
    with pytest.raises(ValueError, match="stale"):
        tools.run_tool("twice", {"x": 4}, cache_dir=cache)
    tools.register_tool("twice", TWICE, replace=True, cache_dir=cache)
    assert tools.run_tool("twice", {"x": 4}, cache_dir=cache)["result"] == 8


def test_verified_tool_subprocess_error(cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tools.register_tool("twice", TWICE, cache_dir=cache)
    timed_out = Mock(side_effect=subprocess.TimeoutExpired("tool", 5))
    monkeypatch.setattr(subprocess, "run", timed_out)
    with pytest.raises(ValueError, match="timed out"):
        tools.run_tool("twice", {"x": 4}, cache_dir=cache)
    assert timed_out.call_args.kwargs["timeout"] == 5
    assert not timed_out.call_args.kwargs.get("shell")
