"""CLI entry points for optional proofs and reusable native tools."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def add_proof_commands(subparsers: argparse._SubParsersAction[Any]) -> None:
    prove = subparsers.add_parser("prove", help="Prove Int/Bool function contracts")
    prove.add_argument("source", type=Path, help="Path to a contracted .mn file")
    prove.add_argument("--timeout-ms", type=int, default=5000, help="Solver budget (1 to 60000)")
    prove.add_argument("--json", action="store_true", help="Print a JSON proof report")
    prove.set_defaults(func=cmd_prove)

    tool = subparsers.add_parser("tool", help="Register and call proved native tools")
    actions = tool.add_subparsers(dest="action", required=True)
    register = actions.add_parser("register", help="Prove and compile one function")
    register.add_argument("name")
    register.add_argument("source", type=Path)
    register.add_argument("--replace", action="store_true", help="Replace an existing tool")
    listing = actions.add_parser("list", help="List verified tool signatures")
    run = actions.add_parser("run", help="Call a cached tool")
    run.add_argument("name")
    run.add_argument("arguments", help="JSON object, e.g. '{\"x\":21}'")
    for parser in (register, listing, run):
        parser.add_argument("--cache-dir", type=Path, help="Private tool cache directory")
        parser.add_argument("--json", action="store_true", help="Print a JSON report")
        parser.set_defaults(func=cmd_tool)


def _source(path: Path) -> str:
    from mapanare.proofs import MAX_SOURCE_BYTES

    with path.open("rb") as handle:
        return handle.read(MAX_SOURCE_BYTES + 1).decode("utf-8")


def _output(report: dict[str, Any], as_json: bool) -> None:
    ok = report["status"] in ("proved", "ok")
    if as_json:
        print(json.dumps(report, sort_keys=True))
    elif "message" in report:
        print(f"error: {report['message']}", file=sys.stderr)
    elif "functions" in report:
        for fn in report["functions"]:
            location = f" at line {fn['line']}" if fn.get("line") else ""
            print(f"{fn['name']}: {fn['status']}{location} ({fn['obligations']} checks)")
            if "message" in fn:
                print(f"  {fn['message']}")
            if "counterexample" in fn:
                print(f"  Counterexample: {json.dumps(fn['counterexample'])}")
            if "result" in fn:
                print(f"  Returned: {json.dumps(fn['result'])}")
    elif "tools" in report:
        for tool in report["tools"]:
            params = ", ".join(f"{p['name']}: {p['type']}" for p in tool["params"])
            print(f"{tool['name']}({params}) -> {tool['return_type']}")
    elif "result" in report:
        print(json.dumps(report["result"]))
    else:
        action = "cached" if report["cached"] else "registered"
        print(f"{report['name']}: proved and {action}")
    if not ok:
        raise SystemExit(1)


def cmd_prove(args: argparse.Namespace) -> None:
    from mapanare.proofs import verify_source

    try:
        report = verify_source(_source(args.source), str(args.source), timeout_ms=args.timeout_ms)
    except (OSError, ValueError) as exc:
        report = {"status": "error", "message": str(exc)}
    _output(report, args.json)


def cmd_tool(args: argparse.Namespace) -> None:
    from mapanare.verified_tools import list_tools, register_tool, run_tool

    try:
        if args.action == "register":
            report = register_tool(
                args.name, _source(args.source), cache_dir=args.cache_dir, replace=args.replace
            )
        elif args.action == "list":
            report = {"status": "ok", "tools": list_tools(cache_dir=args.cache_dir)}
        else:
            arguments = json.loads(args.arguments)
            if not isinstance(arguments, dict):
                raise ValueError("Expected a JSON object of named arguments")
            report = run_tool(args.name, arguments, cache_dir=args.cache_dir)
    except (OSError, ValueError, RecursionError) as exc:
        report = {"status": "error", "message": str(exc)}
    _output(report, args.json)
