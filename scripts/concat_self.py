#!/usr/bin/env python3
"""Concatenate self-hosted compiler modules into a single .mn file.

Strips ``import self::*`` lines so the result can be compiled as a single
file without multi-module support.  Modules are ordered by dependency:
ast → lexer → parser → semantic → mir → lower_state → lower →
emit_llvm_ir → abi → mir_opt → ownership → emit_llvm → main.

Run without arguments to regenerate the seed input. Use --check to verify
the tracked snapshot without writing it. Both modes accept a custom path.
"""

import argparse
import re
from pathlib import Path

SELF_DIR = Path(__file__).resolve().parent.parent / "mapanare" / "self"

# Dependency order — leaves first, driver last
MODULE_ORDER = [
    "ast.mn",
    "lexer.mn",
    "parser.mn",
    "semantic.mn",
    "mir.mn",
    "lower_state.mn",
    "lower.mn",
    "emit_llvm_ir.mn",
    "abi.mn",
    "mir_opt.mn",
    "ownership.mn",
    "emit_llvm.mn",
    # Transpiler modules excluded: they define clashing symbols (new_token,
    # PyToken) and are not needed for core compiler operation — the compile
    # command shells out to an external transpiler binary.
    # "transpiler.mn",
    # "from_python.mn",
    # "from_php.mn",
    # "from_typescript.mn",
    # "from_go.mn",
    "main.mn",
]

IMPORT_RE = re.compile(r"^\s*import\s+self::")


def concat(out_path: str | None = None) -> str:
    parts: list[str] = [
        "// Auto-generated: all self-hosted compiler modules concatenated.",
        "// Do not edit — regenerate with: python scripts/concat_self.py",
        "",
    ]
    for mod in MODULE_ORDER:
        src = (SELF_DIR / mod).read_text(encoding="utf-8")
        lines = [ln for ln in src.splitlines() if not IMPORT_RE.match(ln)]
        parts.append(f"// ===== {mod} =====")
        parts.extend(lines)
        parts.append("")

    result = "\n".join(parts)
    if out_path:
        size = Path(out_path).write_bytes(result.encode("utf-8"))
        print(f"Wrote {size:,} bytes to {out_path}")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=SELF_DIR / "mnc_all.mn")
    parser.add_argument("--check", action="store_true", help="reject stale generated source")
    args = parser.parse_args()
    if args.check:
        # Windows Git checkouts can convert LF to CRLF. Only normalize
        # line endings here. Whitespace, ordering and EOF are significant.
        if not args.path.is_file() or args.path.read_text(encoding="utf-8") != concat():
            raise SystemExit(f"Missing or stale {args.path}. Run python scripts/concat_self.py")
        print(f"Verified {args.path}")
    else:
        concat(str(args.path))
