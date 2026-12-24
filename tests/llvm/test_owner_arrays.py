"""Many owners and early exits must preserve escaping fields and release the rest."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_llvm_ir

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = Path(os.getenv("MAPANARE_TEST_RUNTIME", ROOT / "runtime/native/libmapanare_rt.a"))


def _many_owners() -> str:
    lines = [
        "struct Item:",
        "    numbers: List<String>",
        "    label: String",
        "",
        "fn make(i: Int) -> Item:",
        '    return new Item { numbers: [str(i)], label: "value" + str(i) }',
        "",
        "fn choose(stop: Int) -> Item:",
    ]
    for i in range(22):
        lines.extend(
            [
                f"    let item{i}: Item = make({i})",
                f'    let label{i}: String = "temporary" + str(stop + {i})',
                f"    if stop == {i}:",
                f"        print(label{i})",
                f"        return item{i}",
            ]
        )
    lines.extend(
        [
            "    return item0",
            "",
            "fn main():",
            "    for j in 0..23:",
            "        let selected: Item = choose(j)",
            "        print(selected.label)",
            "        print(selected.numbers[0])",
        ]
    )
    return "\n".join(lines) + "\n"


def test_grouped_field_cleanup() -> None:
    ir = _compile_to_llvm_ir(_many_owners(), "owners.mn")
    assert "%owners.lists = alloca [" in ir
    assert "call void @__mn_drop_many_lists(ptr %owners.lists," in ir
    assert "%owners.strings = alloca [" in ir
    assert "%owners.locals = alloca [" in ir
    assert "owners.loop." in ir


@pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("clang") or not RUNTIME.is_file(),
    reason="v5.59.0 native ownership checks require Linux, Clang and the runtime",
)
@pytest.mark.parametrize("opt", ["-O0", "-O3"])
def test_grouped_cleanup_executes(tmp_path: Path, opt: str) -> None:
    ir = _compile_to_llvm_ir(_many_owners(), "owners.mn")
    (tmp_path / "owners.ll").write_text(ir, encoding="utf-8")
    subprocess.run(
        [
            "clang",
            opt,
            "-no-pie",
            "-fsanitize=address",
            "owners.ll",
            str(RUNTIME.resolve()),
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            "owners",
        ],
        check=True,
        cwd=tmp_path,
        timeout=60,
    )
    result = subprocess.check_output(
        ["./owners"],
        cwd=tmp_path,
        text=True,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
        timeout=30,
    )
    expected = [s for i in range(22) for s in (f"temporary{2 * i}", f"value{i}", str(i))]
    assert result.splitlines() == expected + ["value0", "0"]


@pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("clang") or not RUNTIME.is_file(),
    reason="requires Linux, Clang and the runtime",
)
@pytest.mark.parametrize("compiler", ["bootstrap", "native"])
@pytest.mark.parametrize("opt", ["-O0", "-O3"])
def test_record_list_batches(tmp_path: Path, compiler: str, opt: str) -> None:
    """Mix ordinary lists, two wide records and an early return on one path."""
    mnc = Path(os.getenv("MAPANARE_TEST_MNC", ROOT / "mapanare/self/mnc-stage1")).resolve()
    fields = "abcdefgh"
    src = "\n".join(
        [
            "struct Lines:",
            *(f"    {key}: List<Int>" for key in fields),
            "",
            "fn lines(n: Int) -> Lines:",
            "    return new Lines { "
            + ", ".join(f"{key}: [n + {i}]" for i, key in enumerate(fields))
            + " }",
            "",
            "fn visit(n: Int):",
            "    let marker: List<Int> = [n]",
            "    let left: Lines = lines(n)",
            "    if n == 1:",
            "        print(left.h[0])",
            "        return",
            "    let right: Lines = lines(n + 1)",
            "    print(marker[0] + left.a[0] + right.h[0])",
            "",
            "fn main():",
            "    visit(1)",
            "    visit(4)",
            "",
        ]
    )
    (tmp_path / "wide.mn").write_text(src, encoding="utf-8")
    args = ["emit-llvm", "wide.mn", opt]
    if compiler == "native":
        if not mnc.is_file():
            pytest.skip("requires the self-hosted compiler")
        ir = subprocess.check_output([mnc, *args], text=True, cwd=tmp_path, timeout=60)
    else:
        subprocess.run(
            [sys.executable, "-m", "mapanare", *args, "-o", "wide.ll"],
            env={**os.environ, "MAPANARE_FORCE_PYTHON": "1"},
            cwd=tmp_path,
            check=True,
            timeout=60,
        )
        ir = (tmp_path / "wide.ll").read_text()
    assert "call void @__mn_drop_many_lists(" in ir
    (tmp_path / "wide.ll").write_text(ir)
    subprocess.run(
        [
            "clang",
            opt,
            "-no-pie",
            "-fsanitize=address",
            "wide.ll",
            str(RUNTIME.resolve()),
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            "wide",
        ],
        check=True,
        cwd=tmp_path,
        timeout=60,
    )
    assert subprocess.check_output(
        ["./wide"],
        cwd=tmp_path,
        text=True,
        timeout=30,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
    ).splitlines() == ["8", "20"]
