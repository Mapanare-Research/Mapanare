"""Both LLVM spellings must snapshot wide values before the source changes."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CLANG = shutil.which("clang")


@pytest.mark.skipif(not CLANG, reason="requires clang")
@pytest.mark.parametrize("named", [True, False])
def test_snapshot_across_mutation(tmp_path: Path, named: bool) -> None:
    assert CLANG
    fields = "{ " + ", ".join(["{i64, i64}"] * 20) + " }"
    ty = "%struct.Wide" if named else fields
    header = f"{ty} = type {fields}\n" if named else ""
    # Snapshot a nonzero field, zero the original, then update another
    # field of the snapshot. An alias of the original would now read zero.
    ir = header + f"""define i32 @main() {{
entry:
  %before = alloca {ty}
  %after = alloca {ty}
  store {ty} zeroinitializer, ptr %before
  %field = getelementptr {ty}, ptr %before, i32 0, i32 2, i32 1
  store i64 29, ptr %field
  %snapshot = load {ty}, ptr %before
  store {ty} zeroinitializer, ptr %before
  %extra = add i64 10, 3
  %next = insertvalue {ty} %snapshot, i64 %extra, 4, 0
  store {ty} %next, ptr %after
  %out = load {ty}, ptr %after
  %a = extractvalue {ty} %out, 2, 1
  %b = extractvalue {ty} %out, 4, 0
  %sum = add i64 %a, %b
  %result = trunc i64 %sum to i32
  ret i32 %result
}}
"""
    source = tmp_path / "input.ll"
    source.write_text(ir, encoding="utf-8")
    tool = tmp_path / "compact.exe"
    program = tmp_path / "check.exe"
    dest = tmp_path / "output.ll"
    subprocess.run(
        [CLANG, "-std=c11", "-Werror", ROOT / "scripts/compact_records.c", "-o", tool],
        check=True,
    )
    subprocess.run([tool, source, dest], check=True)
    assert source.read_text(encoding="utf-8") == ir
    compact = dest.read_text(encoding="utf-8")
    assert compact.count("call void @__mn.bulk.") == 4
    assert "i32 0, i32 4, i32 0" in compact
    subprocess.run([CLANG, "-Oz", dest, "-o", program], check=True)
    assert subprocess.run([program]).returncode == 42


@pytest.mark.skipif(not CLANG, reason="requires clang")
def test_bounded_snapshots_and_branch_fallback(tmp_path: Path) -> None:
    assert CLANG
    # Keep the first snapshot live after wrapping the scratch pool. The
    # second branch skips the overwrite entirely. A stale scratch pointer
    # at the join would make the result depend on the predecessor.
    fields = "{ " + ", ".join(["i64"] * 52) + " }"
    ty = "%struct.Record"
    loads = "\n".join(f"  %v{i} = load {ty}, ptr %p" for i in range(10))
    ir = f"""{ty} = type {fields}
define i32 @main(i32 %argc, ptr %argv) {{
entry:
  %p = alloca {ty}
  %out = alloca {ty}
  store {ty} zeroinitializer, ptr %p
  store i64 23, ptr %p
  %initial = load {ty}, ptr %p
  %condition = icmp eq i32 %argc, 1
  br i1 %condition, label %change, label %join
change:
  store i64 7, ptr %p
{loads}
  store {ty} %initial, ptr %out
  br label %join
join:
  store {ty} %initial, ptr %out
  %wide = load i64, ptr %out
  %result = trunc i64 %wide to i32
  ret i32 %result
}}
"""
    tool = tmp_path / "compact.exe"
    program = tmp_path / "check.exe"
    source = tmp_path / "input.ll"
    dest = tmp_path / "output.ll"
    source.write_text(ir, encoding="utf-8")
    subprocess.run([CLANG, ROOT / "scripts/compact_records.c", "-o", tool], check=True)
    subprocess.run([tool, source, dest], check=True)
    compact = dest.read_text(encoding="utf-8")
    assert compact.count(f" = alloca {ty}") == 6  # two program slots and four scratch
    assert compact.count(f"store {ty} %initial, ptr %out") == 2
    subprocess.run([CLANG, "-Oz", dest, "-o", program], check=True)
    for args in ([program], [program, "skip"]):
        assert subprocess.run(args).returncode == 23
