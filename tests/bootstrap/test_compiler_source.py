"""Check the source used by seed builds and exercise the native MIR verifier."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mapanare.cli import _compile_to_llvm_ir
from mapanare.mir_opt import MIROptLevel as OptLevel
from scripts.concat_self import SELF_DIR, concat

ROOT = SELF_DIR.parents[1]
GENERATOR = ROOT / "scripts/concat_self.py"


def test_generated_compiler_matches_sources() -> None:
    assert (SELF_DIR / "mnc_all.mn").read_text(encoding="utf-8") == concat()


@pytest.mark.parametrize("opt", ["-O0", "-O2"])
def test_native_repeated_return_and_enum_writeback(tmp_path: Path, opt: str) -> None:
    """Mirror the successive compiler passes that read the same Return instruction."""
    compiler = os.environ.get("MAPANARE_TEST_MNC")
    if compiler is None:
        pytest.skip("set MAPANARE_TEST_MNC to the verified Linux successor")
    runtime = Path(
        os.environ.get("MAPANARE_TEST_RUNTIME", ROOT / "runtime/native/libmapanare_rt.a")
    )
    source = tmp_path / "returns.mn"
    source.write_text(
        """struct Record:
    name: String
    items: List<String>
enum Operation:
    Yield(Option<Record>)
    Skip
struct Block:
    steps: List<Operation>
enum Action:
    Run(List<String>)

fn project(op: Operation) -> Option<Record>:
    match op:
        Yield(value) => return value
        _ => return None

fn inspect(op: Operation):
    let selected: Option<Record> = project(op)
    match selected:
        Some(record) => print(record.name + record.items[0])
        _ => print("absent")

fn main():
    let args: List<String> = ["!"]
    let action: Action = Action::Run(args)
    print(len(args))
    let record: Record = new Record { name: "item" + str(7), items: args }
    let op: Operation = Operation::Yield(Some(record))
    let mut steps: List<Operation> = []
    steps.push(op)
    let block: Block = new Block { steps: steps }
    let mut changed: List<Operation> = block.steps
    changed[0] = Operation::Skip
    inspect(block.steps[0])
    inspect(block.steps[0])
    inspect(changed[0])
    inspect(Operation::Yield(None))
""",
        encoding="utf-8",
    )
    ir = source.with_suffix(".ll")
    ir.write_bytes(subprocess.check_output([compiler, "emit-llvm", source], timeout=30))
    subprocess.run(["llvm-as", ir, "-o", os.devnull], check=True, timeout=30)
    exe = tmp_path / "returns"
    subprocess.run(
        ["clang", opt, ir, runtime, "-lm", "-ldl", "-lpthread", "-o", exe],
        check=True,
        timeout=30,
    )
    expected = "1\nitem7!\nitem7!\nabsent\nabsent\n"
    assert subprocess.check_output([exe], text=True, timeout=10) == expected


def test_nested_option_payload_cleanup(tmp_path: Path) -> None:
    """An empty box and a borrowed copy of a nested payload both need safe cleanup."""
    compiler = os.environ.get("MAPANARE_TEST_MNC")
    if compiler is None:
        pytest.skip("set MAPANARE_TEST_MNC to the verified Linux successor")
    runtime = Path(
        os.environ.get("MAPANARE_TEST_RUNTIME", ROOT / "runtime/native/libmapanare_rt.a")
    )
    source = tmp_path / "boxed.mn"
    source.write_text(
        """struct Label:
    text: String
struct Row:
    label: Label
fn lookup(hit: Bool) -> Option<Row>:
    if hit:
        let inner: Label = new Label { text: "hello" }
        let row: Row = new Row { label: inner }
        return Some(row)
    return None
fn show(hit: Bool):
    let x: Option<Row> = lookup(hit)
    let y: Option<Row> = x
    match y:
        Some(row) => print(row.label.text)
        _ => print("none")
fn main():
    show(false)
    show(true)
