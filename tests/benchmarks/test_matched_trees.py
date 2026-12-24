"""Paired benchmarks must keep two builds of the same version apart."""

import argparse
import csv
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

if not hasattr(os, "sched_setaffinity"):
    pytest.skip("the matched benchmarks run on Linux", allow_module_level=True)

MATCHED = Path(__file__).resolve().parents[2] / "benchmarks/cross_language/matched"
sys.path.insert(0, str(MATCHED))
import blur_repeat  # noqa: E402
import compile_bench  # noqa: E402
import run  # noqa: E402
import runtime_bench  # noqa: E402
import trees  # noqa: E402

sys.path.remove(str(MATCHED))


def script(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Path, Path]:
    """Two checkouts of 9.9.9 whose compilers emit different modules."""
    result = []
    for name in ("old", "new"):
        tree = tmp_path / name
        native = tree / "mapanare/self/mnc-stage1"
        script(
            native,
            'if [ "$1" = --version ]; then echo "mapanare 9.9.9"; exit; fi\n'
            f'if [ $# -ne 2 ]; then echo "unexpected argument" >&2; exit 1; fi\necho "; {name}"\n',
        )
        (tree / "VERSION").write_text("9.9.9\n")
        (tree / "mapanare/__init__.py").touch()
        (tree / "mapanare/__main__.py").write_text(
            f"import sys\nopen(sys.argv[-1], 'w').write('; python {name}\\n')\n"
        )
        archive = tree / "runtime/native/libmapanare_rt.a"
        archive.parent.mkdir(parents=True)
        archive.write_text(name)
        result.append(tree)
    return result[0], result[1]


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def test_same_version_gets_distinct_identities(pair: tuple[Path, Path], tmp_path: Path) -> None:
    baseline, candidate = trees.load_pair(*pair)
    assert baseline.version == candidate.version == "9.9.9"
    assert [baseline.label, candidate.label] == ["baseline", "candidate"]
    first, second = baseline.identity(), candidate.identity()
    for key in ("path", "native_sha256", "runtime_sha256", "bootstrap_sources_sha256"):
        assert first[key] != second[key], key
    assert baseline.env(tmp_path)["PYTHONPATH"] == str(pair[0])


def test_one_checkout_is_not_a_pair(pair: tuple[Path, Path], tmp_path: Path) -> None:
    link = tmp_path / "alias"
    link.symlink_to(pair[0])
    with pytest.raises(ValueError, match="same checkout"):
        trees.load_pair(pair[0], link)


def test_stale_native_compiler_is_rejected(pair: tuple[Path, Path]) -> None:
    (pair[1] / "VERSION").write_text("9.9.10\n")
    with pytest.raises(ValueError, match="not 9.9.10"):
        trees.load_pair(*pair)


@pytest.mark.parametrize(
    "body, message",
    [
        ('[ $# -eq 2 ] || { echo "unexpected argument $3" >&2; exit 1; }; echo ir', "rejects -O0"),
        ("echo ir", "ignores it"),
    ],
)
def test_unsupported_native_level_stops_the_run(tmp_path: Path, body: str, message: str) -> None:
    mnc = tmp_path / "mnc"
    script(mnc, body + "\n")
    assert trees.native_mir_flags(mnc, tmp_path / "x.mn", "default") == ()
    with pytest.raises(RuntimeError, match=message):
        trees.native_mir_flags(mnc, tmp_path / "x.mn", "3")


def test_supported_native_level_is_passed_through(tmp_path: Path) -> None:
    mnc = tmp_path / "mnc"
    script(mnc, 'echo "; $3"\n')
    assert trees.native_mir_flags(mnc, tmp_path / "x.mn", "3") == ("-O3",)


