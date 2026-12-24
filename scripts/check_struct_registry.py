#!/usr/bin/env python3
"""Check the native compiler's field layout of its own structs.

Every ``struct Name`` in ``mapanare/self/*.mn`` is compared with the
``%struct.Name = type { ... }`` definition that the built compiler emits for the
same source: same number of fields, same order, same types.

Background
----------
The emitter used to keep a table of field names by hand
(``build_internal_struct_list``). The table went stale between v4.132.0 and
v4.142.0 and miscompiled about half of the emitter's own data flow. Two
generations agreed with each other because both were wrong in the same way, so
the fixed-point check did not see it.

Field order now comes from MIR metadata and the table is gone. A check of the
table alone would pass by looking at nothing. This script therefore needs a
compiler, and fails when it compares no structs. If the hand-written tables come
back they are checked too.

A type definition cannot show two fields of one type trading places.
``tests/self_hosted/test_struct_field_layout.py`` runs a program for that.

    python3 scripts/check_struct_registry.py [--compiler mnc] [--self-dir DIR]

Exit 0 when every struct agrees, 1 on drift, 2 when nothing could be checked.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

SELF_DIR = Path(__file__).resolve().parent.parent / "mapanare" / "self"
SKIP_FILES = {"mnc_all.mn", "stage2.ll", "stage3.ll", "main.ll"}

# Matches ``struct Name {`` (brace-form) or ``struct Name:`` (colon-form,
# v5.14.0 Te.1). Captures the struct name and (group 2) the body delimiter
# so ``parse_struct_defs`` can dispatch on form.
STRUCT_HEADER_RE = re.compile(r"^(\s*)(?:pub\s+)?struct\s+([A-Z][A-Za-z0-9_]*)\s*([\{:])")

# Matches a struct field: ``field_name: TypeExpr`` (with optional ``mut``,
# optional trailing comma). Stops at the first token that isn't a valid
# field identifier, which handles embedded nested structs safely.
FIELD_RE = re.compile(r"^\s*(?:mut\s+)?([a-zA-Z_][a-zA-Z0-9_]*)\s*:\s*([^/]*)")

# Matches ``list.push(make_entry("Name", ["field", ...]))``.
MAKE_ENTRY_RE = re.compile(
    r"""make_entry\(
        \s*"([A-Z][A-Za-z0-9_]*)"\s*,       # struct name
        \s*\[\s*(.*?)\s*\]\s*               # [ "f1", "f2", ... ]
        \)""",
    re.VERBOSE | re.DOTALL,
)

# Matches ``register_internal_struct(s, "Name", ["field", ...])``.
REGISTER_RE = re.compile(
    r"""register_internal_struct\(\s*\w+\s*,
        \s*"([A-Z][A-Za-z0-9_]*)"\s*,
        \s*\[\s*(.*?)\s*\]\s*\)""",
    re.VERBOSE | re.DOTALL,
)

# Extracts the quoted strings from a list literal body.
QUOTED_RE = re.compile(r'"([^"]*)"')

# Internal structs that live in pipelines the registry does not need to
# track (emitter-private or test scaffolding). Match the struct name by regex;
# inline-commented ``// registry:omit`` on the struct header also exempts it.
REGISTRY_OMIT = {"StringBuilder", "MessagePart"}


def parse_struct_defs(path: Path) -> dict[str, list[str]]:
    """Return a ``{struct_name: [field_names]}`` map for ``path``."""
    return {name: [f for f, _ in fields] for name, fields in parse_typed_structs(path).items()}


def parse_typed_structs(path: Path) -> dict[str, list[tuple[str, str]]]:
    """Return ``{struct_name: [(field_name, type_text)]}`` for ``path``.

    Handles both brace-form ``struct Name { ... }`` and colon-form
    ``struct Name:`` with indented body (v5.14.0 Te.1). For colon-form,
    the body terminates at the first non-blank, non-comment line whose
    indent is <= the struct header's indent (mirror of the indent-tracking
    logic in ``mapanare/parser.py::_indent_to_braces``).
    """
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    out: dict[str, list[tuple[str, str]]] = {}
    i = 0
    while i < len(lines):
        m = STRUCT_HEADER_RE.match(lines[i])
        if not m:
            i += 1
            continue
        header_indent = len(m.group(1))
        name = m.group(2)
        delim = m.group(3)
        # ``// registry:omit`` on the same or preceding line skips the struct.
        header_line = lines[i]
        if "registry:omit" in header_line:
            i += 1
            continue
        if i > 0 and "registry:omit" in lines[i - 1]:
            i += 1
            continue
        fields: list[tuple[str, str]] = []
        j = i + 1
        if delim == "{":
            # Brace-form: track brace depth; nested ``{ ... }`` in default
            # values don't falsely close the struct.
            depth = 1
            while j < len(lines) and depth > 0:
                line = lines[j]
                for ch in line:
                    if ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                if depth == 0:
                    break
                field_m = FIELD_RE.match(line)
                if field_m:
                    fields.append((field_m.group(1), field_m.group(2).strip().rstrip(",")))
                j += 1
        else:
            # Colon-form: body terminates at first non-blank, non-comment
            # line whose indent is <= header_indent.
            while j < len(lines):
                line = lines[j]
                stripped = line.strip()
                if stripped == "" or stripped.startswith("//"):
                    j += 1
                    continue
                line_indent = len(line) - len(line.lstrip())
                if line_indent <= header_indent:
                    break
                field_m = FIELD_RE.match(line)
                if field_m:
                    fields.append((field_m.group(1), field_m.group(2).strip().rstrip(",")))
                j += 1
        out[name] = fields
        # A colon-form body ends on the next declaration, so look at that line again.
        i = j + 1 if delim == "{" else j
    return out


def parse_registry(emit_llvm_path: Path) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Return (``make_entry`` map, ``register_internal_struct`` map)."""
    text = emit_llvm_path.read_text(encoding="utf-8")
    make_map: dict[str, list[str]] = {}
    for m in MAKE_ENTRY_RE.finditer(text):
        name = m.group(1)
        fields = QUOTED_RE.findall(m.group(2))
        make_map[name] = fields
    reg_map: dict[str, list[str]] = {}
    for m in REGISTER_RE.finditer(text):
        name = m.group(1)
        fields = QUOTED_RE.findall(m.group(2))
        reg_map[name] = fields
    return make_map, reg_map


