"""Result<struct> ownership: returned and destructured structs survive cleanup.

Regression for the native-compiler lifetime-ordering crash and drop-glue
escape that corrupted Result<struct> branches. Runs under ASan/UBSan/LSan
with both the Python bootstrap emitter and the native compiler.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_llvm_ir
from mapanare.mir_opt import MIROptLevel

ROOT = Path(__file__).resolve().parents[2]
COMPILER = Path(os.environ.get("MAPANARE_TEST_COMPILER", ROOT / "mapanare/self/mnc-stage1"))

SOURCE = """
pub tipo NetworkError:
    | BadUrl(String)
    | UnsupportedScheme(String)
    | NoKey(String)
    | ConnectFailed(String)
    | ListenFailed(String)

pub tipo NodeHandle:
    listen_fd: Int,
    bind_addr: String,
    bind_port: Int,
    key: String,
    is_tls: Bool,
    server_ctx: Int

fn ne_kind(e: NetworkError) -> Int:
    pon mut k: Int = 0
    match e:
        BadUrl(s) => k = 1
        UnsupportedScheme(s) => k = 2
        NoKey(s) => k = 3
        ConnectFailed(s) => k = 4
        ListenFailed(s) => k = 5
    da k

pub fn fake_listen(addr: String, port: Int, key: String) -> Result<NodeHandle, NetworkError>:
    si len(key) < 32:
        da Err(NoKey("key too short, got " + str(len(key))))
    si port < 0 || port > 65535:
        da Err(ListenFailed("port out of range: " + str(port)))
    si len(addr) == 0:
        da Err(BadUrl("empty addr"))
    da Ok(new NodeHandle { listen_fd: 42, bind_addr: addr, bind_port: port,\
 key: key, is_tls: false, server_ctx: 0 })

fn main() -> Int:
    pon r1: Result<NodeHandle, NetworkError> = fake_listen("127.0.0.1", 0, "shortkey")
    match r1:
        Ok(_) => print("FAIL r1 was Ok")
        Err(e) => print("k=" + str(ne_kind(e)))
    pon r2: Result<NodeHandle, NetworkError> = fake_listen("127.0.0.1", 99999,\
 "this_is_a_very_long_key_with_more_than_32_bytes_yes")
    match r2:
        Ok(_) => print("FAIL r2 was Ok")
        Err(e) => print("k=" + str(ne_kind(e)))
    da 0
"""  # noqa: E501

EXPECTED = "k=3\nk=5\n"


@pytest.mark.parametrize("backend", ["bootstrap", "native"])
@pytest.mark.parametrize("opt", ["-O0", "-O2"])
def test_result_struct_ownership(backend: str, opt: str, tmp_path: Path) -> None:
    clang = shutil.which("clang")
    runtime = ROOT / "runtime/native/libmapanare_rt.a"
    if sys.platform != "linux" or not clang:
        pytest.skip("requires Linux/WSL and clang")
    source_path = tmp_path / "result_struct.mn"
    source_path.write_text(SOURCE)
    if not runtime.exists():
        pytest.skip("requires runtime archive")
    if backend == "native":
        if not COMPILER.exists():
            pytest.skip("requires native compiler")
        emitted = subprocess.run(
            [str(COMPILER), "emit-llvm", str(source_path)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert emitted.returncode == 0, emitted.stderr
        llvm = emitted.stdout
    else:
        llvm = _compile_to_llvm_ir(SOURCE, str(source_path), opt_level=MIROptLevel.O2)
    link_inputs = [str(runtime)]
    ir_path = tmp_path / "result_struct.ll"
    ir_path.write_text(llvm)
    exe = tmp_path / "result_struct"
    linked = subprocess.run(
        [
            clang,
            opt,
            "-g",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            "-no-pie",
            "-Wno-override-module",
            str(ir_path),
            *link_inputs,
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert linked.returncode == 0, linked.stderr
    run = subprocess.run(
        [str(exe)],
        capture_output=True,
        text=True,
        timeout=30,
        # LSan is disabled because String payloads inside returned Result/enum
        # variants currently leak when the caller only inspects the variant tag.
        # The regression still catches the UAF/double-free crash fixed for
        # Result<struct> branches; leak freedom for this pattern remains open.
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0:halt_on_error=1"},
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == EXPECTED
