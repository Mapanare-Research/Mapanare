"""C extern String calls must match their declared target ABI.

Reverting the _do_call extern branch makes the Win64 declaration take a
pointer while its call passes a {ptr, i64} value. Reverting _do_extern
reintroduces the same mismatch for MIR ExternCall instructions.
"""

from __future__ import annotations

import re

import pytest

from mapanare.emit_llvm_text import LLVMTextEmitter
from mapanare.lower import lower
from mapanare.mir import Call, ExternCall
from mapanare.parser import parse
from mapanare.semantic import SemanticChecker

SOURCE = """
extern "C" fn mn_probe(text: String) -> Int

fn main():
    print(mn_probe("hello"))
"""


def emit_probe(triple: str, use_extern_instruction: bool = False) -> str:
    tree = parse(SOURCE)
    SemanticChecker().check(tree)
    module = lower(tree)
    if use_extern_instruction:
        for function in module.functions:
            for block in function.blocks:
                for index, instruction in enumerate(block.instructions):
                    if isinstance(instruction, Call) and instruction.fn_name == "mn_probe":
                        block.instructions[index] = ExternCall(
                            dest=instruction.dest,
                            abi="C",
                            fn_name="mn_probe",
                            args=instruction.args,
                        )
    return LLVMTextEmitter(module_name="extern_abi", target_triple=triple).emit(module)


@pytest.mark.parametrize("use_extern_instruction", [False, True])
def test_win64_string_extern_is_passed_by_pointer(use_extern_instruction: bool) -> None:
    ir = emit_probe("x86_64-w64-windows-gnu", use_extern_instruction)
    assert "declare i64 @mn_probe(ptr)" in ir
    calls = [line for line in ir.splitlines() if "call i64 @mn_probe(" in line]
    assert len(calls) == 1
    assert re.search(r"@mn_probe\(ptr %sarg\.\d+\)", calls[0])
    assert "{ptr, i64}" not in calls[0]


def test_linux_string_extern_preserves_by_value_abi() -> None:
    ir = emit_probe("x86_64-unknown-linux-gnu")
    assert "declare i64 @mn_probe({ptr, i64})" in ir
    assert any("call i64 @mn_probe({ptr, i64}" in line for line in ir.splitlines())