def diff_fields(expected: list[str], actual: list[str]) -> list[str]:
    """Return a list of human-readable diff lines, empty on match."""
    if expected == actual:
        return []
    diffs: list[str] = []
    if len(expected) != len(actual):
        diffs.append(f"  arity: source has {len(expected)} fields, registry has {len(actual)}")
    for idx in range(max(len(expected), len(actual))):
        exp = expected[idx] if idx < len(expected) else "<missing>"
        act = actual[idx] if idx < len(actual) else "<missing>"
        if exp != act:
            diffs.append(f"  [{idx}] source={exp!r}  registry={act!r}")
    return diffs


SCALARS = {
    "Int": "i64",
    "Float": "double",
    "Bool": "i1",
    "String": "{ptr, i64}",
}
GENERICS = {
    "List": "{ptr, i64, i64, i64, i64}",
    "Option": "{i1, ptr}",
    "Map": "ptr",
}
ENUM_RE = re.compile(r"^\s*(?:pub\s+)?enum\s+([A-Z][A-Za-z0-9_]*)", re.MULTILINE)
EMITTED_RE = re.compile(r"^%struct\.([A-Za-z0-9_]+) = type \{(.*)\}\s*$", re.MULTILINE)


def split_types(body: str) -> list[str]:
    """Split ``i64, {ptr, i64}`` at its outer commas."""
    parts, depth, start = [], 0, 0
    for at, char in enumerate(body):
        depth += (char in "{[<(") - (char in "}]>)")
        if char == "," and depth == 0:
            parts.append(body[start:at].strip())
            start = at + 1
    parts.append(body[start:].strip())
    return [part for part in parts if part]


def expected_type(source_type: str, structs: set[str], enums: set[str]) -> str | None:
    """Return the LLVM type of a field, or None if this script does not know it."""
    head = source_type.split("<")[0].strip()
    if source_type in SCALARS:
        return SCALARS[source_type]
    if head in GENERICS and "<" in source_type:
        return GENERICS[head]
    if source_type in structs:
        return f"%struct.{source_type}"
    if source_type in enums:
        return f"%enum.{source_type}"
    return None


def check_layout(
    source: dict[str, list[tuple[str, str]]], enums: set[str], module: str
) -> list[str]:
    """Compare declared fields with the emitted definitions. Report every struct at fault."""
    problems: list[str] = []
    emitted: dict[str, list[str]] = {}
    for match in EMITTED_RE.finditer(module):
        if match[1] in emitted:
            problems.append(f"{match[1]}: defined twice in the emitted module")
        emitted[match[1]] = split_types(match[2])
    for name in sorted(set(emitted) - set(source)):
        problems.append(f"{name}: emitted, but no source struct has this name")
    for name, fields in source.items():
        if name not in emitted:
            problems.append(f"{name}: declared in the source, missing from the emitted module")
            continue
        actual = emitted[name]
        if len(actual) != len(fields):
            problems.append(f"{name}: {len(fields)} fields declared, {len(actual)} emitted")
            continue
        for at, ((field, text), got) in enumerate(zip(fields, actual)):
            want = expected_type(text, set(source), enums)
            if want is None:
                problems.append(f"{name}.{field}: no known layout for type {text!r}")
            elif want != got:
                problems.append(f"{name}.{field} (field {at}, {text}): want {want}, emitted {got}")
    return problems


