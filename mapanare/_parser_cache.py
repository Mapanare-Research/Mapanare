"""Optional LALR table cache. Only the grammar is cached, never user programs."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any, cast

import lark
from lark import Lark, Transformer
from lark.grammar import Rule
from lark.lexer import TerminalDef


def _cache_path() -> Path | None:
    """Keep parser tables outside projects and shared temporary directories."""
    if os.environ.get("MAPANARE_NO_PARSER_CACHE"):
        return None
    try:
        root = Path.home() / ".mapanare"
        if not root.is_absolute():
            return None
        root.mkdir(mode=0o700, exist_ok=True)
        info = root.lstat()
        if not stat.S_ISDIR(info.st_mode):
            return None
        if sys.platform != "win32" and (info.st_uid != os.getuid() or info.st_mode & 0o022):
            return None
        path = root / "parser-v1.cache"
        if path.is_symlink():
            return None
        return path
    except (OSError, RuntimeError):
        return None


def _read_table(path: Path, key: bytes, transformer: Transformer[Any, Any]) -> Lark | None:
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 8 * 1024 * 1024:
            return None
        if sys.platform != "win32" and (info.st_uid != os.getuid() or info.st_mode & 0o022):
            return None
        checksum, _, payload = path.read_bytes().partition(b"\n")
        if checksum != hashlib.sha256(key + payload).hexdigest().encode("ascii"):
            return None
        data, memo = json.loads(payload)
        # JSON stringifies integer dictionary keys. Restore the two maps
        # looked up by integer IDs during Lark's deserialization.
        table = data["parser"]["parser"]
        table["states"] = {int(k): v for k, v in table["states"].items()}
        memo = {int(k): v for k, v in memo.items()}
        load = getattr(Lark, "_load_from_dict")
        return cast(Lark, load(data, memo, transformer=transformer))
    except Exception:
        # An unreadable, damaged or incompatible table is always a cache miss.
        return None


def _save_table(path: Path, key: bytes, parser: Lark) -> None:
    tmp: Path | None = None
    try:
        # Lark's native disk cache uses pickle. Use the JSON representation
        # from lark.tools.serialize and bind fresh compiler callbacks on load.
        data, memo = parser.memo_serialize([TerminalDef, Rule])
        # Lark can expose the live options dict here. Keep it intact.
        data["options"] = {k: v for k, v in data["options"].items() if k != "transformer"}
        payload = json.dumps([data, memo], separators=(",", ":")).encode("utf-8")
        checksum = hashlib.sha256(key + payload).hexdigest().encode("ascii")
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(checksum + b"\n" + payload)
        tmp.replace(path)
    except Exception:
        # A read-only home or an unsupported Lark format must not break builds.
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def build_parser(grammar: str, transformer: Transformer[Any, Any]) -> Lark:
    """Prepare a compiler parser, invalidating tables when any input changes."""
    path = _cache_path()
    # Imported grammars would also depend on files outside the source string.
    if path is None or "%import" in grammar:
        return Lark(grammar, parser="lalr", transformer=transformer)
    version = f"lalr-v1:{lark.__version__}:{sys.version_info[:2]}:"
    key = hashlib.sha256((version + grammar).encode("utf-8")).digest()
    parser = _read_table(path, key, transformer)
    if parser is not None:
        return parser
    parser = Lark(grammar, parser="lalr", transformer=transformer)
    _save_table(path, key, parser)
    return parser
