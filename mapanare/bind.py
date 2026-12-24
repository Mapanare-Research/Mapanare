"""Auto-generated FFI binding generator for Mapanare.

Reads .mn function signatures and generates language-specific bindings:
- Python: ctypes wrapper module
- TypeScript: .d.ts type declarations + WASM loader
- Go: cgo binding file
- Rust: scalar C declarations and a versioned library manifest
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from mapanare.ast_nodes import (
    AsyncFnDef,
    EnumDef,
    FnDef,
    NamedType,
    StructDef,
    TypeExpr,
)
from mapanare.docgen import _type_to_str
from mapanare.parser import parse
from mapanare.toolchain import detect_toolchain, invocation_env

# ---------------------------------------------------------------------------
# Binding spec extraction
# ---------------------------------------------------------------------------

TYPE_MAP_PYTHON = {
    "Int": "int",
    "Float": "float",
    "Bool": "bool",
    "String": "str",
    "Void": "None",
}

TYPE_MAP_TS = {
    "Int": "number",
    "Float": "number",
    "Bool": "boolean",
    "String": "string",
    "Void": "void",
}

TYPE_MAP_GO = {
    "Int": "int64",
    "Float": "float64",
    "Bool": "bool",
    "String": "string",
    "Void": "",
}


@dataclass
class BindParam:
    name: str
    type_name: str


@dataclass
class BindFunction:
    name: str
    params: list[BindParam] = field(default_factory=list)
    return_type: str = "Void"


@dataclass
class BindField:
    name: str
    type_name: str


@dataclass
class BindStruct:
    name: str
    fields: list[BindField] = field(default_factory=list)


@dataclass
class BindEnum:
    name: str
    variants: list[str] = field(default_factory=list)


@dataclass
class BindingSpec:
    module_name: str = ""
    functions: list[BindFunction] = field(default_factory=list)
    structs: list[BindStruct] = field(default_factory=list)
    enums: list[BindEnum] = field(default_factory=list)


def _type_name(
    te: TypeExpr | None, context: str, structs: set[str], *, result: bool = False
) -> str:
    """Validate the AST before flattening a signature to foreign type names."""
    if te is None and result:
        return "Void"
    if isinstance(te, NamedType) and not te.module_path:
        if te.name == "Void" and result:
            return "Void"
        if te.name in {"Int", "Float", "Bool", "String"} or te.name in structs:
            return te.name
    name = _type_to_str(te) if te is not None else "<missing>"
    if isinstance(te, NamedType) and te.module_path:
        name = ".".join([*te.module_path, name])
    location = f" at {te.span.line}:{te.span.column}" if te and te.span.line else ""
    raise BindError(f"unsupported type '{name}' in {context}{location}")


def extract_binding_spec(source: str, module_name: str = "module") -> BindingSpec:
    """Parse .mn source and extract public API for binding generation."""
    ast = parse(source, filename=module_name + ".mn")
    spec = BindingSpec(module_name=module_name)
    structs = {
        d.name for d in ast.definitions if isinstance(d, StructDef) and not d.name.startswith("_")
    }

    for defn in ast.definitions:
        if not isinstance(defn, (FnDef, AsyncFnDef, StructDef, EnumDef)):
            continue
        if defn.name.startswith("_") or defn.name == "main":
            continue
        if defn.type_params or isinstance(defn, AsyncFnDef):
            raise BindError(f"unsupported generic or async binding '{defn.name}'")
        if isinstance(defn, FnDef):
            params = [
                BindParam(p.name, _type_name(p.type_annotation, f"{defn.name}.{p.name}", structs))
                for p in defn.params
            ]
            ret = _type_name(defn.return_type, f"{defn.name} return", structs, result=True)
            spec.functions.append(BindFunction(name=defn.name, params=params, return_type=ret))

        elif isinstance(defn, StructDef):
            fields = [
                BindField(f.name, _type_name(f.type_annotation, f"{defn.name}.{f.name}", structs))
                for f in defn.fields
            ]
            spec.structs.append(BindStruct(name=defn.name, fields=fields))

        elif isinstance(defn, EnumDef):
            if any(v.fields for v in defn.variants):
                raise BindError(f"unsupported payload enum '{defn.name}' in binding")
            variants = [v.name for v in defn.variants]
            spec.enums.append(BindEnum(name=defn.name, variants=variants))

    return spec


# ---------------------------------------------------------------------------
# Python binding generation
# ---------------------------------------------------------------------------


_PY_CTYPE_FOR_PRIMITIVE = {
    "Int": "ctypes.c_int64",
    "Float": "ctypes.c_double",
    "Bool": "ctypes.c_bool",
}

_PY_ANNOTATION_FOR_PRIMITIVE = {
    "Int": "int",
    "Float": "float",
    "Bool": "bool",
    "String": "str",
    "Void": "None",
}


def _py_ctype_for(type_name: str, known_structs: set[str]) -> str:
    """Return the ctypes token used in argtypes/restype for a Mapanare type."""
    if type_name == "String":
        return "_MnString"
    if type_name in _PY_CTYPE_FOR_PRIMITIVE:
        return _PY_CTYPE_FOR_PRIMITIVE[type_name]
    if type_name in known_structs:
        return type_name
    if type_name == "Void":
        return "None"
    raise BindError(f"unsupported ctypes binding type '{type_name}'")


class BindError(Exception):
    """Raised when the binding generator encounters an unsupported type."""


def _py_annotation_for(type_name: str, known_structs: set[str]) -> str:
    """Return the Python type annotation used in the wrapper function signature.

    v4.32.0 Phase 2.4 (Boa M3): raises ``BindError`` on compound types
    the generator does not know how to marshal (``List<T>``,
    ``Result<T, E>``, ``Option<T>``, etc.) instead of silently falling
    back to ``"int"`` which causes silent corruption at the ABI boundary.
    """
    if type_name in _PY_ANNOTATION_FOR_PRIMITIVE:
        return _PY_ANNOTATION_FOR_PRIMITIVE[type_name]
    if type_name in known_structs:
        return type_name
    # v4.32.0 Boa M3: loud failure instead of silent "int" fallback.
    raise BindError(
        f"unsupported type '{type_name}' in binding signature. "
        f"The binding generator does not know how to marshal this type "
        f"to Python ctypes. If you know the correct ctypes form, extend "
        f"_py_annotation_for() in mapanare/bind.py. "
        f"Known primitive types: {sorted(_PY_ANNOTATION_FOR_PRIMITIVE)}. "
        f"Known struct types: {sorted(known_structs)}."
    )


def generate_python(spec: BindingSpec) -> str:
    """Generate a Python ctypes binding module.

    v4.27.0 recovery: the wrapper now populates ``argtypes`` and ``restype``
    from the Mapanare signature so ctypes does not silently reinterpret
    ``Float`` returns as ``c_int`` or pass ``str`` through ``char*`` (which
    corrupts ABI on the Mapanare side because ``String`` is ``{ptr, i64}``).
    Previously only ``add(int, int) -> int`` worked, and only by coincidence.
    """
    known_structs = {st.name for st in spec.structs}

    lines: list[str] = [
        f'"""Auto-generated Python bindings for {spec.module_name}.',
        "",
        "Generated by ``mapanare bind --lang python`` (v4.27.0). The wrapper",
        "populates ctypes ``argtypes`` and ``restype`` so every Mapanare type",
        "is marshalled correctly on the way in and the way out.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "import ctypes",
        "import os",
        "",
        f'_lib = ctypes.CDLL(os.path.join(os.path.dirname(__file__), "lib{spec.module_name}.so"))',
        "",
        "",
        "# ---------------------------------------------------------------------------",
        "# Mapanare ABI glue",
        "# ---------------------------------------------------------------------------",
        "",
        "",
        "# v4.100.0: Mapanare strings are ``{ptr, len63, is_heap1}`` where",
        "# len+is_heap share one 64-bit word as C bitfields. Bit 63 = is_heap,",
        "# bits 0..62 = actual length. The old low-bit pointer tagging has",
        "# been removed (it was pointer-provenance UB and produced garbled",
        "# output under LLVM -O2). The Python wrapper reads the pointer",
        "# directly and masks bit 63 off ``len``.",
        "_MN_STR_LEN_MASK = 0x7FFFFFFFFFFFFFFF",
        "",
        "",
        "class _MnString(ctypes.Structure):",
        '    """Mapanare ``String`` — a ``{ptr, len (63 bits), is_heap (1 bit)}`` value."""',
        "",
        "    _fields_ = [",
        '        ("ptr", ctypes.c_void_p),',
        '        ("_lenheap", ctypes.c_int64),  # low 63 bits = len, bit 63 = is_heap',
        "    ]",
        "",
        "    @property",
        "    def len(self) -> int:  # noqa: A003",
        '        """Actual byte length with the is_heap flag masked off."""',
        "        return self._lenheap & _MN_STR_LEN_MASK",
        "",
        "    @property",
        "    def is_heap(self) -> bool:",
        "        return bool((self._lenheap >> 63) & 1)",
        "",
        "    @classmethod",
        "    def from_str(cls, s: str) -> _MnString:",
        '        """Encode a Python ``str`` into a Python-owned byte buffer.',
        "",
        "        The Python wrapper owns the buffer, so is_heap stays 0 — the",
        '        Mapanare runtime must NOT free it."""',
        '        data = s.encode("utf-8")',
        "        buf = ctypes.create_string_buffer(data)",
        "        # Keep the underlying buffer alive by stashing it on the struct.",
        "        inst = cls()",
        "        inst.ptr = ctypes.cast(buf, ctypes.c_void_p).value or 0",
        "        inst._lenheap = len(data)  # is_heap bit stays 0",
        "        inst._keepalive = buf  # type: ignore[attr-defined]",
        "        return inst",
        "",
        "    def to_str(self) -> str:",
        '        """Decode a Mapanare ``String`` value back to a Python ``str``."""',
        "        if not self.ptr or self.len <= 0:",
        '            return ""',
        "        raw = ctypes.string_at(self.ptr, self.len)",
        '        return raw.decode("utf-8")',
        "",
    ]

    # ctypes copies embedded string pointers without retaining their owners.
    # Until a field-wise lifetime protocol exists, expose only value fields.
    for st in spec.structs:
        lines.append(f"class {st.name}(ctypes.Structure):")
        lines.append(f'    """Mapanare ``{st.name}`` — passed and returned by value."""')
        lines.append("")
        lines.append("    _fields_ = [")
        for f in st.fields:
            if f.type_name == "String":
                raise BindError(f"unsupported String field '{st.name}.{f.name}' in Python binding")
            ctype = _py_ctype_for(f.type_name, known_structs)
            lines.append(f'        ("{f.name}", {ctype}),')
        lines.append("    ]")
        lines.append("")

    for en in spec.enums:
        for i, v in enumerate(en.variants):
            lines.append(f"{en.name}_{v} = {i}")
        lines.append("")

    # ``argtypes``/``restype`` assignments. Doing this once at module load time
    # means every subsequent call is correctly typed.
    divider = "# " + "-" * 73
    if spec.functions:
        lines.append(divider)
        lines.append("# ctypes argtypes / restype — v4.27.0: no more silent ABI corruption")
        lines.append(divider)
        lines.append("")
    if any(fn.return_type == "String" for fn in spec.functions):
        lines.append("_lib.__mn_str_free.argtypes = [ctypes.c_void_p, ctypes.c_int64]")
        lines.append("_lib.__mn_str_free.restype = None")
    for fn in spec.functions:
        argtypes = ", ".join(_py_ctype_for(p.type_name, known_structs) for p in fn.params)
        restype = _py_ctype_for(fn.return_type, known_structs)
        lines.append(f"_lib.{fn.name}.argtypes = [{argtypes}]")
        if restype == "None":
            lines.append(f"_lib.{fn.name}.restype = None")
        else:
            lines.append(f"_lib.{fn.name}.restype = {restype}")
    if spec.functions:
        lines.append("")

    # Python wrapper functions — convert ``str``→``_MnString`` on input and
    # ``_MnString``→``str`` on output so callers work with native Python types.
    for fn in spec.functions:
        py_params = ", ".join(
            f"{p.name}: {_py_annotation_for(p.type_name, known_structs)}" for p in fn.params
        )
        py_ret = _py_annotation_for(fn.return_type, known_structs)
        lines.append(f"def {fn.name}({py_params}) -> {py_ret}:")
        # Marshal inputs
        call_args: list[str] = []
        for p in fn.params:
            if p.type_name == "String":
                call_args.append(f"_MnString.from_str({p.name})")
            else:
                call_args.append(p.name)
        if any(p.type_name == "String" for p in fn.params):
            # Keep Python-owned UTF-8 buffers alive until result decoding finishes.
            lines.append(f"    _args = ({', '.join(call_args)},)")
            call_expr = f"_lib.{fn.name}(*_args)"
        else:
            call_expr = f"_lib.{fn.name}({', '.join(call_args)})"
        if fn.return_type == "String":
            lines.append(f"    _result = {call_expr}")
            lines.append("    try:")
            lines.append("        return _result.to_str()")
            lines.append("    finally:")
            lines.append("        if _result.is_heap:")
            lines.append("            _lib.__mn_str_free(_result.ptr, _result._lenheap)")
        elif fn.return_type == "Void":
            lines.append(f"    {call_expr}")
        else:
            lines.append(f"    return {call_expr}")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# TypeScript binding generation
