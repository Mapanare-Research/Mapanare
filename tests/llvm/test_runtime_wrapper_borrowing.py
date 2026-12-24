"""The bootstrap ownership exception is limited to validated runtime wrappers."""

from __future__ import annotations

from pathlib import Path

import pytest

from mapanare.borrow import runtime_wrapper_borrowers
from mapanare.lower import lower
from mapanare.mir import BasicBlock, Call, MIRFunction, Return
from mapanare.parser import parse

WRAPPERS = """\
extern "C" fn __mn_packed_u32_add(a: String, b: String) -> String
fn combine(a: String, b: String) -> String = __mn_packed_u32_add(a, b)
fn pick(s: String, i: Int) -> Int = s.byte_at(i)
"""


def test_packed_and_byte_wrappers_borrow_inputs() -> None:
    assert runtime_wrapper_borrowers(lower(parse(WRAPPERS))) == {"combine", "pick"}
    packed = Path(__file__).resolve().parents[2] / "stdlib/packed.mn"
    assert runtime_wrapper_borrowers(lower(parse(packed.read_text(encoding="utf-8")))) == {
        "u32_at",
        "u32_sum",
        "u32_add",
        "u32_lower_bounds",
        "u32_with",
        "blur3_u8",
    }


@pytest.mark.parametrize(
    "change",
    ["shadow", "extern", "abi", "signature", "return-input", "pass-twice", "extra-code", "async"],
)
def test_unproven_wrapper_cannot_borrow_inputs(change: str) -> None:
    module = lower(parse(WRAPPERS))
    target = next(f for f in module.functions if f.name == "combine")
    call, ret = target.blocks[0].instructions
    assert isinstance(call, Call) and isinstance(ret, Return)
    abi, ns, name, params, result = module.extern_fns[0]
    if change == "shadow":
        module.functions.append(MIRFunction(name=name))
    elif change == "extern":
        module.extern_fns.clear()
    elif change == "abi":
        module.extern_fns[0] = ("Python", ns, name, params, result)
    elif change == "signature":
        module.extern_fns[0] = (abi, ns, name, params[:1], result)
    elif change == "return-input":
        ret.val = call.args[0]
    elif change == "pass-twice":
        call.args[1] = call.args[0]
    elif change == "extra-code":
        target.blocks.append(BasicBlock("other", [Return(val=call.args[0])]))
    else:
        target.is_async = True
    assert runtime_wrapper_borrowers(module) == {"pick"}


def test_user_function_named_byte_at_is_not_a_builtin() -> None:
    module = lower(parse(WRAPPERS))
    module.functions.append(MIRFunction(name="byte_at"))
    assert runtime_wrapper_borrowers(module) == {"combine"}
