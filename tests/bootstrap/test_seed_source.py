"""The seed bootstrap must surface failed emits and stop on empty output."""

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


@pytest.mark.parametrize(
    "failure, message, code",
    [
        ("seed-tampered", "does not match bootstrap/seed/SHA256SUMS", 1),
        ("seed-error", "Undefined function '__mn_build_cache_lookup'", 7),
        ("seed-empty", "seed emitted empty stage 1 IR", 1),
        ("stage1-error", "stage 1 failed compiling the original source", 8),
        ("stage1-empty", "stage 1 emitted empty stage 2 IR", 1),
    ],
)
def test_seed_stops_on_invalid_emission(
    tmp_path: Path, failure: str, message: str, code: int
) -> None:
    if sys.platform != "linux":
        pytest.skip("requires Linux")

    script = tmp_path / "scripts/build_from_seed.sh"
    seed_ir = tmp_path / "bootstrap/seed/mnc-sysv.ll.gz"
    source = tmp_path / "mapanare/self/mnc_all.mn"
    for path in (script, seed_ir, source):
        path.parent.mkdir(parents=True)
    (tmp_path / "VERSION").write_text("0.0.0\n")
    packed = gzip.compress(b"; seed\n", mtime=0)
    digest = "0" * 64 if failure == "seed-tampered" else hashlib.sha256(packed).hexdigest()
    seed_ir.write_bytes(packed)
    (seed_ir.parent / "SHA256SUMS").write_text(f"{digest}  {seed_ir.name}\n")
    script.write_text((ROOT / "scripts/build_from_seed.sh").read_text(encoding="utf-8"))
    original = b"// original compiler source\n"
    source.write_bytes(original)
    output = tmp_path / "mnc"
    output.write_bytes(b"previous compiler")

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
  *) echo '; stage one' ;;
esac
""",
    )
    _executable(tmp_path / "clang", "exit 0")
    _executable(
        tmp_path / "gcc",
        """
while [ "$1" != "-o" ]; do shift; done
case "$2" in
  */mnc-seed) cp "$SEED_STUB" "$2" ;;
  */mnc-stage1) cp "$STUB" "$2" ;;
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
""",
    )
    result = subprocess.run(
        ["bash", str(script)],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "FAILURE": failure,
            "SOURCE_PATH": str(source),
            "SEED_STUB": str(seed),
            "STUB": str(stage1),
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
    assert source.read_bytes() == original
    assert output.read_bytes() == b"previous compiler"


def test_checked_in_seed_matches_its_record() -> None:
    """The seed files, their sums and the manifest describe the same bytes."""
    seed = ROOT / "bootstrap/seed"
    sums = {
        name: digest
        for digest, name in (line.split() for line in (seed / "SHA256SUMS").read_text().splitlines())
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