# ---------------------------------------------------------------------------


def generate_typescript(spec: BindingSpec) -> str:
    """Generate TypeScript type declarations."""
    lines = [
        f"// Auto-generated TypeScript bindings for {spec.module_name}",
        "",
    ]

    for st in spec.structs:
        lines.append(f"export interface {st.name} {{")
        for f in st.fields:
            ts_ty = TYPE_MAP_TS.get(f.type_name, "any")
            lines.append(f"  {f.name}: {ts_ty};")
        lines.append("}")
        lines.append("")

    for en in spec.enums:
        lines.append(f"export enum {en.name} {{")
        for v in en.variants:
            lines.append(f"  {v},")
        lines.append("}")
        lines.append("")

    for fn in spec.functions:
        ts_params = ", ".join(f"{p.name}: {TYPE_MAP_TS.get(p.type_name, 'any')}" for p in fn.params)
        ts_ret = TYPE_MAP_TS.get(fn.return_type, "any")
        lines.append(f"export declare function {fn.name}({ts_params}): {ts_ret};")

    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Go binding generation
# ---------------------------------------------------------------------------


def generate_go(spec: BindingSpec) -> str:
    """Generate Go cgo binding file."""
    lines = [
        f"// Auto-generated Go bindings for {spec.module_name}",
        f"package {spec.module_name}",
        "",
        "// #cgo LDFLAGS: -L. -l" + spec.module_name,
        "// #include <stdint.h>",
        'import "C"',
        "",
    ]

    for fn in spec.functions:
        go_params = ", ".join(
            f"{p.name} {TYPE_MAP_GO.get(p.type_name, 'int64')}" for p in fn.params
        )
        go_ret = TYPE_MAP_GO.get(fn.return_type, "int64")
        ret_decl = f" {go_ret}" if go_ret else ""
        lines.append(f"func {fn.name.title()}({go_params}){ret_decl} {{")
        if go_ret:
            c_args = ", ".join(f"C.int64_t({p.name})" for p in fn.params)
            lines.append(f"\treturn {go_ret}(C.{fn.name}({c_args}))")
        else:
            c_args = ", ".join(f"C.int64_t({p.name})" for p in fn.params)
            lines.append(f"\tC.{fn.name}({c_args})")
        lines.append("}")
        lines.append("")

    for st in spec.structs:
        lines.append(f"type {st.name} struct {{")
        for f in st.fields:
            go_ty = TYPE_MAP_GO.get(f.type_name, "int64")
            lines.append(f"\t{f.name.title()} {go_ty}")
        lines.append("}")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Rust scalar bindings
