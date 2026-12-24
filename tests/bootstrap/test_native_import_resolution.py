"""The native compiler must keep the last named definition in source order."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("repetitions", [2, 2001])
def test_local_definition_supersedes_circular_import(tmp_path: Path, repetitions: int) -> None:
    compiler = os.environ.get("MAPANARE_TEST_MNC")
    if compiler is None:
        pytest.skip("v5.57.0: set MAPANARE_TEST_MNC to the verified Linux successor")
    runtime = Path(
        os.environ.get("MAPANARE_TEST_RUNTIME", ROOT / "runtime/native/libmapanare_rt.a")
    )
    source = tmp_path / "entry.mn"
    (tmp_path / "helper.mn").write_text(
        "import entry\npub fn shared() -> Int = 1\npub fn unique() -> Int = 17\n",
        encoding="utf-8",
    )
    # Cross the original 2,000-definition scan limit with repeated imports
    # rather than making the full compiler lower thousands of dummy functions.
    source.write_text(
        "import helper\n" * repetitions
        + "fn shared() -> Int = 42\nfn main():\n    print(shared())\n    print(unique())\n",
        encoding="utf-8",
    )
    ir = subprocess.check_output([compiler, "emit-llvm", source], timeout=30)
    module = tmp_path / "entry.ll"
    module.write_bytes(ir)
    subprocess.run(["llvm-as", module, "-o", os.devnull], check=True, timeout=30)
    exe = tmp_path / "entry"
    subprocess.run(
        ["clang", "-O0", module, runtime, "-lm", "-ldl", "-lpthread", "-o", exe],
        check=True,
        timeout=30,
    )
    assert subprocess.check_output([exe], text=True, timeout=10) == "42\n17\n"


def test_sibling_after_deep_import(tmp_path: Path) -> None:
    compiler = os.environ.get("MAPANARE_TEST_MNC")
    if compiler is None:
        pytest.skip("set MAPANARE_TEST_MNC to a built compiler")
    # The recursive walk grows beyond the initial list capacity. The
    # caller must still be able to append the sibling after it returns.
    for i in range(1, 8):
        (tmp_path / f"child{i}.mn").write_text(
            f"import child{i + 1}\npub fn leaf{i}() -> Int = leaf{i + 1}()\n", encoding="utf-8"
        )
    (tmp_path / "child8.mn").write_text("pub fn leaf8() -> Int = 7\n", encoding="utf-8")
    (tmp_path / "last.mn").write_text("pub fn sibling() -> Int = 13\n", encoding="utf-8")
    source = tmp_path / "entry.mn"
    source.write_text(
        "import child1\nimport last\nfn main():\n    print(leaf1() + sibling())\n",
        encoding="utf-8",
    )
    ir = subprocess.check_output([compiler, "emit-llvm", source], timeout=30)
    assert b"@leaf8(" in ir and b"@sibling(" in ir
    subprocess.run(["llvm-as", "-o", os.devnull], input=ir, check=True, timeout=30)
