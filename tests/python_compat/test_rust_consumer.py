"""Exercise the same compiled prime counter from CPython and a Rust host."""

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _run_cli(*args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "mapanare", *args],
        cwd=ROOT,
        timeout=90,
        capture_output=True,
        text=True,
    )


@pytest.mark.skipif(
    sys.platform != "linux" or platform.machine().lower() not in ("x86_64", "amd64"),
    reason="requires Linux x86-64 Rust ABI v1",
)
def test_rust_consumer(tmp_path: Path) -> None:
    for tool in ("clang", "cc", "rustc"):
        if not shutil.which(tool):
            pytest.skip(f"{tool} is required for the Rust consumer")
    if not (ROOT / "runtime/native/libmapanare_rt.a").is_file():
        pytest.skip("requires the built native runtime archive")

    # Reject unsupported behavior before writing a source file for the linker.
    invalid = tmp_path / "invalid.py"
    invalid.write_text("assert False\nprint(7)\n")
    mn = tmp_path / "primes.mn"
    refused = _run_cli("transpile", invalid, "-o", mn)
    assert refused.returncode != 0
    assert "invalid.py:1:" in refused.stderr and "assert" in refused.stderr
    assert not mn.exists()

    source = tmp_path / "reference.py"
    shutil.copyfile(ROOT / "examples/python_to_native/prime_sieve.py", source)
    translated = _run_cli("transpile", source, "-o", mn)
    assert translated.returncode == 0, translated.stderr
    bound = _run_cli("bind", "--lang", "python", mn, "-o", tmp_path / "python")
    assert bound.returncode == 0, bound.stderr
    rust_bind = _run_cli("bind", "--lang", "rust", "--export", "count_primes", mn, "-o", tmp_path)
    assert rust_bind.returncode == 0, rust_bind.stderr
    manifest = json.loads((tmp_path / "primes.abi.json").read_text())
    assert manifest["abi_version"] == 1
    assert manifest["library"] == "libprimes.so"
    assert manifest["exports"] == [
        {"name": "count_primes", "params": [{"name": "limit", "type": "i64"}], "return_type": "i64"}
    ]
    library = tmp_path / manifest["library"]
    assert hashlib.sha256(library.read_bytes()).hexdigest() == manifest["library_sha256"]
    assert "is_prime" not in (tmp_path / "primes.rs").read_text()
    # Place only the Python wrapper next to the exact library identified by the manifest.
    shutil.copyfile(tmp_path / "python" / "primes.py", tmp_path / "primes.py")

    # Isolate both consumers so a native crash fails only this test.
    python_host = tmp_path / "check.py"
    python_host.write_text("""import reference, primes
for n in [*range(501), 1000, 10_000, 2_000_000]:
    if reference.count_primes(n) != primes.count_primes(n):
        raise ValueError(f"prime count mismatch for {n}")
print("matched")
""")
    python = subprocess.run(
        [sys.executable, "-E", str(python_host)],
        cwd=tmp_path,
        timeout=90,
        capture_output=True,
        text=True,
    )
    assert python.returncode == 0, python.stderr
    # Importing the original script prints its top-level result once.
    assert python.stdout.splitlines() == ["148933", "matched"]

    rust_host = tmp_path / "check.rs"
    rust_host.write_text("""mod primes;
fn main() {
    for (n, expected) in [(0,0), (2,0), (3,1), (10,4), (100,25), (1000,168), (2_000_000,148933)] {
        // SAFETY: count_primes(Int) -> Int takes and returns a signed 64-bit scalar.
        assert_eq!(unsafe { primes::count_primes(n) }, expected);
    }
}
""")
    build = subprocess.run(
        ["rustc", "--edition=2024", "check.rs", "-L", ".", "-o", "check"],
        cwd=tmp_path,
        timeout=60,
        capture_output=True,
        text=True,
    )
    assert build.returncode == 0, build.stderr
    rust = subprocess.run(
        [str(tmp_path / "check")],
        cwd=tmp_path,
        env={**os.environ, "LD_LIBRARY_PATH": str(tmp_path)},
        timeout=30,
        capture_output=True,
        text=True,
    )
    assert rust.returncode == 0, rust.stderr