# ---------------------------------------------------------------------------

# Mapanare type -> (Rust, LLVM). Bool needs a guaranteed extension convention.
_RUST_TYPES = {"Int": ("i64", "i64"), "Float": ("f64", "double"), "Void": ("()", "void")}
_RUST_FORMAT = "mapanare.rust-bindings"
_RUST_KEYWORDS = frozenset(
    """_ as async await break const continue crate dyn else enum extern false fn for if
    impl in let loop match mod move mut pub ref return self Self static struct super trait
    true type unsafe use where while abstract become box do final gen macro override priv
    try typeof unsized virtual yield""".split()
)


def select_rust_exports(spec: BindingSpec, names: list[str]) -> BindingSpec:
    """Restrict the declared API, without changing linker visibility."""
    if len(set(names)) != len(names):
        raise BindError("duplicate Rust --export")
    missing = set(names) - {fn.name for fn in spec.functions}
    if missing:
        raise BindError(f"unknown Rust export: {', '.join(sorted(missing))}")
    return BindingSpec(spec.module_name, [fn for fn in spec.functions if fn.name in names])


def generate_rust(spec: BindingSpec) -> str:
    """Generate declarations only. The CLI verifies the compiled library."""
    if spec.structs or spec.enums:
        raise BindError("Rust ABI v1 does not support structs or enums")
    if not spec.functions:
        raise BindError("no functions to export for Rust")
    for name in [spec.module_name, *(fn.name for fn in spec.functions)]:
        if not name.isascii() or not name.isidentifier() or name in _RUST_KEYWORDS:
            raise BindError(f"unsupported Rust identifier '{name}'")
    lines = [
        f"// Generated by mapanare bind --lang rust for {spec.module_name} (ABI v1).",
        '#[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]',
        'compile_error!("Mapanare Rust ABI v1 requires Linux x86-64");',
        f'#[link(name = "{spec.module_name}")]',
        'unsafe extern "C" {',
    ]
    for fn in spec.functions:
        params: list[str] = []
        for i, param in enumerate(fn.params):
            if param.type_name not in ("Int", "Float"):
                raise BindError(
                    f"unsupported Rust type '{param.type_name}' in {fn.name}.{param.name}"
                )
            params.append(f"arg{i}: {_RUST_TYPES[param.type_name][0]}")
        if fn.return_type not in _RUST_TYPES:
            raise BindError(f"unsupported Rust type '{fn.return_type}' in {fn.name} return")
        result = _RUST_TYPES[fn.return_type][0]
        lines.append(f"    pub fn {fn.name}({', '.join(params)}) -> {result};")
    return "\n".join([*lines, "}", ""])