def test_compiler_rows_and_digests_stay_apart(
    pair: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script(tmp_path / "bin/llvm-as", 'test -s "$1"\n')
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    work, out = tmp_path / "work", tmp_path / "emit.csv"
    work.mkdir()
    compile_bench.measure_compilers(*pair, work, out, trials=4)
    found: dict[tuple[str, str], set[str]] = {}
    positions: dict[tuple[str, str], list[str]] = {}
    for row in rows(out):
        assert row["version"] == "9.9.9"
        found.setdefault((row["build"], row["compiler"]), set()).add(row["ir_sha256"])
        positions.setdefault((row["build"], row["compiler"]), []).append(row["position"])
    assert len(found) == 4 and all(len(digests) == 1 for digests in found.values())
    assert len(set.union(*found.values())) == 4
    assert all(sorted(p) == ["0", "1", "2", "3"] for p in positions.values())
    record = json.loads(out.with_suffix(".json").read_text())
    assert record["native_mir"] == "default" and record["bootstrap_mir"] == "-O0"
    assert record["trees"]["baseline"]["path"] == str(pair[0])
    with pytest.raises(FileExistsError):
        trees.write_metadata(out)


def test_blur_accepts_two_trees_of_one_version(
    pair: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script(
        tmp_path / "bin/gcc",
        'for out in "$@"; do :; done\n'
        'printf \'#!/bin/sh\\nseq 1 10\\n\' > "$out"; chmod +x "$out"\n',
    )
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    work, out = tmp_path / "work", tmp_path / "blur.csv"
    work.mkdir()
    blur_repeat.measure_blur_versions(*pair, work, out)
    keys = {(row["build"], row["version"], row["mode"]) for row in rows(out)}
    assert keys == {(b, "9.9.9", m) for b in trees.LABELS for m in ("avx2", "sse2")}


def test_four_way_runtime_pairs(
    pair: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every executable meets every seed in every position over four rounds."""
    commands: list[tuple[list[str], str]] = []

    def record(command, env=None, stdout=None, **_kwargs):
        commands.append(([str(part) for part in command], (env or {}).get("PYTHONPATH", "")))
        if stdout is not None:
            stdout.write("".join(f"declare void @{name}()\n" for name in run.HELPERS).encode())
        if "-o" in command:
            Path(command[list(command).index("-o") + 1]).write_text(repr(command))

    # Replace the name only in the runner. The tree checks still call real tools.
    monkeypatch.setattr(run, "sp", SimpleNamespace(run=record, DEVNULL=None))
    fixtures = {
        seed: {"csv": {"input_sha256": f"in{seed}", "expected": f"out{seed}"}}
        for seed in [17, *run.SEEDS]
    }
    monkeypatch.setattr(run, "prepare", lambda _options: fixtures)
    checked: list[tuple[Path, int, str]] = []

    def measure(exe: Path, _case: str, seed: int, info: dict[str, str]) -> int:
        checked.append((exe, seed, info["expected"]))
        return 1000 + len(checked)

    monkeypatch.setattr(run, "measure", measure)
    work, out = tmp_path / "work", tmp_path / "runtime.csv"
    work.mkdir()
    monkeypatch.chdir(work)
    options = argparse.Namespace(
        previous=pair[0],
        current=pair[1],
        reference=tmp_path,
        rattle=None,
        out=out,
        cpu=min(os.sched_getaffinity(0)),
        rounds=4,
        cases=["csv"],
        native_mir="default",
        pilot=False,
    )
    before = os.sched_getaffinity(0)
    try:
        runtime_bench.measure_trees(options)
    finally:
        os.sched_setaffinity(0, before)

    native = [command for command, _ in commands if "emit-llvm" in command and "-m" not in command]
    assert [command[0] for command in native] == ["./baseline/mnc", "./candidate/mnc"]
    assert not any(part.startswith("-O") for command in native for part in command)
    bootstrap = [path for command, path in commands if "-m" in command and "mapanare" in command]
    assert bootstrap == [str(pair[0]), str(pair[1])]
    linked = [part for command, _ in commands for part in command if part.endswith("runtime.a")]
    assert linked == ["baseline/runtime.a"] * 2 + ["candidate/runtime.a"] * 2
    assert (work / "baseline/runtime.a").read_text() == "old"
    assert (work / "candidate/runtime.a").read_text() == "new"

    data = rows(out)
    assert len({exe for exe, _, _ in checked}) == 4
    assert len(data) == 4 * 8 * 4
    seen = {(r["build"], r["compiler"], r["seed"], r["position"]) for r in data}
    assert len(seen) == len(data)
    assert {r["seed"] for r in data} == {str(seed) for seed in run.SEEDS}
    assert all(r["output_sha256"] == f"out{r['seed']}" for r in data)
