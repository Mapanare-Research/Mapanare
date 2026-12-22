"""The seed bootstrap must surface failed emits and stop on empty output."""

import os
import platform
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _executable(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\nset -eu\n" + body + "\n", encoding="utf-8")
    path.chmod(0o755)


@pytest.mark.parametrize(
    "failure, message, code",
    [
        ("seed-error", "Undefined function '__mn_build_cache_lookup'", 7),
        ("seed-empty", "seed emitted empty stage 1 IR", 1),
        ("stage1-error", "stage 1 failed compiling the original source", 8),
        ("stage1-empty", "stage 1 emitted empty stage 2 IR", 1),
        ("smoke", "no main function", 1),
        ("drift", "", 1),
        ("golden", "failed golden verification", 1),
        ("valid", "", 0),
    ],
)
def test_seed_stops_on_invalid_emission(
    tmp_path: Path, failure: str, message: str, code: int
) -> None:
    if sys.platform != "linux" or platform.machine() != "x86_64":
        pytest.skip("requires the Linux x86_64 bootstrap layout")

    script = tmp_path / "scripts/build_from_seed.sh"
    seed = tmp_path / "bootstrap/seed/linux-x86_64/mnc"
    source = tmp_path / "mapanare/self/mnc_all.mn"
    for path in (script, seed, source):
        path.parent.mkdir(parents=True)
    script.write_text((ROOT / "scripts/build_from_seed.sh").read_text(encoding="utf-8"))
    (script.parent / "compact_records.c").write_bytes(
        (ROOT / "scripts/compact_records.c").read_bytes()
    )
    (tmp_path / "VERSION").write_bytes(b"5.54.2\r\n")
    original = b"// original compiler source\n"
    source.write_bytes(original)
    output = tmp_path / "mnc"
    output.write_bytes(b"previous compiler")
    golden = tmp_path / "tests/golden"
    golden.mkdir(parents=True)
    for name in ("01_hello", "02_arithmetic"):
        (golden / f"{name}.mn").touch()

    # No native build is necessary. Stub the seed and linker in a private
    # checkout and insist that both emitters see the original source.
    _executable(
        seed,
        """
test "$1" = emit-llvm
test "$2" = "$SOURCE_PATH"
case "$FAILURE" in
  seed-error)
    echo 'partial IR'
    echo "Undefined function '__mn_build_cache_lookup'" >&2
    exit 7 ;;
  seed-empty) exit 0 ;;
  *)
    echo 'define internal void @f() { ret void }'
    echo '@s = constant [16 x i8] c"define internal "' ;;
esac
""",
    )
    _executable(
        tmp_path / "clang",
        """
for arg in "$@"; do
    case "$arg" in
        */mapanare_stage1.ll)
            grep -Fxq 'define void @f() { ret void }' "$arg"
            grep -Fxq '@s = constant [16 x i8] c"define internal "' "$arg"
            ;;
    esac
done
""",
    )
    _executable(tmp_path / "llvm-as", 'test -s "$1"')
    _executable(
        tmp_path / "gcc",
        """
while [ "$1" != "-o" ]; do shift; done
case "$2" in
  */mnc-stage1) cp "$STUB" "$2" ;;
  */mnc) cp "$CANDIDATE_STUB" "$2" ;;
  *.o) exit 0 ;;
  *) exit 99 ;;
esac
""",
    )
    stage1 = tmp_path / "stub"
    _executable(
        stage1,
        """
test "$1" = emit-llvm
test "$2" = "$SOURCE_PATH"
if [ "$FAILURE" = stage1-error ]; then
    echo 'stage 1 failed compiling the original source' >&2
    exit 8
fi
if [ "$FAILURE" != stage1-empty ]; then echo '; stage two'; fi
""",
    )
    candidate = tmp_path / "candidate"
    _executable(
        candidate,
        """
test "$1" = emit-llvm
if [ "$2" = "$SOURCE_PATH" ]; then
    if [ "$FAILURE" = drift ]; then echo '; different'; else echo '; stage two'; fi
    exit 0
fi
case "$FAILURE:$2" in
    smoke:*) echo '; missing entry point' ;;
    golden:*/02_arithmetic.mn) exit 0 ;;
    *) echo 'define i32 @main() { ret i32 0 }' ;;
esac
""",
    )
    result = subprocess.run(
        ["bash", str(script), "--verify"],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "FAILURE": failure,
            "SOURCE_PATH": str(source),
            "STUB": str(stage1),
            "CANDIDATE_STUB": str(candidate),
            "TMPDIR": str(tmp_path),
        },
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == code, result.stdout + result.stderr
    assert message in result.stderr
    if failure == "seed-error":
        assert "python scripts/build_stage1.py" in result.stderr
    assert source.read_bytes() == original
    if failure == "valid":
        assert output.read_bytes() == candidate.read_bytes()
        assert "2 pass, 0 fail" in result.stdout
    else:
        assert output.read_bytes() == b"previous compiler"