def rust_manifest(spec: BindingSpec, library: Path, llvm_ir: str, compiler_version: str) -> str:
    """Describe the selected declarations after the library and symbols load."""
    from mapanare.targets import get_target
    from mapanare.types import program_function_name

    target = get_target("x86_64-linux-gnu").triple
    if f'target triple = "{target}"' not in llvm_ir.splitlines():
        raise BindError(f"Rust ABI v1 requires target {target}")

    exports = []
    for fn in spec.functions:
        # Only the emitter's direct C definitions with plain scalar arguments
        # qualify. Fail closed on linkage, calling convention or type changes.
        result, ir_result = _RUST_TYPES[fn.return_type]
        args = ", ".join(rf"{_RUST_TYPES[p.type_name][1]} (?:noundef )?%[\w.]+" for p in fn.params)
        symbol = program_function_name(fn.name)
        signature = rf"^define (?:noundef )?{ir_result} @{re.escape(symbol)}\({args}\)"
        if not re.search(signature, llvm_ir, re.MULTILINE):
            raise BindError(f"compiled signature mismatch for Rust export '{fn.name}'")
        exports.append(
            {
                "name": fn.name,
                "params": [
                    {"name": p.name, "type": _RUST_TYPES[p.type_name][0]} for p in fn.params
                ],
                "return_type": result,
            }
        )
    with library.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    data = {
        "format": _RUST_FORMAT,
        "abi_version": 1,
        "module": spec.module_name,
        "compiler_version": compiler_version,
        "target": target,
        "calling_convention": "C",
        "library": library.name,
        "library_sha256": digest,
        "exports": exports,
    }
    return json.dumps(data, indent=2) + "\n"


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def generate_bindings(source: str, lang: str, module_name: str = "module") -> str:
    """Generate FFI bindings for the given language."""
    return render_bindings(extract_binding_spec(source, module_name), lang)