""",
        encoding="utf-8",
    )
    ir = subprocess.check_output([compiler, "emit-llvm", source], timeout=30)
    module = source.with_suffix(".ll")
    module.write_bytes(ir)
    subprocess.run(["llvm-as", module, "-o", os.devnull], check=True, timeout=30)
    exe = tmp_path / "boxed"
    subprocess.run(
        ["clang", "-O2", module, runtime, "-lm", "-ldl", "-lpthread", "-o", exe],
        check=True,
        timeout=30,
    )
    assert subprocess.check_output([exe], text=True, timeout=10) == "none\nhello\n"


@pytest.mark.parametrize("command", ["emit-llvm", "build", "compile"])
@pytest.mark.parametrize("alias", ["same", "hardlink", "symlink"])
def test_native_output_preserves_source(tmp_path: Path, command: str, alias: str) -> None:
    compiler = os.environ.get("MAPANARE_TEST_MNC")
    if compiler is None:
        pytest.skip("set MAPANARE_TEST_MNC to the verified Linux successor")
    src = tmp_path / "original.mn"
    original = b"fn main():\n    print(101)\n"
    src.write_bytes(original)
    output = tmp_path / "other"
    if alias == "hardlink":
        os.link(src, output)
    elif alias == "symlink":
        output.symlink_to(src)
    else:
        output = src
    result = subprocess.run(
        [compiler, command, src, "-o", output], text=True, capture_output=True, timeout=30
    )
    assert result.returncode != 0
    assert "refusing to overwrite input" in result.stderr
    assert src.read_bytes() == original and output.samefile(src)


def test_snapshot_check_is_read_only(tmp_path: Path) -> None:
    path = tmp_path / "compiler.mn"
    check = [sys.executable, str(GENERATOR), "--check", str(path)]
    assert subprocess.run(check).returncode != 0
    assert not path.exists()
    subprocess.run([sys.executable, str(GENERATOR), str(path)], check=True)
    assert path.read_bytes() == concat().encode()
    subprocess.run(check, check=True)
    stale = path.read_bytes() + b"// stale\n"
    path.write_bytes(stale)
    assert subprocess.run(check).returncode != 0
    assert path.read_bytes() == stale


def test_compiler_source_gates() -> None:
    """Seed, fixed-point and release jobs must agree on the checked input."""
    workflows = ROOT / ".github/workflows"
    ci = (workflows / "ci.yml").read_text(encoding="utf-8")
    release = (workflows / "publish.yml").read_text(encoding="utf-8")
    assert "python scripts/concat_self.py --check" in ci
    for name in ("bootstrap", "bootstrap-from-seed", "fixed-point"):
        job = ci.split(f"\n  {name}:\n", 1)[1].split("\n    steps:", 1)[0]
        assert "needs: compiler-source" in job
    assert 'cmp mapanare/self/mnc_all.mn "$(dirname "$1")/mnc_all.mn"' in ci
    assert 'export MAPANARE_TEST_MNC="$1"' in ci
    assert "python -m pytest -q tests/bootstrap/test_compiler_source.py" in ci
    native = release.split("\n  build-native:", 1)[1]
    assert native.index("python scripts/concat_self.py --check") < native.index("build_stage1.py")
    assert "cmp stage2.ll stage3.ll" in native
    assert "cmp /tmp/stage2.ll /tmp/stage3.ll" in native


@pytest.mark.parametrize(
    "expression, expected, error",
    [
        ("(-7) / 3", "-2", ""),
        ("(-7) % 3", "-1", ""),
        ("1.0 / 2.0", "0.500000", ""),
        ("7 / 0", "", "MN-R0003: integer division by zero"),
        ("7 % 0", "", "MN-R0003: integer division by zero"),
        ("(-9223372036854775807 - 1) / (-1)", "", "integer division overflow"),
        ("(-9223372036854775807 - 1) % (-1)", "", "integer division overflow"),
    ],
)
def test_native_successor_codegen(
    tmp_path: Path, expression: str, expected: str, error: str
) -> None:
    """Only exercise a specified build. An old compiler on PATH can mask regressions."""
    compiler = os.environ.get("MAPANARE_TEST_MNC")
    if compiler is None:
        pytest.skip("set MAPANARE_TEST_MNC to the verified Linux successor")
    runtime = Path(
        os.environ.get("MAPANARE_TEST_RUNTIME", ROOT / "runtime/native/libmapanare_rt.a")
    )
    source = tmp_path / "probe.mn"
    source.write_text(f"fn main():\n    print({expression})\n", encoding="utf-8")
    ir = subprocess.check_output([compiler, "emit-llvm", source], text=True, timeout=30)
    definitions = [line for line in ir.splitlines() if line.startswith("define ")]
    assert definitions and all("willreturn" not in line for line in definitions)
    assert ("call void @.mn.check.div(" in ir) == ("." not in expression)
    module = source.with_suffix(".ll")
    module.write_text(ir, encoding="utf-8")
    subprocess.run(["llvm-as", module, "-o", os.devnull], check=True, timeout=30)
    for opt in ("-O0", "-O2"):
        exe = tmp_path / f"probe{opt}"
        subprocess.run(
            ["clang", opt, module, runtime, "-lm", "-ldl", "-lpthread", "-o", exe],
            check=True,
            timeout=30,
        )
        result = subprocess.run([exe], capture_output=True, text=True, timeout=10)
        assert result.returncode == (1 if error else 0)
        assert result.stdout.strip() == expected
        assert result.stderr.strip() == (f"mapanare panic: {error}" if error else "")


def test_native_verifier_boundaries(tmp_path: Path) -> None:
    """Supply malformed blocks directly. The frontend normally prevents them."""
    clang = shutil.which("clang")
    rt = Path(os.environ.get("MAPANARE_TEST_RUNTIME", ROOT / "runtime/native/libmapanare_rt.a"))
    if sys.platform != "linux" or not clang or not rt.is_file():
        pytest.skip("needs a Linux runtime archive and clang")

    # Exercise the production verifier and the driver's rejection branch
    # against minimal MIR records, avoiding a complete compiler rebuild.
    lower = (SELF_DIR / "lower.mn").read_text(encoding="utf-8")
    driver = (SELF_DIR / "main.mn").read_text(encoding="utf-8")
    begin = lower.index("struct VerifyError:")
    verifier = lower[begin : lower.index("// Public API", begin)]
    gate = driver[driver.index("    if len(verify_errs) > 0:") : driver.index("    // Stage 6:")]
    source = f"""
