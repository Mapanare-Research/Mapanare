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


def _pack_rules(memo: dict[int, Any]) -> list[dict[str, Any]]:
    """Intern repeated symbols and options across all productions."""
    pool: list[dict[str, Any]] = []
    indices: dict[str, int] = {}

    def index(item: dict[str, Any]) -> int:
        # Include *all* fields. Two occurrences of the same terminal can
        # differ in filter_out even though Lark compares them by name.
        key = json.dumps(item, separators=(",", ":"))
        if key not in indices:
            indices[key] = len(pool)
            pool.append(item)
        return indices[key]

    for key, rule in memo.items():
        if rule["__type__"] == "Rule":
            if rule.keys() != {"__type__", "origin", "expansion", "order", "alias", "options"}:
                raise ValueError("Unsupported Lark rule format")
            memo[key] = [
                index(rule["origin"]),
                [index(symbol) for symbol in rule["expansion"]],
                rule["order"],
                rule["alias"],
                index(rule["options"]),
            ]
    return pool


def _unpack_rules(memo: dict[int, Any], pool: list[dict[str, Any]]) -> None:
    """Rebuild only grammar data. Lark still binds each parser's callbacks."""
    from lark.grammar import NonTerminal, RuleOptions, Terminal

    types: dict[str, Any] = {
        "Terminal": Terminal,
        "NonTerminal": NonTerminal,
        "RuleOptions": RuleOptions,
    }
    objects = [types[item["__type__"]].deserialize(item, {}) for item in pool]
    for key, rule in memo.items():
        if isinstance(rule, list):
            origin, expansion, order, alias, options = rule
            memo[key] = Rule(
                objects[origin], [objects[i] for i in expansion], order, alias, objects[options]
            )


def _compact_states(table: dict[str, Any]) -> None:
    """Represent shifts by destination, reductions by complemented rule ID."""
    # Lark's integer parser numbers both states and symbols densely from zero.
    # Keep the column order within each row for identical diagnostics.
    tokens = table["tokens"]
    states = table["states"]
    table["tokens"] = [tokens[i] for i in range(len(tokens))]
    table["states"] = [
        [list(row), [~arg["@"] if reduce else arg for reduce, arg in row.values()]]
        for row in (states[i] for i in range(len(states)))
    ]


class _CompactLALR:
    """Lark loader plug-in for the compact table only. Lark still owns parsing."""

    @staticmethod
    def deserialize(
        data: dict[str, Any], memo: dict[int, Any], callbacks: Any, debug: bool = False
    ) -> Any:
        # Keep private implementation dependencies inside the cache-miss guard.
        from lark.parsers.lalr_analysis import IntParseTable, Reduce, Shift
        from lark.parsers.lalr_parser import LALR_Parser, _Parser

        # Share one immutable action pair per target. For the Mapanare grammar
        # this avoids over 33,000 deserializations of memoized rule references.
        rows = data["states"]
        actions: dict[int, tuple[Any, int | Rule]] = {i: (Shift, i) for i in range(len(rows))}
        actions.update({~i: (Reduce, rule) for i, rule in memo.items() if isinstance(rule, Rule)})
        token = data["tokens"].__getitem__
        action = actions.__getitem__
        states = {
            i: dict(zip(map(token, keys), map(action, codes), strict=True))
            for i, (keys, codes) in enumerate(rows)
        }
        # Lark's untyped constructor returns the same table as its stock loader.
        new_table = cast(Any, IntParseTable)
        table = new_table(states, data["start_states"], data["end_states"])
        parser = LALR_Parser.__new__(LALR_Parser)
        parser._parse_table = table
        parser.parser = _Parser(table, callbacks, debug)
        return parser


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


