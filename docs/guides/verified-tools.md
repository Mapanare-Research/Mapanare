# Prove a function and reuse it in Prompture

A rewards service doubles a nonnegative score up to a cap of 100.
An agent can write the arithmetic once and a later session can call the
compiled tool by name. The caller chooses the contract. Review it against
the intended behavior before accepting a generated implementation.

## Try the example

From the Mapanare checkout, use Python 3.11 or newer in a virtual environment.
The proof checker needs Z3. Tool registration also needs GCC or Clang.

```bash
python -m pip install -e ".[proofs]"
mapanare prove examples/proofs/clamped_double.mn --json
mapanare tool register reward examples/proofs/clamped_double.mn
mapanare tool list
mapanare tool run reward '{"x":21}'
mapanare tool run reward '{"x":51}'
```

The calls return `42` and `100`. The input `-1` fails the precondition.
Use `--json` on any of the three tool commands for a machine-readable report.
With a 5.56.0 native compiler, `mnc prove` and `mnc tool` forward to
`mapanare` on PATH. Use matching versions of the driver and companion.

The [example](../../examples/proofs/clamped_double.mn) checks the cap before
doubling. That order avoids overflowing when the input is the largest
signed integer.

```mn
@requires(x >= 0)
@ensures(result >= 0 && result <= 100)
@ensures(result == x * 2 || (x > 50 && result == 100))
fn clamped_double(x: Int) -> Int:
    if x > 50:
        return 100
    let doubled = x * 2
    assert doubled <= 100
    return doubled
```

Changing the first return to `99` breaks the second postcondition. For
example, the input `51` would return `99` when the contract requires `100`.
Use the reported counterexample to fix the implementation while keeping
the requirements intact. The range check alone would miss that bug.

## What the checker establishes

The verifier asks Z3 whether the requirements admit any input. It then
asks whether any such input violates a postcondition, assertion, return
requirement or signed arithmetic bound on an executable path.

| Status | Meaning |
| --- | --- |
| `proved` | Requirements are satisfiable and no violating input exists in the model. |
| `failed` | A violation has a witness, or the requirements contradict each other. |
| `unknown` | The solver timed out or could not decide the query. |
| `error` | The checker rejected the source, options or environment. |

Only `proved` returns success from `prove`. Registration repeats the proof
for new source and compiles only a successful result. `--timeout-ms` on
`prove` sets a shared solver budget of 1 to 60000 ms, default 5000 ms.
Parsing and compilation take additional time.

- Use explicit `Int` or `Bool` parameter and return types, immutable `let`,
  `if`/`else if`/`else` statements, plain `assert`, explicit returns or
  a single-expression function. Avoid shadowing. Reserve `main` and `result`.
- Use `+`, `-`, `*`, comparisons, equality, `!`, `&&` and `||`.
  Both Boolean operands are checked for overflow. Specifications use
  mathematical integers. Inputs and intermediate body values must fit
  in a signed 64-bit integer. There are no implicit Boolean conversions.
- Calls, imports, effects, mutation, loops, recursion, strings, floats,
  division, agents and signals fall outside this proof subset.
- A proof file can contain 1 to 16 contracted functions. A tool contains
  exactly one. Limits include 16 KiB of UTF-8 source, 16 parameters and 16
  decorators per function. Each function has a budget of 1024 expression
  visits and five multiplications of two symbolic values, including
  repeated checks of postconditions at different returns.

This is a source-level proof relative to the stated contract and checker
semantics. It cannot tell whether a weak specification captures the user's
intent. It assumes the parser and solver work correctly. It does not verify
machine code or establish correctness of the compiler. Ordinary builds
do not enforce contracts.

## Connect Prompture

```bash
python -m pip install -e ".[prompture]"
python examples/proofs/prompture_demo.py
```

The [offline demo](../../examples/proofs/prompture_demo.py) uses two fixed
proposals and the real Prompture registry. It rejects the broken proposal,
proves and compiles the correction, then times 50 cached calls from a
second registry. It uses a temporary cache and needs no model keys.
The timings cover local work only.

For a single application, call `install_prompture_pack()` once before
constructing a Prompture agent with `tools=["pack:mapanare"]`.
For example, with a configured model and the CLI registration above,
the following agent can call `mn_tool_reward`. This example uses your
model provider when you call `run`.

```python
import os
from prompture.agents.agent import Agent
from mapanare.prompture_tools import install_prompture_pack

install_prompture_pack()
agent = Agent(
    os.environ["PROMPTURE_MODEL"],
    tools=["pack:mapanare"],
    system_prompt="Use the saved reward tool for scores. Report any rejected input.",
)
print(agent.run("What reward does a score of 21 earn?").output)
```

For a bot host such as CachiBot, mount the tools in the individual
session's Prompture registry instead. Supply a private cache directory
selected by the host for each user.

```python
import json
from pathlib import Path

from prompture.agents.tools_schema import ToolRegistry
from mapanare.prompture_tools import add_to_registry

cache = Path.home() / ".mapanare" / "verified-tools"
registry = add_to_registry(ToolRegistry(), cache_dir=cache)
print(json.loads(registry.execute("mn_tool_reward", {"x": 21})))
```

The snippet uses the permanent `reward` registration from the CLI example.
An existing host can pass its own registry. The adapter refuses duplicate
names. No software installs or model calls happen when mounting the pack.

| Tool | Available by default | Use |
| --- | --- | --- |
| `mn_prove` | Yes | Pass one function as `source` to inspect proof results. |
| `mn_list_tools` | Yes | Discover names and signatures. |
| `mn_run_tool` | Yes | Pass `name` and an `arguments` object. |
| `mn_tool_reward` | If already registered | Pass typed parameters directly. |
| `mn_register_tool` | No | With `allow_registration=True`, pass `name` and `source`. |

For an authoring session, enable registration explicitly in
`add_to_registry` or `install_prompture_pack`. Model-provided source must
pass the verifier. The agent cannot replace existing tools. New registrations
are callable immediately via `mn_run_tool`. Rebuild the registry to expose
new typed names. Use `include_named=False` to keep large catalogs out of
the model's context. Tool names follow `[a-z][a-z0-9_]{0,63}`. Names longer
than 56 characters remain available through `mn_run_tool`.

## Cache and execution

The default directory is `~/.mapanare/verified-tools`. Use the same
`--cache-dir PATH` on each CLI operation to override it. On POSIX the
directory must belong to the current user with no group or other access.
In WSL, use a Linux home directory if the mounted Windows drive cannot
enforce those permissions.

Mapanare compiles through its C backend. Each call checks the cached
manifest and executable hashes, exact argument names, scalar types,
ranges and preconditions. It compares the native result to a separate
evaluation of the source. Repeating registration with identical source
reuses the artifact. To update a tool or rebuild after a compiler change,
use `mapanare tool register reward examples/proofs/clamped_double.mn --replace`.

Treat the local toolchain, PATH and user account as trusted. Checksums
detect corruption and stale builds. Anyone able to rewrite the entire
cache can also replace its checksums. This runner provides no OS sandbox.
Keep registration disabled in untrusted sessions and isolate any service
that accepts external source or runs generated code.
