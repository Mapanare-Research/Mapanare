"""Decide which agents a function may release when it returns.

An agent value stays local to a function while it is only sent to, waited on,
stopped, or passed to a function that does the same with its parameter. Such
an agent can be released when the function returns, which waits until it has
handled the messages already queued. A copy into a variable assigned nowhere
else counts as the same agent. Any other use (a return, storing it in a list
or struct, capturing it) lets it escape, and it is never released.
"""

from mapanare.mir import (
    AgentSend,
    AgentSpawn,
    AgentSync,
    Call,
    Copy,
    MIRFunction,
    Value,
    operands,
)
from mapanare.types import TypeKind

_STOP = "__mn_agent_halt"


def _definitions(fn: MIRFunction) -> dict[str, int]:
    counts: dict[str, int] = {}
    for block in fn.blocks:
        for inst in block.instructions:
            dest = getattr(inst, "dest", None)
            if isinstance(dest, Value):
                counts[dest.name] = counts.get(dest.name, 0) + 1
    return counts


def _escapes(fn: MIRFunction, name: str, borrowing: dict[str, set[int]]) -> bool:
    # A binding such as `let worker = spawn Worker()` in a loop is a copy into
    # a variable assigned nowhere else; its uses count as uses of the agent.
    definitions = _definitions(fn)
    names = {name}
    grew = True
    while grew:
        grew = False
        for block in fn.blocks:
            for inst in block.instructions:
                if (
                    isinstance(inst, Copy)
                    and inst.src.name in names
                    and inst.dest.name not in names
                    and definitions.get(inst.dest.name) == 1
                ):
                    names.add(inst.dest.name)
                    grew = True
    for block in fn.blocks:
        for inst in block.instructions:
            if isinstance(inst, AgentSend):
                if inst.val.name in names:
                    return True
            elif isinstance(inst, AgentSync):
                continue
            elif isinstance(inst, Copy) and inst.dest.name in names:
                continue
            elif isinstance(inst, Call):
                callee = inst.fn_name.lstrip("%")
                for index, arg in enumerate(inst.args):
                    if arg.name not in names or callee == _STOP:
                        continue
                    if index not in borrowing.get(callee, set()):
                        return True
            elif any(value.name in names for value in operands(inst)):
                return True
    return False


def _param_value(fn: MIRFunction, index: int) -> str:
    return "%" + fn.params[index].name.lstrip("%")


def agent_borrowing_params(functions: list[MIRFunction]) -> dict[str, set[int]]:
    """The agent parameters of each function that never escape it."""
    borrowing = {
        fn.name.lstrip("%"): {
            index for index, param in enumerate(fn.params) if param.ty.kind == TypeKind.AGENT
        }
        for fn in functions
        if fn.blocks and not fn.is_async
    }
    changed = True
    while changed:
        changed = False
        for fn in functions:
            name = fn.name.lstrip("%")
            current = borrowing.get(name, set())
            kept = {i for i in current if not _escapes(fn, _param_value(fn, i), borrowing)}
            if kept != current:
                borrowing[name] = kept
                changed = True
    return borrowing


def local_agents(fn: MIRFunction, borrowing: dict[str, set[int]]) -> set[str]:
    """Agents spawned in ``fn``, each by one spawn, that never escape it."""
    if fn.is_async:
        return set()
    definitions = _definitions(fn)
    spawned = {
        inst.dest.name
        for block in fn.blocks
        for inst in block.instructions
        if isinstance(inst, AgentSpawn)
    }
    return {
        name for name in spawned if definitions[name] == 1 and not _escapes(fn, name, borrowing)
    }
