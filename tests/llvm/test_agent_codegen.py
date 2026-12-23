"""LLVM agent codegen in the Python compiler.

The Python compiler runs a subset of agents on the runtime's agent API: one
input, at most one output, a single ``handle`` method without ``self``, no
state, and Int, Float, Bool or String messages. ``spawn`` starts the agent
with a step function ``__mn_step_<Agent>``; ``<-`` boxes the message and
puts it on the queue; ``sync`` takes the reply box. These tests check the IR
it emits; tests/integration/test_agents_streams.py runs the programs.
"""

from __future__ import annotations

import textwrap

import pytest

from mapanare.cli import _compile_to_llvm_ir
from mapanare.mir_opt import MIROptLevel

DOUBLER = textwrap.dedent("""\
    agent Doubler:
        input value: Int
        output result: Int
        fn handle(value: Int) -> Int = value * 2

    """)


def _ir(main: str, agents: str = DOUBLER) -> str:
    # -O0 keeps the agent: -O2 turns an agent used for one message into a call.
    return _compile_to_llvm_ir(agents + main, "agents.mn", opt_level=MIROptLevel.O0)


def _function(ir: str, name: str) -> str:
    start = ir.index(f"@{name}(")
    return ir[start : ir.index("\n}", start)]


class TestRuntimeCalls:
    MAIN = textwrap.dedent("""\
        fn main():
            let d = spawn Doubler()
            d.value <- 21
            let r: Int = sync d.result
            print(str(r))
        """)

    def test_declarations(self) -> None:
        ir = _ir(self.MAIN)
        assert "declare ptr @__mn_agent_start(ptr, ptr, ptr, ptr)" in ir
        assert "declare i64 @__mn_agent_put(ptr, ptr, i64)" in ir
        assert "declare ptr @__mn_agent_take(ptr, i64)" in ir

    def test_spawn_starts_the_step_function(self) -> None:
        ir = _ir(self.MAIN)
        assert "call ptr @__mn_agent_start(ptr @.mn.agent.Doubler, ptr @__mn_step_Doubler" in ir

    def test_send_boxes_and_waits(self) -> None:
        main = _function(_ir(self.MAIN), "main")
        assert "call ptr @__mn_box_new(i64 8, ptr null)" in main
        assert "call i64 @__mn_agent_put(" in main and ", i64 1)" in main

    def test_sync_waits_for_the_reply(self) -> None:
        main = _function(_ir(self.MAIN), "main")
        assert "call ptr @__mn_agent_take(" in main and ", i64 -1)" in main

    def test_local_agent_released_at_return(self) -> None:
        main = _function(_ir(self.MAIN), "main")
        assert "drop.agent" in main

    def test_stop_halts(self) -> None:
        ir = _ir("fn main():\n    let d = spawn Doubler()\n    d.stop()\n")
        assert "call void @__mn_agent_halt(" in _function(ir, "main")

    def test_no_legacy_agent_api(self) -> None:
        ir = _ir(self.MAIN)
        assert "mapanare_agent_" not in ir
        assert "__mn_handler_" not in ir


class TestStepFunction:
    def test_step_calls_handle(self) -> None:
        ir = _ir("fn main():\n    let d = spawn Doubler()\n")
        assert "define ptr @__mn_step_Doubler(ptr %state, ptr %msg)" in ir
        step = _function(ir, "__mn_step_Doubler")
        assert "call i64 @Doubler_handle(i64 %in)" in step
        assert "ret ptr %reply" in step

    def test_string_reply_box_frees_the_string(self) -> None:
        agents = textwrap.dedent("""\
            agent Upper:
                input text: String
                output shout: String
                fn handle(text: String) -> String = text + "!"

            """)
        ir = _ir("fn main():\n    let u = spawn Upper()\n", agents)
        assert "call ptr @__mn_box_new(i64 16, ptr @__mn_str_drop)" in _function(
            ir, "__mn_step_Upper"
        )

    def test_reply_less_agent_returns_null(self) -> None:
        agents = textwrap.dedent("""\
            agent Printer:
                input line: String
                fn handle(line: String):
                    print(line)

            """)
        ir = _ir("fn main():\n    let p = spawn Printer()\n", agents)
        assert "ret ptr null" in _function(ir, "__mn_step_Printer")


class TestOptimizer:
    def test_one_message_agent_becomes_a_call(self) -> None:
        src = DOUBLER + "fn main():\n    let d = spawn Doubler()\n    d.value <- 21\n"
        src += "    print(str(sync d.result))\n"
        main = _function(_compile_to_llvm_ir(src, "agents.mn"), "main")
        assert "__mn_agent_start" not in main
        assert "call i64 @Doubler_handle(" in main


@pytest.mark.parametrize(
    "source, refused",
    [
        (
            "agent A:\n    input x: Int\n    output y: Int\n    let mut n: Int = 0\n"
            "    fn handle(x: Int) -> Int = x\n",
            "agent 'A': state",
        ),
        (
            "agent A:\n    input x: Int\n    output y: Int\n    output z: Int\n"
            "    fn handle(x: Int) -> Int = x\n",
            "more than one output",
        ),
        (
            "agent A:\n    input x: Int\n    output y: Int\n"
            "    fn handle(self, x: Int) -> Int = x\n",
            "without one message",
        ),
    ],
)
def test_unsupported_agents_are_refused(source: str, refused: str) -> None:
    with pytest.raises(ValueError, match=refused) as error:
        _ir("fn main():\n    let a = spawn A()\n", source + "\n")
    assert "build with mnc" in str(error.value)


def test_channel_methods_are_refused() -> None:
    main = "fn main():\n    let d = spawn Doubler()\n    d.value.try_send(1)\n"
    with pytest.raises(ValueError, match="'try_send' on a channel"):
        _ir(main)
