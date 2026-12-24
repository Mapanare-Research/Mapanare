"""The leak gate must turn red when a golden is not leak-checked."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import check_leak_summary as gate

ROOT = Path(__file__).resolve().parents[2]
HEADER = (
    "test compile_rc run_rc leak_count leak_bytes first_frame class route output detail".split()
)
OK = {"a": "0 0 0 0 - CLEAN llc ok -", "async": "0 0 0 0 - CLEAN coro ok -"}
OK["leaky"] = "0 1 2 30 f LEAK llc ok -"


def table(path: Path, rows: list[tuple[str, str]], header: list[str] = HEADER) -> Path:
    lines = ["\t".join(header)] + ["\t".join([name, *row.split()]) for name, row in rows]
    path.write_text("\n".join(lines) + "\n")
    return path


def verdict(tmp_path: Path, rows: list[tuple[str, str]], base: list[tuple[str, str]]) -> int:
    goldens = tmp_path / "golden"
    goldens.mkdir()
    for name in OK:
        (goldens / f"{name}.mn").touch()
    run = table(tmp_path / "run.tsv", rows)
    baseline = table(tmp_path / "base.tsv", base, HEADER[:7])
    return gate.main([str(run), str(baseline), "--goldens", str(goldens)])


BASE = [
    ("a", "0 0 0 0 - CLEAN"),
    ("async", "1 - - - - COMPILE_FAIL"),
    ("leaky", "0 1 2 30 f LEAK"),
]


def test_complete_run_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert verdict(tmp_path, list(OK.items()), BASE) == 0
    assert "3 goldens leak-checked" in capsys.readouterr().out


@pytest.mark.parametrize(
    "row",
    [
        "1 - 0 0 - EMIT_FAIL - none emit",
        "0 - 0 0 - VERIFY_FAIL - none verify",
        "0 - 0 0 - LOWER_FAIL coro none lower",
        "0 - 0 0 - LINK_FAIL coro none link",
        "0 124 0 0 - TIMEOUT coro none run",
        "0 139 0 0 - CRASH coro diff signal-11",
        "0 1 0 0 - SANITIZER coro ok heap-use-after-free",
        "0 3 0 0 - RUN_FAIL coro ok -",
        "0 0 0 0 - OUTPUT_MISMATCH coro diff -",
        "0 0 0 0 - CLEAN coro diff -",
        "0 0 0 0 - CLEAN coro none -",
        "0 - 0 0 - SKIPPED coro none -",
        "0 - - - - CLEAN coro ok -",
        "0 1 0 0 - CLEAN coro ok -",
        "0 1 1 8 f LEAK coro ok -",
        "0 0 1 8 f CLEAN coro ok -",
    ],
)
def test_golden_without_a_clean_run_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], row: str
) -> None:
    """The baseline records this one as COMPILE_FAIL. That is no excuse."""
    assert verdict(tmp_path, [*{**OK, "async": row}.items()], BASE) == 1
    assert "async" in capsys.readouterr().out


def test_lost_duplicate_and_unknown_rows_fail(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = [("a", OK["a"]), ("a", OK["a"]), ("leaky", OK["leaky"]), ("ghost", OK["a"])]
    assert verdict(tmp_path, rows, [*BASE, BASE[0], ("gone", "0 0 0 0 - CLEAN")]) == 1
    out = capsys.readouterr().out
    for line in (
        "a: more than one row in the run",
        "a: more than one row in the baseline",
        "async: missing from the run",
        "ghost: no such golden",
        "gone: in the baseline, but the program is gone",
    ):
        assert line in out


def test_leaks_may_shrink_but_not_grow(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert verdict(tmp_path, [*{**OK, "leaky": "0 1 3 30 f LEAK llc ok -"}.items()], BASE) == 1
    assert "leaky: 3 leaks, 30 bytes. The baseline allows 2" in capsys.readouterr().out
    better = table(tmp_path / "run.tsv", [*{**OK, "leaky": "0 0 0 0 - CLEAN llc ok -"}.items()])
    argv = [str(better), str(tmp_path / "base.tsv"), "--goldens", str(tmp_path / "golden")]
    assert gate.main(argv) == 0
    assert "leaky: 2 leaks in the baseline, now 0" in capsys.readouterr().out


def test_empty_or_unreadable_input_fails(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    run = table(tmp_path / "run.tsv", [])
    assert gate.main([str(run), str(run), "--goldens", str(empty)]) == 1
    assert gate.main([str(tmp_path / "nothing.tsv"), str(run)]) == 1


def executable(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)


@pytest.fixture
def sweep(tmp_path: Path):
    """A private checkout with stub tools. A golden's text decides its fate."""
    if sys.platform != "linux":
        pytest.skip("the leak sweep runs on Linux")
    root, tools = tmp_path / "root", tmp_path / "tools"
    executable(
        root / "mapanare/self/mnc-stage1",
        'if grep -q emit-fails "$2"; then echo partial; exit 1; fi\ncat "$2"\n',
    )
    executable(tools / "llvm-as", '! grep -q bad-ir "$1"\n')
    executable(
        tools / "llc",
        'll=$3; if grep -q "call.*llvm.coro" "$ll"; then echo "Cannot select" >&2; exit 1; fi\n'
        'cp "$ll" "${@: -1}"\n',
    )
    executable(
        tools / "clang",
        'if [ "$1" = -c ]; then cp "$5" "${@: -1}"; exit; fi\n'
        '{ echo "#!/bin/bash"; grep "^run:" "$3" | sed "s/^run://"; } > "${@: -1}"\n'
        'chmod +x "${@: -1}"\n',
    )
    for path in ("runtime/native/libmapanare_rt.a", "scripts/asan_leak_suppressions.txt"):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).touch()
    (root / "tests/golden").mkdir(parents=True)
    (root / "tests/integration/expected").mkdir(parents=True)

    def go(goldens: dict[str, str], outdir: Path = tmp_path / "out"):
        for name, body in goldens.items():
            (root / f"tests/golden/{name}.mn").write_text(body)
            (root / f"tests/integration/expected/{name}.expected").write_text("hi\n")
        env = dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}")
        env.update(MAPANARE_ROOT=str(root), ASAN_LEAK_OUTDIR=str(outdir), JOBS="2")
        script = str(ROOT / "scripts/run_asan_leak_goldens.sh")
        done = subprocess.run(["bash", script], env=env, capture_output=True, text=True, timeout=60)
        rows = {}
        if done.returncode == 0:
            for line in (outdir / "asan-leak-summary.tsv").read_text().splitlines()[1:]:
                row = dict(zip(HEADER, line.split("\t"), strict=True))
                rows[row["test"]] = row
        return done, rows

    return go


