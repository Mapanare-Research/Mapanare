"""Failures while bootstrapping must name the failing stage and stop early."""

import gzip
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _executable(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\nset -eu\n" + body + "\n", encoding="utf-8")
    path.chmod(0o755)


CASES = [
    ("seed-tampered", "does not match bootstrap/seed", 1),
    ("seed-error", "Undefined function '__mn_build_cache_lookup'", 7),
    ("seed-empty", "seed emitted empty stage 1 IR", 1),
    ("stage1-error", "stage 1 failed compiling the original source", 8),
    ("stage1-empty", "stage 1 emitted empty stage 2 IR", 1),
    ("smoke", "no main function", 1),
    ("drift", "does not reproduce its own LLVM", 1),
    ("golden", "failed golden verification", 1),
    ("valid", "", 0),
]


@pytest.mark.parametrize("failure, message, code", CASES)
def test_seed_stops_on_invalid_emission(
    tmp_path: Path, failure: str, message: str, code: int
) -> None:
    if sys.platform != "linux":
        pytest.skip("requires Linux")

    script = tmp_path / "scripts/build_from_seed.sh"
    seed_dir = tmp_path / "bootstrap/seed"
    source = tmp_path / "mapanare/self/mnc_all.mn"
    for path in (script, seed_dir / "SHA256SUMS", source):
        path.parent.mkdir(parents=True)
    script.write_text((ROOT / "scripts/build_from_seed.sh").read_text(encoding="utf-8"))
    (tmp_path / "VERSION").write_bytes(b"5.54.2\r\n")
    original = b"// original compiler source\n"
    source.write_bytes(original)
    output = tmp_path / "mnc"
    output.write_bytes(b"previous compiler")
    golden = tmp_path / "tests/golden"
    golden.mkdir(parents=True)
    for name in ("01_hello", "02_arithmetic"):
        (golden / f"{name}.mn").touch()

    # No native build is necessary. Stub the tools in a private checkout, let
    # "linking" install a stub compiler, and insist that both emitters see the
    # original source.
    seed = tmp_path / "seed-stub"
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

    def digest(data: bytes) -> str:
        return "0" * 64 if failure == "seed-tampered" else hashlib.sha256(data).hexdigest()

    packed = gzip.compress(b"; seed\n", mtime=0)
    (seed_dir / "mnc-sysv.ll.gz").write_bytes(packed)
    (seed_dir / "SHA256SUMS").write_text(f"{digest(packed)}  mnc-sysv.ll.gz\n")

    _executable(
        tmp_path / "clang",
        """
for arg in "$@"; do
    case "$arg" in
        */mnc-stage1.link.ll)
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
  */mnc-seed) cp "$SEED_STUB" "$2" ;;
  */mnc-stage1) cp "$STUB" "$2" ;;
  */mnc) cp "$CANDIDATE_STUB" "$2" ;;
  */compact) printf '#!/bin/sh\\ncp "$1" "$2"\\n' > "$2"; chmod +x "$2" ;;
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
            "CC": "gcc",
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "FAILURE": failure,
            "SOURCE_PATH": str(source),
            "SEED_STUB": str(seed),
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
        assert "scripts/verify_fixed_point.py --update-seed" in result.stderr
        assert "python scripts/build_stage1.py --python" in result.stderr
    assert source.read_bytes() == original
    if failure == "valid":
        assert output.read_bytes() == candidate.read_bytes()
        assert "2 pass, 0 fail" in result.stdout
        assert "Stage 2 and stage 3 LLVM are identical" in result.stdout
    else:
        assert output.read_bytes() == b"previous compiler"


def test_checked_in_seed_matches_its_record() -> None:
    """The seed files, their sums and the manifest describe the same bytes."""
    seed = ROOT / "bootstrap/seed"
    sums = {
        name: digest
        for digest, name in (
            line.split() for line in (seed / "SHA256SUMS").read_text().splitlines()
        )
    }
    assert set(sums) == {"mnc-sysv.ll.gz", "mnc-win64.ll.gz"}
    manifest = json.loads((seed / "manifest.json").read_text())
    for name, digest in sums.items():
        packed = (seed / name).read_bytes()
        assert hashlib.sha256(packed).hexdigest() == digest
        assert manifest["files"][name]["sha256"] == digest
        triple = manifest["files"][name]["target"]
        assert f'target triple = "{triple}"'.encode() in gzip.decompress(packed)[:4096]
    assert manifest["stage1_goldens"] == manifest["stage2_goldens"]


def test_executable_seed_matches_its_record() -> None:
    seed = ROOT / "bootstrap/seed/linux-x86_64"
    digest, name = (seed / "mnc.sha256").read_text().split()
    assert name == "mnc"
    assert hashlib.sha256((seed / name).read_bytes()).hexdigest() == digest