struct Instruction:
    kind: String
struct BasicBlock:
    label: String,
    instructions: List<Instruction>
struct MIRFunction:
    name: String,
    blocks: List<BasicBlock>
struct MIRModule:
    functions: List<MIRFunction>
struct SemanticError:
    code: Int
fn is_terminator(inst: Instruction) -> Bool = inst.kind == "ret"
fn instr_kind(inst: Instruction) -> String = inst.kind
fn new_compile_result(ok: Bool, ir: String, errors: List<SemanticError>) -> Bool = ok
{verifier}
fn accepts(verify_errs: List<VerifyError>) -> Bool:
{gate}
    return true
fn check_count(count: Int):
    let mut errors: List<VerifyError> = []
    for i in 0..count:
        errors.push(new_verify_error("f", "bb", "bad"))
    print(accepts(errors))

fn main():
    check_count(0)
    check_count(999)
    check_count(1000)
    check_count(1001)
    let ordinary: Instruction = new Instruction {{ kind: "op" }}
    let term: Instruction = new Instruction {{ kind: "ret" }}
    let phi: Instruction = new Instruction {{ kind: "phi" }}
    let mut ops: List<Instruction> = []
    for i in 0..2000:
        ops.push(ordinary)
    ops.push(term)
    ops.push(phi)
    ops.push(term)
    let valid: BasicBlock = new BasicBlock {{ label: "ok", instructions: [term] }}
    let bad: BasicBlock = new BasicBlock {{ label: "bad", instructions: ops }}
    let mut blocks: List<BasicBlock> = []
    for i in 0..2000:
        blocks.push(valid)
    blocks.push(bad)
    let func: MIRFunction = new MIRFunction {{ name: "probe", blocks: blocks }}
    let errors: List<VerifyError> = verify_function(func)
    print(len(errors))
"""
    ir = tmp_path / "verify.ll"
    ir.write_text(_compile_to_llvm_ir(source, "verify.mn", opt_level=OptLevel.O0))
    exe = tmp_path / "verify"
    subprocess.run([clang, "-O2", ir, rt, "-lm", "-ldl", "-lpthread", "-o", exe], check=True)
    result = subprocess.run([exe], capture_output=True, text=True, timeout=15, check=True)
    assert result.stdout.splitlines() == ["true", "false", "false", "false", "2"]
    assert result.stderr.count("f::bb: bad") == 999 + 1000 + 1000
    assert result.stderr.count("additional verifier diagnostics omitted") == 1
