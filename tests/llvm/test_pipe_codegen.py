"""Pipe definitions in the Python compiler's LLVM backend.

Neither compiler can spawn a pipe yet: a pipe definition compiles, its
agents are emitted as usual, the pipe itself emits nothing, and ``spawn`` on
a pipe is an error.
"""

from __future__ import annotations

import textwrap

import pytest

from mapanare.cli import _compile_to_llvm_ir
from mapanare.semantic import SemanticErrors

PIPE = textwrap.dedent("""\
    agent Doubler:
        input messages: Int
        output results: Int
        fn handle(x: Int) -> Int = x * 2

    agent Adder:
        input messages: Int
        output results: Int
        fn handle(x: Int) -> Int = x + 1

    pipe Transform:
        Doubler |> Adder

    """)


def test_pipe_definition_compiles() -> None:
    ir = _compile_to_llvm_ir(PIPE + "fn main():\n    print(str(0))\n", "pipe.mn")
    assert "Transform" not in ir


def test_spawning_a_pipe_is_an_error() -> None:
    with pytest.raises(SemanticErrors, match="'Transform' is a pipe"):
        _compile_to_llvm_ir(PIPE + "fn main():\n    let t = spawn Transform()\n", "pipe.mn")
