"""Offline Prompture tests. No provider credentials or network required."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mapanare.prompture_tools import add_to_registry, install_prompture_pack

packs = pytest.importorskip("prompture.tools.packs")
named = pytest.importorskip("prompture.tools.named")
ToolRegistry = pytest.importorskip("prompture.agents.tools_schema").ToolRegistry

TWICE = """\
@requires(x >= 0 && x <= 100)
@ensures(result == x * 2)
fn twice(x: Int) -> Int = x * 2
"""
BASE_TOOLS = {"mn_prove", "mn_run_tool", "mn_list_tools"}


def test_pack_defaults(tmp_path: Path) -> None:
    previous = next((p for p in packs.list_packs() if p.name == "mapanare"), None)
    try:
        pack = install_prompture_pack(cache_dir=tmp_path)
        assert packs.get_pack("mapanare") is pack
        tools = named.resolve_tool_spec("pack:mapanare")
        assert {tool.name for tool in tools} == BASE_TOOLS
        assert not any(tool.metadata["is_write"] for tool in tools)
        listing = next(t for t in tools if t.name == "mn_list_tools")
        assert json.loads(listing.function()) == {"status": "ok", "tools": []}
    finally:
        packs.unregister_pack("mapanare")
        if previous is not None:
            packs.register_pack(previous)


def test_registry_isolation(tmp_path: Path) -> None:
    before = packs.list_packs()
    reader = add_to_registry(ToolRegistry(), cache_dir=tmp_path)
    author = add_to_registry(ToolRegistry(), cache_dir=tmp_path, allow_registration=True)
    assert set(reader.names) == BASE_TOOLS
    assert set(author.names) == BASE_TOOLS | {"mn_register_tool"}
    assert author.get("mn_register_tool").metadata["is_write"]
    with pytest.raises(ValueError, match="already registered"):
        add_to_registry(reader, cache_dir=tmp_path, allow_registration=True)
    assert "mn_register_tool" not in reader
    assert packs.list_packs() == before


def test_pack_named_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from mapanare import verified_tools

    record = {
        "name": "stock",
        "params": [{"name": "n", "type": "Int"}, {"name": "held", "type": "Bool"}],
        "return_type": "Int",
        "cache_dir": str(tmp_path),
    }
    monkeypatch.setattr(verified_tools, "list_tools", lambda **_: [record])
    registry = add_to_registry(ToolRegistry(), cache_dir=tmp_path)
    params = registry.get("mn_tool_stock").parameters
    assert params["properties"] == {"n": {"type": "integer"}, "held": {"type": "boolean"}}
    assert params["required"] == ["n", "held"] and not params["additionalProperties"]
    assert "cache_dir" not in registry.execute("mn_list_tools", {})
    generic = add_to_registry(ToolRegistry(), cache_dir=tmp_path, include_named=False)
    assert set(generic.names) == BASE_TOOLS


def test_pack_bounded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from mapanare import verified_tools

    registry = add_to_registry(ToolRegistry(), cache_dir=tmp_path)
    oversized = registry.get("mn_prove").function(source="x" * 100_000)
    assert len(oversized) < 200 and json.loads(oversized)["status"] == "error"
    monkeypatch.setattr(verified_tools, "run_tool", lambda *a, **kw: {"result": "x" * 100_000})
    response = registry.execute("mn_run_tool", {"name": "a", "arguments": {}})
    assert len(response) < 200 and json.loads(response)["status"] == "error"

    def unavailable(*args: Any, **kwargs: Any) -> None:
        raise OSError("private-file-path")

    monkeypatch.setattr(verified_tools, "run_tool", unavailable)
    response = registry.execute("mn_run_tool", {"name": "a", "arguments": {}})
    assert json.loads(response)["status"] == "error"
    assert "private-file-path" not in response
    rejected = registry.get("mn_run_tool").function(name="a", arguments={}, cache_dir="/")
    assert json.loads(rejected)["status"] == "error"


@pytest.mark.parametrize(
    ("failure", "hint"),
    [
        ("registering a tool requires GCC or Clang", "MAPANARE_INSTALL_DIR"),
        ("native compilation failed, check C compiler and headers", "linker"),
        ("unrelated /private-file-path", "mn_prove"),
    ],
)
def test_registration_diagnostics(tmp_path, monkeypatch, failure, hint):
    from mapanare import verified_tools

    def fail(*args, **kwargs):
        raise ValueError(failure)

    monkeypatch.setattr(verified_tools, "register_tool", fail)
    registry = add_to_registry(ToolRegistry(), cache_dir=tmp_path, allow_registration=True)
    result = registry.execute("mn_register_tool", {"name": "double_it", "source": TWICE})
    report = json.loads(result)
    assert report["status"] == "error"
    assert hint in report["message"]
    assert "private-file-path" not in result


def test_real_pack(tmp_path: Path) -> None:
    pytest.importorskip("z3")
    from mapanare.toolchain import detect_toolchain

    registry = add_to_registry(ToolRegistry(), cache_dir=tmp_path, allow_registration=True)
    args = {"name": "double_it", "source": TWICE}
    bad = TWICE.replace("= x * 2\n", "= x\n")
    assert json.loads(registry.execute("mn_prove", {"source": bad}))["status"] == "failed"
    rejected = registry.execute("mn_register_tool", {**args, "source": bad})
    assert json.loads(rejected)["status"] == "error"
    assert not json.loads(registry.execute("mn_list_tools", {}))["tools"]
    assert json.loads(registry.execute("mn_prove", {"source": TWICE}))["status"] == "proved"
    if detect_toolchain() is None:
        pytest.skip("compiling the proved tool requires a C toolchain")
    assert json.loads(registry.execute("mn_register_tool", args))["status"] == "proved"
    request = {"name": "double_it", "arguments": {"x": 21}}
    assert json.loads(registry.execute("mn_run_tool", request))["result"] == 42
    reader = add_to_registry(ToolRegistry(), cache_dir=tmp_path)
    assert json.loads(reader.execute("mn_tool_double_it", {"x": 5}))["result"] == 10
    assert json.loads(reader.execute("mn_tool_double_it", {"x": -1}))["status"] == "error"


def test_agent_repairs_and_reuses(tmp_path: Path) -> None:
    """Script only the model replies. Prompture handles the actual agent loop."""
    pytest.importorskip("z3")
    from prompture.agents.agent import Agent
    from prompture.drivers.base import Driver

    from mapanare.toolchain import detect_toolchain

    if detect_toolchain() is None:
        pytest.skip("compiling the proved tool requires a C toolchain")
    author = add_to_registry(ToolRegistry(), cache_dir=tmp_path, allow_registration=True)
    proposals = [
        ("mn_prove", {"source": TWICE.replace("= x * 2\n", "= x\n")}),
        ("mn_register_tool", {"name": "double_it", "source": TWICE}),
        ("mn_run_tool", {"name": "double_it", "arguments": {"x": 21}}),
    ]
    replies = [
        {
            "text": "",
            "meta": {"cost": 0, "total_tokens": 0},
            "stop_reason": "tool_use",
            "tool_calls": [{"id": name, "name": name, "arguments": args}],
        }
        for name, args in proposals
    ]
    replies.append({"text": "Done", "meta": {}, "stop_reason": "end_turn", "tool_calls": []})

    class _ScriptedDriver(Driver):
        supports_messages = True
        supports_tool_use = True

        def generate(self, prompt: str, options: dict[str, Any]) -> dict[str, Any]:
            pytest.fail("Expected Prompture to request a tool-aware response")

        def generate_messages_with_tools(
            self, messages: list[Any], tools: list[Any], options: dict[str, Any]
        ) -> dict[str, Any]:
            return replies.pop(0)

    driver = _ScriptedDriver()
    result = Agent("test/offline", driver=driver, tools=author).run("Double 21 with a saved tool")
    assert [call["name"] for call in result.all_tool_calls] == [name for name, _ in proposals]
    reports = [json.loads(m["content"]) for m in result.messages if m["role"] == "tool"]
    assert reports[0]["status"] == "failed" and "counterexample" in reports[0]["functions"][0]
    assert reports[1]["status"] == "proved"
    assert reports[2]["cached"] and reports[2]["result"] == 42
