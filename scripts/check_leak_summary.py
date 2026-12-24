#!/usr/bin/env python3
"""Turn the rows of run_asan_leak_goldens.sh into a pass or a failure.

    python3 scripts/check_leak_summary.py [RUN_TSV] [BASELINE_TSV] [--goldens DIR]

Every program in tests/golden is required. The gate fails when one of them

  - has no row, or more than one;
  - did not get as far as running to a normal exit under LeakSanitizer;
  - printed something other than its recorded output, or has none and is not
    listed in NO_RECORDED_OUTPUT; or
  - leaks, unless the baseline has it as LEAK with at least as many leaks.

The baseline can only excuse a known leak. It cannot excuse a golden that no
longer compiles, links or runs. Rows for programs that do not exist fail as well.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RUN = Path("/tmp/asan-leak/asan-leak-summary.tsv")
DEFAULT_BASELINE = ROOT / "docs/roadmap/v5/v5.4.2/baseline/asan-leak-baseline.tsv"
COLUMNS = {"test", "compile_rc", "run_rc", "leak_count", "leak_bytes", "class", "output"}

# Their output depends on the machine, the network or standard input.
NO_RECORDED_OUTPUT = {"34_file_io", "35_stdin", "38_http", "39_gpu_detect", "40_gpu_tensor"}


def load(path: Path, columns: set[str]) -> list[dict[str, str]]:
    try:
        with path.open(newline="") as stream:
            reader = csv.DictReader(stream, delimiter="\t")
            lost = columns - set(reader.fieldnames or ())
            if lost:
                raise ValueError(f"{path} has no column {', '.join(sorted(lost))}")
            return list(reader)
    except OSError as error:
        raise ValueError(f"cannot read {path}: {error.strerror}") from error


def number(row: dict[str, str], column: str) -> int:
    try:
        return int(row[column])
    except (TypeError, ValueError):
        raise ValueError(f"{row['test']}: {column} is {row[column]!r}") from None


def duplicates(rows: list[dict[str, str]]) -> list[str]:
    counts = Counter(row["test"] for row in rows)
    return sorted(name for name, count in counts.items() if count > 1)


def judge(row: dict[str, str], known: dict[str, str] | None) -> tuple[str | None, str | None]:
    """Return (failure, note) for one golden. ``known`` is its baseline row."""
    name, verdict = row["test"], row["class"]
    if verdict not in ("CLEAN", "LEAK"):
        where = row.get("detail") or "-"
        return f"{name}: {verdict or 'no class'} ({where}). It was not leak-checked", None
    leaks, size = number(row, "leak_count"), number(row, "leak_bytes")
    if row["compile_rc"] != "0" or (verdict == "CLEAN" and row["run_rc"] != "0"):
        return f"{name}: {verdict}, but exit codes {row['compile_rc']} and {row['run_rc']}", None
    if (verdict == "LEAK") != (leaks > 0) or (verdict == "LEAK") != (size > 0):
        return f"{name}: {verdict}, but {leaks} leaks and {size} bytes", None
    if row["output"] == "none":
        if name not in NO_RECORDED_OUTPUT:
            return f"{name}: no recorded output to compare", None
    elif row["output"] != "ok":
        return f"{name}: wrong output", None

    allowed = number(known, "leak_count") if known and known["class"] == "LEAK" else 0
    if leaks > allowed:
        return f"{name}: {leaks} leaks, {size} bytes. The baseline allows {allowed}", None
    if leaks < allowed:
        return None, f"{name}: {allowed} leaks in the baseline, now {leaks}"
    if known and leaks and size > number(known, "leak_bytes"):
        return None, f"{name}: still {leaks} leaks, but {known['leak_bytes']} -> {size} bytes"
    return None, None


def check(run: Path, baseline: Path, goldens: Path) -> tuple[list[str], list[str]]:
    required = {path.stem for path in goldens.glob("*.mn")}
    if not required:
        raise ValueError(f"no programs in {goldens}")
    rows = load(run, COLUMNS)
    known = load(baseline, {"test", "leak_count", "leak_bytes", "class"})
    failures = [f"{name}: more than one row in the run" for name in duplicates(rows)]
    failures += [f"{name}: more than one row in the baseline" for name in duplicates(known)]
    seen = {row["test"] for row in rows}
    failures += [f"{name}: missing from the run" for name in sorted(required - seen)]
    failures += [f"{name}: no such golden" for name in sorted(seen - required)]
    failures += [
        f"{name}: in the baseline, but the program is gone"
        for name in sorted({row["test"] for row in known} - required)
    ]
    by_name = {row["test"]: row for row in known}
    notes = []
    for row in rows:
        failure, note = judge(row, by_name.get(row["test"]))
        if failure:
            failures.append(failure)
        if note:
            notes.append(note)
    return failures, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Judge a leak sweep of the compiled goldens.")
    parser.add_argument("run", nargs="?", type=Path, default=DEFAULT_RUN)
    parser.add_argument("baseline", nargs="?", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--goldens", type=Path, default=ROOT / "tests/golden")
    options = parser.parse_args(argv)
    print(f"Run:      {options.run}\nBaseline: {options.baseline}\n")
    try:
        failures, notes = check(options.run, options.baseline, options.goldens)
    except ValueError as error:
        print(f"=== FAIL: {error} ===")
        return 1
    if notes:
        print("Changes that do not fail the gate:")
        print("\n".join(f"  {line}" for line in notes) + "\n")
    if failures:
        print(f"=== FAIL: {len(failures)} problem(s) ===")
        print("\n".join(f"  {line}" for line in failures))
        return 1
    print(f"=== PASS: {len(list(options.goldens.glob('*.mn')))} goldens leak-checked ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
