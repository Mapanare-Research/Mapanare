"""The LLVM driver should parse a source file once per invocation."""

from functools import partial
from pathlib import Path
from unittest.mock import patch

import pytest

from mapanare import cli, parser
from mapanare.mir_opt import MIROptLevel
from mapanare.modules import ModuleResolver


@pytest.mark.parametrize("ffi", [False, True])
def test_reuse_importing_root(tmp_path: Path, ffi: bool) -> None:
    filename = str(tmp_path / "app.mn")
    dep = tmp_path / "extra.mn"
    resolver = ModuleResolver()
    source = (
        "import extra {answer}\n"
        "fn exported() -> Int = answer()\n"
        "fn main():\n    print(answer())\n"
    )
    dep.write_text("pub fn answer() -> Int = 41\n", encoding="utf-8")
    compile_root = partial(cli._compile_to_llvm_ir, source, filename, MIROptLevel.O0, ffi_mode=ffi)
    with (
        patch.object(parser, "parse", wraps=parser.parse) as parse,
        patch.object(cli, "parse", parse),
    ):
        ir = compile_root(resolver=resolver)
    assert [call.kwargs["filename"] for call in parse.call_args_list] == [filename, str(dep)]
    if ffi:
        assert "@exported(" in ir
    # Compilation must still observe changes in dependencies between calls.
    dep.write_text("pub fn answer() -> Int = 42\n", encoding="utf-8")
    changed = compile_root(resolver=resolver)
    assert "i64 41" in ir and "i64 42" in changed
    assert changed == compile_root()
