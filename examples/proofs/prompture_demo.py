"""Exercise the real Prompture tool registry offline, with two fixed code proposals."""

from __future__ import annotations

import json
import statistics
import tempfile
import time
from pathlib import Path

from prompture.agents.tools_schema import ToolRegistry

from mapanare.prompture_tools import add_to_registry


def main() -> None:
    source = Path(__file__).with_name("clamped_double.mn").read_text(encoding="utf-8")
    wrong = source.replace("return 100", "return 99")
    with tempfile.TemporaryDirectory() as folder:
        cache = Path(folder)
        author = add_to_registry(ToolRegistry(), cache_dir=cache, allow_registration=True)
        failed = json.loads(author.execute("mn_prove", {"source": wrong}))
        if failed["status"] != "failed":
            raise RuntimeError(f"Expected a counterexample, got {failed}")
        print("Rejected proposal", failed["functions"][0])
        bad = {"name": "reward", "source": wrong}
        if json.loads(author.execute("mn_register_tool", bad))["status"] != "error":
            raise RuntimeError("Incorrect tool was accepted")

        start = time.perf_counter()
        valid = {"name": "reward", "source": source}
        entry = json.loads(author.execute("mn_register_tool", valid))
        elapsed = (time.perf_counter() - start) * 1000
        if entry["status"] != "proved":
            raise RuntimeError(f"Could not register tool, got {entry}")
        print(f"Proved and compiled reward in {elapsed:.2f} ms")

        # A second session has the typed tool but cannot publish new tools.
        reader = add_to_registry(ToolRegistry(), cache_dir=cache)
        times = []
        for x in range(0, 100, 2):
            start = time.perf_counter()
            response = json.loads(reader.execute("mn_tool_reward", {"x": x}))
            times.append((time.perf_counter() - start) * 1000)
            if response.get("result") != min(2 * x, 100) or not response.get("cached"):
                raise RuntimeError(f"Unexpected cached result for {x}: {response}")
        print(f"{len(times)} checked Prompture calls, median {statistics.median(times):.2f} ms")
        print(reader.execute("mn_tool_reward", {"x": 21}))


if __name__ == "__main__":
    main()