def test_harness_names_the_failing_stage(sweep) -> None:
    summary = "echo 'SUMMARY: AddressSanitizer: 19 byte(s) leaked in 6 allocation(s).' >&2"
    _, rows = sweep(
        {
            "async": "call ptr @llvm.coro.begin()\nrun:echo hi\n",
            "bad_ir": "bad-ir\n",
            "crash": "run:kill -SEGV $$\n",
            "emit": "emit-fails\n",
            "exits": "run:echo hi; exit 3\n",
            "good": "declare ptr @llvm.coro.begin()\nrun:echo hi\n",
            "leaks": f"run:echo hi; {summary}; exit 1\n",
            "uaf": "run:echo 'ERROR: AddressSanitizer: heap-use-after-free on x' >&2; exit 1\n",
            "wrong": "run:echo ' hi'\n",
        }
    )
    assert {name: row["class"] for name, row in rows.items()} == {
        "async": "CLEAN",
        "bad_ir": "VERIFY_FAIL",
        "crash": "CRASH",
        "emit": "EMIT_FAIL",
        "exits": "RUN_FAIL",
        "good": "CLEAN",
        "leaks": "LEAK",
        "uaf": "SANITIZER",
        "wrong": "OUTPUT_MISMATCH",
    }
    assert (rows["async"]["route"], rows["good"]["route"]) == ("coro", "llc")
    assert (rows["leaks"]["leak_count"], rows["leaks"]["leak_bytes"]) == ("6", "19")
    assert rows["crash"]["detail"] == "signal-11"
    assert rows["uaf"]["detail"] == "heap-use-after-free"


def test_shared_tmp_fixture_gets_its_own_directory(sweep, tmp_path: Path) -> None:
    done, rows = sweep(
        {"files": 'run:echo x > "/tmp/mn.txt"; ls "/tmp" | wc -l; echo "/tmp" >&2\n'}
    )
    out = tmp_path / "out"
    assert rows["files"]["class"] == "OUTPUT_MISMATCH", done.stderr
    assert (out / "files.run.out").read_text().strip() == "1"
    assert (out / "files.run.err").read_text().strip() == str(out / "files.cwd/tmp")


def test_harness_clears_only_its_own_directory(sweep, tmp_path: Path) -> None:
    good = {"good": "run:echo hi\n"}
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("mine")
    done, _ = sweep(good, foreign)
    assert done.returncode == 2 and "did not write" in done.stderr
    assert (foreign / "keep.txt").read_text() == "mine"

    link = tmp_path / "link"
    link.symlink_to(foreign)
    assert sweep(good, link)[0].returncode == 2
    assert sweep(good, tmp_path / "with space")[0].returncode == 2

    own = tmp_path / "own"
    assert sweep(good, own)[0].returncode == 0
    (own / "stale.row").write_text("old")
    assert sweep(good, own)[0].returncode == 0
    assert not (own / "stale.row").exists()
