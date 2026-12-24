"""Decide which variables hold a reference to an agent.

An agent is counted by the C runtime. Every variable that gets one, whether
from a spawn, a call or another variable, holds a reference of its own. It
drops that reference when it is assigned again and when its function returns,
so an agent that is returned, renamed or carried round a loop is released
exactly once. A parameter only borrows, because the caller holds a reference
for the whole call. Releasing the last reference waits until the agent has
handled the messages already queued.

A list, struct, closure or message would need the same counting inside its
own cleanup, which only the native compiler does. Those uses are refused, so
that no agent is leaked silently.
"""

from __future__ import annotations

from collections.abc import Iterable

from mapanare.mir import (
    AgentSend,
    AgentSpawn,
    AgentSync,
    BinOp,
    Call,
    Copy,
    Instruction,
    MIRFunction,
    Phi,
    Return,
    operands,
)
from mapanare.types import TypeKind

_STOP = "__mn_agent_halt"


def _agent_values(fn: MIRFunction, makers: set[str]) -> tuple[set[str], set[str]]:
    """The names that hold an agent in ``fn``, and those that are not parameters."""
    params = {
        "%" + param.name.lstrip("%") for param in fn.params if param.ty.kind == TypeKind.AGENT
    }
    owned: set[str] = set()
    grew = True
    while grew:
        grew = False
        for block in fn.blocks:
            for inst in block.instructions:
                if isinstance(inst, AgentSpawn):
                    holds = True
                elif isinstance(inst, Call):
                    holds = inst.fn_name.lstrip("%") in makers
                elif isinstance(inst, Copy):
                    holds = inst.src.name in params | owned
                elif isinstance(inst, Phi):
                    holds = any(value.name in params | owned for _, value in inst.incoming)
                else:
                    continue
                if holds and inst.dest.name not in owned:
                    owned.add(inst.dest.name)
                    grew = True
    return params | owned, owned


def _kept_by(inst: Instruction, agents: set[str], functions: set[str]) -> str | None:
    """What ``inst`` would store an agent in, or ``None`` if it only uses it."""
    if isinstance(inst, (Copy, Phi, Return, AgentSync, BinOp)):
        return None
    if isinstance(inst, AgentSend):
        return "a message" if inst.val.name in agents else None
    if isinstance(inst, Call):
        callee = inst.fn_name.lstrip("%")
        if callee == _STOP or callee in functions:
            return None
        return f"the call to '{callee}'" if any(a.name in agents for a in inst.args) else None
    if any(value.name in agents for value in operands(inst)):
        return "another value"
    return None


def agent_makers(functions: Iterable[MIRFunction]) -> set[str]:
    """The functions that hand their caller a reference to an agent."""
    return {
        fn.name.lstrip("%")
        for fn in functions
        if fn.blocks and fn.return_type.kind == TypeKind.AGENT
    }


def agent_owners(fn: MIRFunction, functions: set[str], makers: set[str]) -> set[str]:
    """The names in ``fn`` that each hold a reference to an agent."""
    agents, owned = _agent_values(fn, makers)
    if not agents:
        return set()
    if fn.is_async and owned:
        raise ValueError(
            f"an agent held by the async function '{fn.name.lstrip('%')}' is not supported "
            "by the Python compiler; build with mnc"
        )
    for block in fn.blocks:
        for inst in block.instructions:
            keeper = _kept_by(inst, agents, functions)
            if keeper is not None:
                raise ValueError(
                    f"keeping an agent in {keeper} is not supported by the Python compiler; "
                    "build with mnc"
                )
    return owned


def takes_reference(inst: Instruction) -> bool:
    """Whether ``inst`` already hands its destination a reference of its own."""
    return isinstance(inst, (AgentSpawn, Call))
