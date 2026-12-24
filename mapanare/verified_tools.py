"""Register one proved Mapanare function and reuse its native executable.

The cache belongs to the current user. Checksums catch corruption and stale
builds. They do not authenticate files written by another process as that user.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import fields
from functools import lru_cache
from pathlib import Path
from typing import Any

from mapanare.ast_nodes import ASTNode, DocComment, FnDef, Identifier, LetBinding, Param
from mapanare.proofs import evaluate_call, validate_call, verify_source
from mapanare.toolchain import detect_toolchain, invocation_env


def _validate_name(name: str) -> None:
    if not isinstance(name, str) or not re.fullmatch("[a-z][a-z0-9_]{0,63}", name):
        raise ValueError("tool name must match [a-z][a-z0-9_]{0,63}")


def _directory(cache_dir: Path | None) -> Path:
    path = cache_dir if cache_dir is not None else Path.home() / ".mapanare" / "verified-tools"
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = path.stat()
        if path.is_symlink() or (
            sys.platform != "win32" and (info.st_uid != os.getuid() or info.st_mode & 0o077)
        ):
            raise ValueError("verified tool cache must be a private directory")
        return path.resolve()
    except OSError as exc:
        raise ValueError("cannot access verified tool cache") from exc


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@lru_cache(maxsize=1)
def _implementation() -> str:
    """Invalidate on ABI, Mapanare release or in-tree checker/backend changes."""
    from mapanare.cli import __version__

    parts = [__version__, platform.system(), platform.machine()]
    root = Path(__file__).parent
    for filename in (
        "verified_tools.py",
        "proofs.py",
        "parser.py",
        "mapanare.lark",
        "semantic.py",
        "lower.py",
        "emit_c.py",
    ):
        path = root / filename
        if path.is_file():  # Frozen releases may only ship bytecode.
            parts.append(_sha256(path.read_bytes()))
    return _sha256(json.dumps(parts).encode())


def _fingerprint(entry: dict[str, Any]) -> str:
    return _sha256(json.dumps(entry, sort_keys=True, allow_nan=False).encode())


def _read_entry(root: Path, name: str) -> dict[str, Any]:
    path = root / f"tool-{name}.json"
    if not path.exists():
        raise ValueError(f"tool '{name}' is not registered")
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
        if (
            path.is_symlink()
            or not isinstance(entry, dict)
            or entry.pop("digest") != _fingerprint(entry)
            or entry["name"] != name
            or entry["status"] != "proved"
            or entry["implementation"] != _implementation()
            or entry["source_sha256"] != _sha256(entry["source"].encode())
            or not re.fullmatch("[0-9a-f]{64}", entry["artifact_sha256"])
        ):
            raise ValueError
        binary = root / f"{entry['artifact_sha256']}.exe"
        if binary.is_symlink() or _sha256(binary.read_bytes()) != entry["artifact_sha256"]:
            raise ValueError
        return entry
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        msg = f"invalid or stale cache for '{name}', register again with --replace"
        raise ValueError(msg) from exc


def _bind_names(node: ASTNode) -> None:
    # The verifier forbids shadowing and calls. Prefix all local names in this
    # private AST to avoid both C identifiers (switch, printf) and MIR temps (t0).
    if isinstance(node, (Param, LetBinding, Identifier)):
        node.name = "mn_local_" + node.name
    for field in fields(node):
        value = getattr(node, field.name)
        for child in value if isinstance(value, list) else [value]:
            if isinstance(child, ASTNode):
                _bind_names(child)


def _render_program(source: str) -> str:
    from mapanare.emit_c import emit_c
    from mapanare.lower import lower
    from mapanare.parser import parse
    from mapanare.semantic import SemanticErrors, check_or_raise

    program = parse(source, filename="tool.mn")
    (item,) = program.definitions
    fn = item.definition if isinstance(item, DocComment) else item
    if not isinstance(fn, FnDef):
        raise ValueError("expected a single function")
    program.definitions = [fn]
    try:
        check_or_raise(program, filename="tool.mn")
    except SemanticErrors as exc:
        raise ValueError(f"tool failed semantic checks: {exc}") from exc
    fn.name = "mn_verified_entry"
    fn.decorators = []
    _bind_names(fn)
    # Direct lowering preserves the private entry point, which whole-program
    # dead-code elimination would otherwise discard before adding our C main.
    code = emit_c(lower(program, module_name="tool", source_file="tool.mn"))
    arguments = ", ".join(f"strtoll(argv[{i + 1}], NULL, 10)" for i in range(len(fn.params)))
    return code + f"""