def _shared_lexer() -> Any:
    """Let contextual states share compiled expressions for common terminals."""
    from itertools import groupby

    from lark.lexer import BasicLexer, ContextualLexer, Scanner, _create_unless

    # These private hooks are optional. Never change Lark's global classes.
    if not hasattr(ContextualLexer, "BasicLexer") or not hasattr(Scanner, "_build_mres"):
        return ContextualLexer

    class SharedScanner(Scanner):
        def _build_mres(self, terminals: Any, max_size: int) -> Any:
            # Lark already splits long alternations into ordered groups. Keep
            # the expensive patterns separate so re can reuse them in every
            # state, preserving token priority and Lark's own match logic.
            build = cast(Any, super()._build_mres)
            parts: list[Any] = []
            for _, run in groupby(terminals, key=lambda t: type(t.pattern)):
                parts.extend(build(list(run), max_size))
            return parts

    class SharedLexer(BasicLexer):
        def _build_scanner(self) -> Any:
            if self.user_callbacks or self.use_bytes:
                return super()._build_scanner()
            terminals, self.callback = cast(Any, _create_unless)(
                self.terminals, self.g_regex_flags, self.re, self.use_bytes
            )
            return cast(Any, SharedScanner)(terminals, self.g_regex_flags, self.re, self.use_bytes)

    class SharedContext(ContextualLexer):
        BasicLexer = SharedLexer

    return SharedContext


def _read_table(
    path: Path, key: bytes, transformer: Transformer[Any, Any], postlex: Any = None
) -> Lark | None:
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 8 * 1024 * 1024:
            return None
        if sys.platform != "win32" and (info.st_uid != os.getuid() or info.st_mode & 0o022):
            return None
        checksum, _, payload = path.read_bytes().partition(b"\n")
        if checksum != hashlib.sha256(key + payload).hexdigest().encode("ascii"):
            return None
        data, memo, pool = json.loads(payload)
        # JSON stringifies the integer keys in Lark's rule and terminal memo.
        memo = {int(k): v for k, v in memo.items()}
        _unpack_rules(memo, pool)
        load = getattr(Lark, "_load_from_dict")
        plugins: dict[str, Any] = {"LALR_Parser": _CompactLALR}
        # Older versions have different lazy scanner APIs. They can still
        # use the compact parse table with the unmodified Lark lexer.
        if lark.__version__ == "1.3.1":
            plugins["ContextualLexer"] = _shared_lexer()
        return cast(
            Lark,
            load(data, memo, transformer=transformer, postlex=postlex, _plugins=plugins),
        )
    except Exception:
        # An unreadable, damaged or incompatible table is always a cache miss.
        return None


def _save_table(path: Path, key: bytes, parser: Lark) -> None:
    tmp: Path | None = None
    try:
        # Lark's native disk cache uses pickle. Use the JSON representation
        # from lark.tools.serialize and bind fresh compiler callbacks on load.
        data, memo = parser.memo_serialize([TerminalDef, Rule])
        pool = _pack_rules(memo)
        _compact_states(data["parser"]["parser"])
        # Lark can expose the live options dict here. Keep it intact.
        live = ("transformer", "postlex")
        data["options"] = {k: v for k, v in data["options"].items() if k not in live}
        payload = json.dumps([data, memo, pool], separators=(",", ":")).encode("utf-8")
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


def build_parser(grammar: str, transformer: Transformer[Any, Any], postlex: Any = None) -> Lark:
    """Prepare a compiler parser, invalidating tables when any input changes."""
    path = _cache_path()
    # Imported grammars would also depend on files outside the source string.
    if path is None or "%import" in grammar:
        return Lark(grammar, parser="lalr", transformer=transformer, postlex=postlex)
    # The line filter decides which terminals each lexer state must keep.
    keep = ",".join(postlex.always_accept) if postlex is not None else ""
    version = f"lalr-compact-v3:{keep}:{lark.__version__}:{sys.version_info[:2]}:"
    key = hashlib.sha256((version + grammar).encode("utf-8")).digest()
    parser = _read_table(path, key, transformer, postlex)
    if parser is not None:
        return parser
    parser = Lark(grammar, parser="lalr", transformer=transformer, postlex=postlex)
    _save_table(path, key, parser)
    return parser