def render_bindings(spec: BindingSpec, lang: str) -> str:
    """Render the exact API whose symbols will be checked by the CLI."""
    if lang == "python":
        return generate_python(spec)
    elif lang in ("ts", "typescript"):
        return generate_typescript(spec)
    elif lang == "go":
        return generate_go(spec)
    elif lang == "rust":
        return generate_rust(spec)
    else:
        raise ValueError(f"Unsupported language: {lang}. Use: python, ts, go, rust")


# Load in a fresh process so an old library at the destination cannot mask a
# broken build. No user function is called. For Python, also exercise the
# generated ctypes declarations before publishing the pair.
_PROBE = """\
import ctypes, runpy, sys
library, wrapper, *exports = sys.argv[1:]
lib = ctypes.CDLL(library)
for name in exports:
    lib[name]
if wrapper.endswith(".py"):
    runpy.run_path(wrapper)
"""


def build_binding_library(
    spec: BindingSpec, wrapper: Path, library: Path, llvm_ir: str, runtime_dir: Path
) -> None:
    """Build and validate a new library entirely inside the staging directory."""
    tc = detect_toolchain()
    if not tc or not tc.clang:
        raise BindError("clang is required to compile bindings")
    env = invocation_env(tc)
    ir = library.with_suffix(".ll")
    obj = library.with_suffix(".o")
    ir.write_text(llvm_ir, encoding="utf-8")
    link = [tc.compiler, "-shared", str(obj), "-o", str(library)]
    archive = Path(tc.rt_archive) if tc.rt_archive else runtime_dir / "libmapanare_rt.a"
    if archive.is_file() and (tc.rt_archive or os.name != "nt"):
        link.append(str(archive))
    if tc.needs_libm_flag:
        link.append("-lm")
    if tc.needs_pthread_flag:
        link.append("-lpthread")
    if sys.platform.startswith("linux"):
        link.extend(["-ldl", "-Wl,-z,defs"])
    elif sys.platform == "darwin":
        link.extend(["-framework", "Metal", "-framework", "Foundation"])

    probe = [sys.executable, "-I", "-B", "-c", _PROBE, str(library), str(wrapper)]
    probe.extend(fn.name for fn in spec.functions)
    for step, command in (
        ("compile", [tc.clang, "-c", "-fPIC", "-O2", str(ir), "-o", str(obj)]),
        ("link", link),
        ("load and verify exports", probe),
    ):
        proc = subprocess.run(command, env=env, capture_output=True, text=True, timeout=120)
        if proc.returncode:
            raise BindError(f"failed to {step} bindings: {proc.stderr.strip() or proc.returncode}")
        if step == "link" and not library.is_file():
            raise BindError(f"linker did not produce {library.name}")


