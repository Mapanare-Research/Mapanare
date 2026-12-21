"""Shared ownership and channel rules for native agent backends."""

from __future__ import annotations

from mapanare.map_liveness import _alias_closure, _uses
from mapanare.mir import (
    AgentSend,
    AgentSpawn,
    AgentSync,
    Copy,
    MIRAgentInfo,
    MIRFunction,
    MIRType,
    Value,
)
from mapanare.types import TypeKind


def _worker_channel_types(info: MIRAgentInfo) -> tuple[MIRType, MIRType]:
    if (
        len(info.inputs) != 1
        or len(info.outputs) != 1
        or info.state
        or f"{info.name}_handle" not in info.method_names
    ):
        raise ValueError(
            f"agent {info.name} requires one input, one output and a stateless handle method"
        )
    inp = info.input_types[info.inputs[0]]
    out = info.output_types[info.outputs[0]]
    supported = {TypeKind.INT, TypeKind.BOOL, TypeKind.CHAR, TypeKind.FLOAT, TypeKind.STRING}
    if inp.kind not in supported or out.kind not in supported:
        raise ValueError("agent channels support Int, Bool, Char, Float and String")
    return inp, out


def _private_agent_spawns(fn: MIRFunction) -> list[str]:
    """Only function-local handles have a well-defined close site."""
    spawns = [
        inst.dest.name
        for block in fn.blocks
        for inst in block.instructions
        if isinstance(inst, AgentSpawn)
    ]
    if not spawns:
        return []
    definitions = {param.name: 1 for param in fn.params}
    aliases: dict[str, set[str]] = {}
    for block in fn.blocks:
        for inst in block.instructions:
            dest = getattr(inst, "dest", None)
            if isinstance(dest, Value):
                definitions[dest.name] = definitions.get(dest.name, 0) + 1
            if isinstance(inst, Copy):
                aliases.setdefault(inst.src.name, set()).add(inst.dest.name)

    workers = _alias_closure(set(spawns), aliases)
    # A reassigned alias could still refer to the previous iteration's worker
    # when the next visit to its spawn site closes it.
    if fn.is_async or any(definitions[name] != 1 for name in workers):
        raise ValueError(f"agent handles in {fn.name} require single-assignment synchronous locals")
    for block in fn.blocks:
        for inst in block.instructions:
            if not _uses(inst).intersection(workers):
                continue
            if isinstance(inst, Copy) and inst.dest.ty.kind == TypeKind.AGENT:
                continue
            if isinstance(inst, AgentSync):
                continue
            if isinstance(inst, AgentSend) and inst.val.name not in workers:
                continue
            raise ValueError(
                f"agent handle escapes {fn.name} via {type(inst).__name__}. "
                "Use the handle locally for send and sync"
            )
    return spawns


def _agent_string_copies(fn: MIRFunction, owned: set[str] | None = None) -> set[str]:
    """A later receive can replace a reply while a loop still reads a copy."""
    replies: set[str] = set(owned or ())
    copies: dict[str, set[str]] = {}
    for block in fn.blocks:
        for inst in block.instructions:
            if isinstance(inst, AgentSync) and inst.dest.ty.kind == TypeKind.STRING:
                replies.add(inst.dest.name)
            elif isinstance(inst, Copy):
                copies.setdefault(inst.src.name, set()).add(inst.dest.name)
    return _alias_closure(replies, copies)
