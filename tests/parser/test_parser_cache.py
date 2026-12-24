"""Cold and cached grammar paths must produce the same parser."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from lark import Lark, Transformer
from lark.exceptions import UnexpectedInput

from mapanare import _parser_cache as cache
from mapanare.parser import MapanareTransformer

GRAMMAR = 'start: "ok"'


@pytest.fixture
def table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("MAPANARE_NO_PARSER_CACHE", raising=False)
    return tmp_path / ".mapanare" / "parser-v1.cache"


def test_metadata_never_builds_the_grammar() -> None:
    subprocess.run(
        [
            sys.executable,
            "-c",
            "from unittest.mock import patch\n"
            "with patch('lark.Lark.__init__', side_effect=AssertionError):\n"
            "    import mapanare.cli\n",
        ],
        check=True,
    )


def test_reuses_tables_and_binds_fresh_transformer(
    table: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grammar = Path(cache.__file__).with_name("mapanare.lark").read_text(encoding="utf-8")
    first = MapanareTransformer()
    cold = cache.build_parser(grammar, first)
    assert cold.options.transformer is first
    source = "fn answer(x: Int) -> Int = x + 1"
    expected = cold.parse(source)
    assert table.is_file()

    def no_reanalysis(*args, **kwargs):
        pytest.fail("recompiled the exact same grammar")

    monkeypatch.setattr(Lark, "__init__", no_reanalysis)
    second = MapanareTransformer()
    warm = cache.build_parser(grammar, second)
    assert warm.options.transformer is second
    # Compare every transition, including symbols absent from the example.
    original = cold.parser.parser._parse_table
    restored = warm.parser.parser._parse_table
    assert restored.start_states == original.start_states
    assert restored.end_states == original.end_states
    assert restored.states == original.states
    assert warm.parse(source) == expected
    with pytest.raises(UnexpectedInput):
        warm.parse("fn broken(")


def test_incompatible_loader_rebuilds_from_grammar(
    table: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache.build_parser(GRAMMAR, Transformer())
    assert table.is_file()

    def unsupported(*args, **kwargs):
        raise TypeError("incompatible Lark API")

    monkeypatch.setattr(cache._CompactLALR, "deserialize", unsupported)
    parser = cache.build_parser(GRAMMAR, Transformer())
    parser.parse("ok")
    with pytest.raises(UnexpectedInput):
        parser.parse("other")


def test_cached_token_priority_and_diagnostics(table: Path) -> None:
    grammar = r"""
        start: ("let" NAME "=" atom | NAME "==" atom)+
        atom: NUMBER | NAME | "true"
        NAME: /[a-z][a-z0-9]*/
        NUMBER.2: /[0-9]+(\.[0-9]+)?/
        %ignore /[ \t]+/
    """
    cold = cache.build_parser(grammar, Transformer())
    warm = cache.build_parser(grammar, Transformer())
    for src in ("let letter = true", "letter == true1", "let age = 1.25 age == 2"):
        assert warm.parse(src) == cold.parse(src)
    for src in ("let let2 == true", "age == !", "age = 1"):
        with pytest.raises(UnexpectedInput) as original:
            cold.parse(src)
        with pytest.raises(type(original.value)) as restored:
            warm.parse(src)
        assert restored.value.pos_in_stream == original.value.pos_in_stream
        assert getattr(restored.value, "allowed", None) == getattr(original.value, "allowed", None)


def test_compact_rules(table: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The same literal is kept in one production and dropped in another.
    # The optional suffix adds an expansion with a missing child.
    grammar = """
        start: kept skipped ["?"] -> both
        !kept: "x"
        skipped: "x"
    """
    cold = cache.build_parser(grammar, Transformer())
    assert table.is_file()
    with monkeypatch.context() as patch:
        patch.setattr(Lark, "__init__", lambda *a, **kw: pytest.fail("cache miss"))
        cached = cache.build_parser(grammar, Transformer())
    for source in ["xx", "xx?"]:
        assert cached.parse(source) == cold.parse(source)
    assert len(cached.parse("xx").children[0].children) == 1
    assert not cached.parse("xx").children[1].children


def test_rejects_stale_and_damaged_tables(table: Path) -> None:
    cache.build_parser(GRAMMAR, Transformer()).parse("ok")
    old = table.read_bytes()
    changed = 'start: "new"'
    cache.build_parser(changed, Transformer()).parse("new")
    assert table.read_bytes() != old
    with pytest.raises(UnexpectedInput):
        cache.build_parser(changed, Transformer()).parse("ok")
    for damaged in [b"", old[:80], table.read_bytes()[:65] + old[65:]]:
        table.write_bytes(damaged)
        cache.build_parser(changed, Transformer()).parse("new")
        assert table.read_bytes() != damaged


def test_cache_disabled_or_unavailable(table: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAPANARE_NO_PARSER_CACHE", "1")
    cache.build_parser(GRAMMAR, Transformer()).parse("ok")
    assert not table.parent.exists()
    monkeypatch.delenv("MAPANARE_NO_PARSER_CACHE")
    table.parent.write_bytes(b"keep")
    cache.build_parser(GRAMMAR, Transformer()).parse("ok")
    assert table.parent.read_bytes() == b"keep"


def test_no_cache_in_shared_or_redirected_directory(table: Path) -> None:
    if os.name == "posix":
        table.parent.mkdir()
        table.parent.chmod(0o777)
        cache.build_parser(GRAMMAR, Transformer()).parse("ok")
        assert not table.exists()
        table.parent.chmod(0o700)
        target = table.parent / "unrelated"
        target.write_bytes(b"keep")
        table.symlink_to(target)
        cache.build_parser(GRAMMAR, Transformer()).parse("ok")
        assert table.is_symlink()
        assert target.read_bytes() == b"keep"