def check_binding_outputs(
    source: Path, wrapper: Path, library: Path, header: str, manifest: Path | None = None
) -> None:
    """Allow a rebuild of generated artifacts, never an unrelated source file."""
    for dest in (wrapper, library, manifest):
        if dest is None:
            continue
        if dest.is_symlink() or (dest.exists() and (not dest.is_file() or dest.samefile(source))):
            raise BindError(f"refusing to overwrite {dest}")
    if wrapper.exists():
        with wrapper.open("rb") as previous:
            if previous.readline(4096).rstrip(b"\r\n") != header.encode("utf-8"):
                raise BindError(f"refusing to overwrite existing file {wrapper}")
    elif library.exists():
        raise BindError(f"refusing to overwrite unrelated library {library}")
    if manifest is not None and (manifest.exists() or library.exists()):
        if not wrapper.exists() or not manifest.exists():
            raise BindError(f"refusing to overwrite incomplete Rust bindings for {source.stem}")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if (
            not isinstance(data, dict)
            or data.get("format") != _RUST_FORMAT
            or data.get("abi_version") != 1
            or data.get("module") != source.stem
            or data.get("library") != library.name
        ):
            raise BindError(f"refusing to overwrite unrelated manifest {manifest}")
        if library.exists():
            with library.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != data.get("library_sha256"):
                    raise BindError(f"refusing to overwrite modified library {library}")


def publish_bindings(
    wrapper: Path, library: Path, output: Path, manifest: Path | None = None
) -> None:
    """Replace the wrapper last and roll back all earlier replacements on error."""
    replaced: list[tuple[Path, Path]] = []
    try:
        for staged in (library, manifest):
            if staged is None:
                continue
            dest = output / staged.name
            backup = staged.with_suffix(".previous")
            if dest.exists():
                shutil.copy2(dest, backup)
            staged.replace(dest)
            replaced.append((dest, backup))
        wrapper.replace(output / wrapper.name)
    except OSError:
        for dest, backup in reversed(replaced):
            if backup.exists():
                backup.replace(dest)
            else:
                dest.unlink()
        raise