def emit_module(compiler: Path, self_dir: Path) -> str:
    """Have the built compiler emit its own source."""
    source = self_dir / "mnc_all.mn"
    result = subprocess.run(
        [str(compiler), "emit-llvm", str(source)], capture_output=True, timeout=120
    )
    if result.returncode or not result.stdout:
        detail = result.stderr.decode(errors="replace").strip()[:400]
        raise RuntimeError(f"{compiler} could not compile {source}: {detail}")
    return result.stdout.decode()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Check the native layout of compiler structs.")
    parser.add_argument("--self-dir", type=Path, default=SELF_DIR)
    parser.add_argument("--compiler", type=Path, help="default: mnc-stage1 in --self-dir")
    parser.add_argument("--module", type=Path, help="read this LLVM module, run no compiler")
    options = parser.parse_args(argv[1:])
    self_dir = options.self_dir
    if not self_dir.exists():
        print(f"error: {self_dir} does not exist", file=sys.stderr)
        return 2

    # Collect all struct defs across the modular self-hosted sources.
    all_structs: dict[str, tuple[Path, list[str]]] = {}
    for mn in sorted(self_dir.glob("*.mn")):
        if mn.name in SKIP_FILES:
            continue
        for name, fields in parse_struct_defs(mn).items():
            if name in REGISTRY_OMIT:
                continue
            # The first-wins rule matches Mapanare's concat+compile semantics.
            if name not in all_structs:
                all_structs[name] = (mn, fields)

    registry_path = self_dir / "emit_llvm.mn"
    if not registry_path.exists():
        print(f"error: {registry_path} does not exist", file=sys.stderr)
        return 2

    make_map, reg_map = parse_registry(registry_path)

    violations: list[str] = []

    # Rule 1: every registered struct must exist in source with matching fields.
    for name, registry_fields in make_map.items():
        if name not in all_structs:
            violations.append(
                f"{registry_path.name}: registry lists {name!r} in "
                f"build_internal_struct_list, but no matching struct definition "
                f"found in mapanare/self/*.mn"
            )
            continue
        source_path, source_fields = all_structs[name]
        diffs = diff_fields(source_fields, registry_fields)
        if diffs:
            violations.append(
                f"{source_path.name}: struct {name} drift "
                f"(registry at emit_llvm.mn::build_internal_struct_list):"
            )
            violations.extend(diffs)

    # Rule 2: register_all_internal_structs must match build_internal_struct_list
    # for every name present in both.
    for name in sorted(set(make_map) & set(reg_map)):
        if make_map[name] != reg_map[name]:
            violations.append(
                f"emit_llvm.mn: struct {name} registered with different field lists "
                f"in build_internal_struct_list vs register_all_internal_structs"
            )

    # Rule 3: the definitions the compiler emits must match the source.
    whole = self_dir / "mnc_all.mn"
    if not whole.exists():
        print(f"error: {whole} does not exist. Run scripts/concat_self.py", file=sys.stderr)
        return 2
    source = parse_typed_structs(whole)
    if options.module:
        module = options.module.read_text(encoding="utf-8")
    else:
        compiler = options.compiler or self_dir / "mnc-stage1"
        if not compiler.exists():
            print(
                f"error: nothing checked, {compiler} does not exist. "
                "Run python scripts/build_stage1.py first",
                file=sys.stderr,
            )
            return 2
        try:
            module = emit_module(compiler, self_dir)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            print(f"error: nothing checked. {error}", file=sys.stderr)
            return 2
    if not source or not EMITTED_RE.search(module):
        print(
            (
                f"error: nothing checked, {len(source)} source structs and no emitted ones"
                if source
                else f"error: nothing checked, no structs in {whole}"
            ),
            file=sys.stderr,
        )
        return 2
    violations += check_layout(source, set(ENUM_RE.findall(whole.read_text("utf-8"))), module)

    if violations:
        print("\n".join(violations))
        print(f"\ncheck_struct_registry: {len(violations)} violation(s)", file=sys.stderr)
        return 1

    fields_checked = sum(len(fields) for fields in source.values())
    legacy = f", {len(make_map) + len(reg_map)} legacy table entries" if make_map or reg_map else ""
    print(
        f"check_struct_registry: clean ({len(source)} structs, "
        f"{fields_checked} fields compared with emitted LLVM{legacy})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
