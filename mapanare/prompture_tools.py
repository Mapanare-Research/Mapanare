"""Optional, offline Prompture adapter for the verified Mapanare tool cache.

Call install_prompture_pack() before using tools=["pack:mapanare"]. For
multi-user hosts use add_to_registry() with one private cache per registry.
Neither function installs software or contacts a model provider.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from mapanare.proofs import MAX_SOURCE_BYTES

if TYPE_CHECKING:
    from prompture.agents.tools_schema import ToolDefinition, ToolRegistry
    from prompture.tools.packs import PackTool, ToolPack

_MAX_OUTPUT = 12_000
_SOURCE = {"type": "string", "maxLength": MAX_SOURCE_BYTES}
_NAME = {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,63}$"}
_TYPES = {"Int": "integer", "Bool": "boolean"}

MAPANARE_TOOL_GUIDE = """Verify one pure Mapanare function. Example source:
@requires(x >= 0 && x <= 100)
@ensures(result == x * 2)
fn twice(x: Int) -> Int = x * 2
Use Int or Bool, immutable let, if/else, return, assert and + - * comparisons or logic.
No calls, loops or imports. Preserve the requested contract. Repair the implementation
using any counterexample. Only status proved succeeds."""


def _describe(record: dict[str, Any]) -> dict[str, Any]:
    """Expose the call signature, never cache paths or implementation details."""
    return {
        "name": record["name"],
        "params": [{"name": p["name"], "type": p["type"]} for p in record["params"]],
        "return_type": record["return_type"],
    }


def _tool(
    name: str,
    description: str,
    properties: dict[str, Any],
    callback: Callable[..., dict[str, Any]],
) -> PackTool:
    from prompture.agents.tools_schema import ToolDefinition
    from prompture.tools.packs import PackTool

    def _invoke(**kwargs: Any) -> str:
        # Some hosts call the definition directly, bypassing schema validation.
        try:
            if kwargs.keys() != properties.keys():
                raise ValueError
            if name in {"mn_prove", "mn_register_tool"}:
                source = kwargs["source"]
                if not isinstance(source, str) or len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
                    return '{"status":"error","message":"Expected at most 16 KiB of source"}'
            report = json.dumps(callback(**kwargs), separators=(",", ":"), allow_nan=False)
            if len(report) > _MAX_OUTPUT:
                return '{"status":"error","message":"Result too large. Narrow the request."}'
            return report
        except ValueError as exc:
            if name == "mn_register_tool":
                # Only translate known failures. Arbitrary exceptions may contain host paths.
                if exc.args == ("registering a tool requires GCC or Clang",):
                    return json.dumps(
                        {
                            "status": "error",
                            "message": "Registration requires GCC or Clang. On Windows, install "
                            "the Mapanare SDK or set MAPANARE_INSTALL_DIR to its install folder.",
                        }
                    )
                if exc.args == ("native compilation failed, check C compiler and headers",):
                    return '{"status":"error","message":"Check C compiler, linker and headers."}'
                return '{"status":"error","message":"Check the name and run mn_prove first."}'
            return '{"status":"error","message":"Check name, arguments and preconditions."}'
        except Exception:
            # Compiler and filesystem exceptions can include private host paths.
            return '{"status":"error","message":"Mapanare tool unavailable or execution failed."}'

    def build() -> ToolDefinition:
        return ToolDefinition(
            name=name,
            description=description,
            parameters={
                "type": "object",
                "properties": properties,
                "required": list(properties),
                "additionalProperties": False,
            },
            function=_invoke,
            metadata={"source": "pack", "is_write": name == "mn_register_tool"},
        )

    return PackTool(name, build, description, source="mapanare")


def _make_pack(cache_dir: Path | None, allow_registration: bool, include_named: bool) -> ToolPack:
    from prompture.tools.packs import ToolPack

    from mapanare import verified_tools

    def mn_prove(source: str) -> dict[str, Any]:
        from mapanare.proofs import verify_source

        return verify_source(source, tool=True)

    def mn_list_tools() -> dict[str, Any]:
        records = verified_tools.list_tools(cache_dir=cache_dir)
        return {"status": "ok", "tools": [_describe(t) for t in records]}

    def mn_run_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(name, str) or not isinstance(arguments, dict):
            raise ValueError
        return verified_tools.run_tool(name, arguments, cache_dir=cache_dir)

    def mn_register_tool(name: str, source: str) -> dict[str, Any]:
        record = verified_tools.register_tool(name, source, cache_dir=cache_dir)
        return {"status": record["status"], **_describe(record)}

    def _named_tool(record: dict[str, Any]) -> PackTool:
        name = record["name"]
        properties = {p["name"]: {"type": _TYPES[p["type"]]} for p in record["params"]}
        return _tool(
            f"mn_tool_{name}",
            f"Run verified Mapanare tool {name} returning {record['return_type']}.",
            properties,
            lambda **args: mn_run_tool(name, args),
        )

    tools = [
        _tool(
            "mn_prove",
            MAPANARE_TOOL_GUIDE,
            {"source": _SOURCE},
            mn_prove,
        ),
        _tool("mn_list_tools", "List verified tool names and signatures.", {}, mn_list_tools),
        _tool(
            "mn_run_tool",
            "Run a registered tool with its named Int and Bool arguments.",
            {"name": _NAME, "arguments": {"type": "object"}},
            mn_run_tool,
        ),
    ]
    if allow_registration is True:
        tools.append(
            _tool(
                "mn_register_tool",
                "Prove and register one new Mapanare tool. Existing tools cannot be replaced.",
                {"name": _NAME, "source": _SOURCE},
                mn_register_tool,
            )
        )
    if include_named:
        # Longer names remain accessible via mn_run_tool (64-character provider limit).
        for record in verified_tools.list_tools(cache_dir=cache_dir):
            if re.fullmatch(r"[a-z][a-z0-9_]{0,55}", record["name"]):
                tools.append(_named_tool(record))
    return ToolPack("mapanare", "Prove and use verified Mapanare tools.", tools)


def install_prompture_pack(
    *, cache_dir: Path | None = None, allow_registration: bool = False, include_named: bool = True
) -> ToolPack:
    """Install process-wide pack:mapanare for Prompture >=1.13.5.

    Named tools reflect the cache at installation. Newly registered tools are
    immediately callable through mn_run_tool. Rebuild to refresh named schemas.
    """
    from prompture.tools.packs import register_pack

    return register_pack(_make_pack(cache_dir, allow_registration, include_named))


def add_to_registry(
    registry: ToolRegistry,
    *,
    cache_dir: Path | None = None,
    allow_registration: bool = False,
    include_named: bool = True,
) -> ToolRegistry:
    """Mount only in this registry, refusing to overwrite existing tools."""
    definitions = _make_pack(cache_dir, allow_registration, include_named).resolve()
    if any(registry.get(td.name) is not None for td in definitions):
        raise ValueError("Mapanare tool name already registered")
    for td in definitions:
        registry.add(td)
    return registry
