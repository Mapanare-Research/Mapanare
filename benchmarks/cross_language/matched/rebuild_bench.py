"""Time `mnc build --debug` after the edits a developer makes to a small project.

Each checkout is laid out like an install, with its own project copy and cache.
Every timed build is checked against the same source built from nothing in a
separate folder without the cache, so a stale result fails the run.
"""

import argparse
import csv
import os
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from trees import Tree, load_pair, write_metadata

PROJECT = {
    "shapes.mn": """pub struct Item:
    name: String
    price: Int
    count: Int

pub fn item(name: String, price: Int, count: Int) -> Item:
    return new Item { name: name, price: price, count: count }

pub fn cost(it: Item) -> Int:
    return it.price * it.count
""",
    "report.mn": """import shapes { Item, cost }

pub fn total(items: List<Item>) -> Int:
    let mut sum: Int = 0
    for i in 0..len(items): sum = sum + cost(items[i])
    return sum

pub fn row(it: Item) -> String:
    return it.name + " " + str(it.count) + " " + str(cost(it))
""",
    "main.mn": """import shapes { Item, item }
import report { total, row }

fn main():
    let items: List<Item> = [item("pen", 3, STEP), item("cup", 7, 2), item("map", 11, 4)]
    for i in 0..len(items): print(row(items[i]))
    print("total " + str(total(items)))
""",
}

# scenario: (file, text to find, replacement). STEP makes every edit new.
EDITS = {
    "unchanged": None,
    "comment": ("main.mn", "fn main():", "// note STEP\nfn main():"),
    "body": ("main.mn", '"total "', '"total STEP "'),
    "import body": ("report.mn", '+ " " + str(it.count)', '+ " xSTEP " + str(it.count)'),
    "public type": ("shapes.mn", "    count: Int\n\n", "    count: Int\n    extraSTEP: Int\n\n"),
}


def write_project(folder: Path, step: int, scenario: str) -> None:
    files = dict(PROJECT)
    edit = EDITS.get(scenario)
    if edit:
        name, old, new = edit
        assert files[name].count(old) == 1, scenario
        files[name] = files[name].replace(old, new.replace("STEP", str(step)))
        if scenario == "public type":
            files[name] = files[name].replace("count: count }", f"count: count, extra{step}: 1 }}")
    for name, text in files.items():
        (folder / name).write_text(text.replace("STEP", "5"), encoding="utf-8")


def install(tree: Tree, root: Path) -> Path:
    """Copy the compiler and its runtime to where a release puts them."""
    (root / "lib/mapanare").mkdir(parents=True)
    shutil.copy2(tree.mnc, root / "mnc")
    shutil.copy2(tree.runtime, root / "lib/mapanare/libmapanare_rt.a")
    return root / "mnc"


def build(mnc: Path, folder: Path, *flags: str) -> int:
    (folder / "app").unlink(missing_ok=True)
    start = time.perf_counter_ns()
    done = subprocess.run(
        [mnc, "build", "main.mn", "--debug", "-o", "app", *flags],
        cwd=folder,
        capture_output=True,
        text=True,
    )
    elapsed = time.perf_counter_ns() - start
    if done.returncode or not (folder / "app").is_file():
        raise SystemExit(f"{mnc}: build failed\n{done.stdout}{done.stderr}")
    return elapsed


def output(folder: Path) -> str:
    return subprocess.run([folder / "app"], capture_output=True, text=True, check=True).stdout


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--current", type=lambda s: Path(s).resolve(), default=Path.cwd())
    parser.add_argument("--out", required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--trials", type=int, default=8, help="after one warm-up")
    options = parser.parse_args()
    trees = load_pair(options.previous, options.current)
    write_metadata(
        options.out, trials=options.trials, trees={tree.label: tree.identity() for tree in trees}
    )
    os.sched_setaffinity(0, {options.cpu})
    times: dict[tuple[str, str], list[int]] = {}
    with tempfile.TemporaryDirectory(prefix="mapanare-rebuild-") as temp:
        places = []
        for tree in trees:
            root = Path(temp) / tree.label
            mnc = install(tree, root)
            for name in ("work", "fresh"):
                (root / name).mkdir()
            places.append((tree, mnc, root / "work", root / "fresh"))
        with options.out.open("x", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["build", "scenario", "trial", "position", "ns"])
            for trial in range(options.trials + 1):
                scenarios = ["fresh", *EDITS]
                for scenario in scenarios:
                    turn = places if trial % 2 else places[::-1]
                    for position, (tree, mnc, work, fresh) in enumerate(turn):
                        if scenario == "fresh":
                            shutil.rmtree(work)
                            work.mkdir()
                        if scenario != "unchanged":
                            # Start every edit from a built, unedited project.
                            write_project(work, trial, "")
                            if scenario != "fresh":
                                build(mnc, work)
                        write_project(work, trial, scenario)
                        elapsed = build(mnc, work)
                        write_project(fresh, trial, scenario)
                        build(mnc, fresh, "--no-cache")
                        if output(work) != output(fresh):
                            raise SystemExit(f"{tree.label}: stale result after: {scenario}")
                        if scenario in ("body", "import body"):
                            assert str(trial) in output(work), scenario
                        if trial:
                            writer.writerow([tree.label, scenario, trial, position, elapsed])
                            times.setdefault((scenario, tree.label), []).append(elapsed)
    print(f"{'median ms':<14}" + "".join(f"{tree.label:>12}" for tree in trees))
    for scenario in ["fresh", *EDITS]:
        medians = [statistics.median(times[scenario, tree.label]) / 1e6 for tree in trees]
        print(f"{scenario:<14}" + "".join(f"{value:12.1f}" for value in medians))


if __name__ == "__main__":
    main()