int main(int argc, char **argv) {{
    if (argc != {len(fn.params) + 1}) return 1;
    int64_t result = mn_verified_entry({arguments});
    printf("%lld\\n", (long long)result);
    return 0;
}}
"""


def _build(source: str, work: Path) -> tuple[Path, str]:
    compiler = detect_toolchain()
    if compiler is None:
        raise ValueError("registering a tool requires GCC or Clang")
    include = Path(__file__).resolve().parent.parent / "runtime" / "native"
    binary = work / "tool.exe"
    try:
        (work / "tool.c").write_text(_render_program(source), encoding="utf-8")
        env = invocation_env(compiler)
        version = subprocess.run(
            [compiler.compiler, "--version"],
            env=env,
            cwd=work,
            capture_output=True,
            timeout=5,
            check=True,
            stdin=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                compiler.compiler,
                "-std=c11",
                "-O2",
                "-fwrapv",
                f"-I{include}",
                "tool.c",
                "-o",
                "tool.exe",
            ],
            env=env,
            cwd=work,
            capture_output=True,
            timeout=30,
            check=True,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("native compilation timed out") from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError("native compilation failed, check C compiler and headers") from exc
    return binary, f"{compiler.name}:{_sha256(version.stdout)}"


def _public(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        key: entry[key]
        for key in (
            "name",
            "status",
            "params",
            "return_type",
            "source_sha256",
            "artifact_sha256",
            "compiler",
            "solver",
        )
    }


def register_tool(
    name: str, source: str, *, cache_dir: Path | None = None, replace: bool = False
) -> dict[str, Any]:
    """Prove and compile a tool, publishing only a fully built registration."""
    from mapanare.cli import __version__

    _validate_name(name)
    root = _directory(cache_dir)
    path = root / f"tool-{name}.json"
    if path.exists() and not replace:
        entry = _read_entry(root, name)
        if entry["source"] != source:
            raise ValueError(f"tool '{name}' already registered, use --replace")
        return {**_public(entry), "cached": True}

    proof = verify_source(source, filename="tool.mn", tool=True)
    functions = proof.get("functions", [])
    if proof["status"] != "proved" or len(functions) != 1 or functions[0]["status"] != "proved":
        problem = next((f for f in functions if f["status"] != "proved"), proof)
        where = problem.get("name", "tool")
        if problem.get("line"):
            where += f" at line {problem['line']}"
        reason = problem.get("message", "expected one proved function")
        raise ValueError(f"verification {proof['status']} for {where}: {reason}")
    fn = functions[0]
    try:
        with tempfile.TemporaryDirectory(dir=root) as folder:
            work = Path(folder)
            binary, toolchain = _build(source, work)
            digest = _sha256(binary.read_bytes())
            entry = {
                "name": name,
                "source": source,
                "source_sha256": _sha256(source.encode()),
                "artifact_sha256": digest,
                "status": "proved",
                "params": fn["params"],
                "return_type": fn["return_type"],
                "compiler": __version__,
                "toolchain": toolchain,
                "solver": proof["solver"],
                "implementation": _implementation(),
            }
            manifest = work / "registration.json"
            manifest.write_text(
                json.dumps({**entry, "digest": _fingerprint(entry)}), encoding="utf-8"
            )
            # Publish the manifest last. A concurrent reader of a previous
            # registration can still finish running the old immutable binary.
            binary.replace(root / f"{digest}.exe")
            if replace:
                manifest.replace(path)
            else:
                os.link(manifest, path)  # Atomic create without overwriting another writer.
    except FileExistsError as exc:
        raise ValueError(f"tool '{name}' already registered") from exc
    except OSError as exc:
        raise ValueError("cannot publish to verified tool cache") from exc
    return {**_public(entry), "cached": False}


def list_tools(*, cache_dir: Path | None = None) -> list[dict[str, Any]]:
    """Return checked registrations without exposing source or local paths."""
    root = _directory(cache_dir)
    tools = []
    for path in sorted(root.glob("tool-*.json")):
        name = path.stem.removeprefix("tool-")
        _validate_name(name)
        tools.append(_public(_read_entry(root, name)))
    return tools


def run_tool(
    name: str, arguments: dict[str, Any], *, cache_dir: Path | None = None
) -> dict[str, Any]:
    """Check arguments and preconditions before each native call."""
    start = time.perf_counter()
    _validate_name(name)
    root = _directory(cache_dir)
    entry = _read_entry(root, name)
    args = validate_call(entry["source"], arguments)
    binary = root / f"{entry['artifact_sha256']}.exe"
    try:
        process = subprocess.run(
            [str(binary), *(str(int(arg)) for arg in args)],
            cwd=root,
            capture_output=True,
            timeout=5,
            check=True,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("tool execution timed out") from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError("native tool execution failed") from exc
    raw = process.stdout.strip()
    if not re.fullmatch(rb"-?[0-9]{1,19}", raw) or (
        entry["return_type"] == "Bool" and raw not in (b"0", b"1")
    ):
        raise ValueError("invalid result from native tool")
    result = bool(int(raw)) if entry["return_type"] == "Bool" else int(raw)
    expected = evaluate_call(entry["source"], arguments)
    if type(expected) is not type(result) or result != expected:
        raise ValueError("native result and proved function disagree")
    return {
        "name": name,
        "result": result,
        "status": "ok",
        "cached": True,
        "duration_ms": (time.perf_counter() - start) * 1000,
    }
