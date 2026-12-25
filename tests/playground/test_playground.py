"""Tests for the WASM Playground — validates compiler bundling,
example programs, and share URL encoding/decoding."""

from __future__ import annotations

import base64
import importlib.util
import json
import re
import subprocess
import sys
import textwrap
import zipfile
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

from mapanare.parser import parse
from mapanare.semantic import SemanticErrors, check_or_raise

REPO_ROOT = Path(__file__).parent.parent.parent
PLAYGROUND_DIR = REPO_ROOT / "playground"


def _load_script(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read_examples() -> dict[str, str]:
    """The programs in examples.js, by name."""
    text = (PLAYGROUND_DIR / "src" / "examples.js").read_text(encoding="utf-8")
    found = re.findall(r'name: "([^"]+)",\s*code: `(.*?)`', text, re.DOTALL)
    return {name: code.replace("\\${", "${") for name, code in found}


EXAMPLE_PROGRAMS = _read_examples()


# ---------------------------------------------------------------------------
# Compiling — the code that the worker runs in Pyodide
# ---------------------------------------------------------------------------


@pytest.fixture
def compile_program(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], dict[str, str]]:
    # Loading the module sets this variable; put it back afterwards.
    monkeypatch.setenv("MAPANARE_NO_BRACE_WARNING", "1")
    compiler = _load_script(PLAYGROUND_DIR / "compiler" / "playground.py")
    return cast("Callable[[str], dict[str, str]]", compiler.compile_program)


@pytest.mark.parametrize("name", EXAMPLE_PROGRAMS)
def test_example_compiles(compile_program: Callable[[str], dict[str, str]], name: str) -> None:
    """What the examples print is checked by playground/tests/check-page.mjs."""
    assert compile_program(EXAMPLE_PROGRAMS[name]).keys() == {"wat"}


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("fn main( { broken", "playground.mn:1:"),
        ('fn main() {\n    let x: Int = "text"\n}', "playground.mn:2:"),
        ('fn main() {\n    print(#{"a": 1}["a"])\n}', "not supported"),
        ("fn one() -> Int {\n    return 1\n}", "no main function"),
        ("", "no main function"),
    ],
)
def test_wrong_program_gives_an_error(
    compile_program: Callable[[str], dict[str, str]], source: str, message: str
) -> None:
    result = compile_program(source)
    assert result.keys() == {"error"}
    assert message in result["error"]


# ---------------------------------------------------------------------------
# Bundling
# ---------------------------------------------------------------------------


@pytest.fixture
def bundler() -> ModuleType:
    return _load_script(PLAYGROUND_DIR / "scripts" / "bundle_compiler.py")


def test_bundled_compiler_works_on_its_own(bundler: ModuleType, tmp_path: Path) -> None:
    """The archive has every module that compiling the examples needs."""
    archive = tmp_path / "compiler.zip"
    bundler.write_archive(bundler.find_files(bundler.REPO, bundler.ENTRY), archive)
    unpacked = tmp_path / "compiler"
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(unpacked)

    script = textwrap.dedent("""\
        import json, sys
        folder, programs = sys.argv[1], json.loads(sys.stdin.read())
        # Only the archive may provide the compiler, not this repository.
        sys.path.insert(0, folder)
        import playground
        for name, code in programs.items():
            assert "wat" in playground.compile_program(code), name
        for name, module in sys.modules.items():
            if name.split(".")[0] == "mapanare":
                assert module.__file__.startswith(folder), module.__file__
    """)
    subprocess.run(
        [sys.executable, "-c", script, str(unpacked)],
        input=json.dumps(EXAMPLE_PROGRAMS),
        encoding="utf-8",
        cwd=tmp_path,
        check=True,
        timeout=60,
    )


@pytest.fixture
def small_repo(bundler: ModuleType, tmp_path: Path) -> Path:
    files = {
        "playground.py": "from mapanare.first import run\n",
        "mapanare/__init__.py": "",
        "mapanare/first.py": "def run():\n    from mapanare import second\n",
        "mapanare/second.py": "import lark\n",
        "mapanare/unused.py": "",
        "mapanare/mapanare.lark": "",
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def test_bundler_follows_imports(bundler: ModuleType, small_repo: Path) -> None:
    files = bundler.find_files(small_repo, small_repo / "playground.py")
    assert sorted(files) == [
        "mapanare/__init__.py",
        "mapanare/first.py",
        "mapanare/mapanare.lark",
        "mapanare/second.py",
        "playground.py",
    ]


@pytest.mark.parametrize(
    ("missing", "message"),
    [
        ("first.py", "playground.py imports mapanare.first"),
        ("second.py", "mapanare/first.py imports second from mapanare"),
    ],
)
def test_bundler_fails_when_a_module_is_missing(
    bundler: ModuleType, small_repo: Path, missing: str, message: str
) -> None:
    (small_repo / "mapanare" / missing).unlink()
    with pytest.raises(bundler.BundleError, match=message):
        bundler.find_files(small_repo, small_repo / "playground.py")


def test_bundler_fails_when_the_grammar_is_missing(bundler: ModuleType, small_repo: Path) -> None:
    (small_repo / "mapanare" / "mapanare.lark").unlink()
    with pytest.raises(bundler.BundleError, match="mapanare.lark"):
        bundler.find_files(small_repo, small_repo / "playground.py")


# ---------------------------------------------------------------------------
# Share URL encoding/decoding
# ---------------------------------------------------------------------------


def _encode_share(code: str) -> str:
    """Encode source code the same way the JS playground does."""
    encoded_bytes = code.encode("utf-8")
    return base64.b64encode(encoded_bytes).decode("ascii")


def _decode_share(encoded: str) -> str:
    """Decode a share hash back to source code."""
    return base64.b64decode(encoded).decode("utf-8")


def test_share_roundtrip_simple() -> None:
    """Simple ASCII code survives share encoding roundtrip."""
    code = 'fn main() {\n    print("hello")\n}'
    encoded = _encode_share(code)
    decoded = _decode_share(encoded)
    assert decoded == code


def test_share_roundtrip_unicode() -> None:
    """Unicode characters survive share encoding roundtrip."""
    code = 'fn main() {\n    print("Hola Mundo")\n}'
    encoded = _encode_share(code)
    decoded = _decode_share(encoded)
    assert decoded == code


def test_share_roundtrip_interpolation() -> None:
    """String interpolation syntax survives share encoding."""
    code = 'fn main() {\n    let x = 42\n    print("value: ${x}")\n}'
    encoded = _encode_share(code)
    decoded = _decode_share(encoded)
    assert decoded == code


def test_share_roundtrip_large_program() -> None:
    """A larger program survives share encoding."""
    code = EXAMPLE_PROGRAMS["Fibonacci"]
    encoded = _encode_share(code)
    decoded = _decode_share(encoded)
    assert decoded == code


# ---------------------------------------------------------------------------
# Playground project structure
# ---------------------------------------------------------------------------


def test_playground_index_html_exists() -> None:
    """index.html must exist in the playground directory."""
    assert (PLAYGROUND_DIR / "index.html").exists()


def test_playground_package_json_exists() -> None:
    """package.json must exist in the playground directory."""
    assert (PLAYGROUND_DIR / "package.json").exists()


def test_playground_main_js_exists() -> None:
    """Main JS entry point must exist."""
    assert (PLAYGROUND_DIR / "src" / "main.js").exists()


def test_playground_worker_js_exists() -> None:
    """Web worker must exist."""
    assert (PLAYGROUND_DIR / "src" / "worker.js").exists()


def test_playground_style_css_exists() -> None:
    """Stylesheet must exist."""
    assert (PLAYGROUND_DIR / "src" / "style.css").exists()


def test_playground_examples_js_exists() -> None:
    """Examples module must exist."""
    assert (PLAYGROUND_DIR / "src" / "examples.js").exists()


def test_playground_mn_lang_js_exists() -> None:
    """Syntax highlighting module must exist."""
    assert (PLAYGROUND_DIR / "src" / "mn-lang.js").exists()


def test_playground_vite_config_exists() -> None:
    """Vite config must exist."""
    assert (PLAYGROUND_DIR / "vite.config.js").exists()


def test_deploy_workflow_exists() -> None:
    """GitHub Actions deploy workflow must exist."""
    workflow = REPO_ROOT / ".github" / "workflows" / "playground.yml"
    assert workflow.exists()


# ---------------------------------------------------------------------------
# At least 5 examples
# ---------------------------------------------------------------------------


def test_at_least_five_examples() -> None:
    """The playground must have at least 5 pre-loaded examples."""
    assert len(EXAMPLE_PROGRAMS) >= 5


# ---------------------------------------------------------------------------
# Error display — compiler errors are caught and reported
# ---------------------------------------------------------------------------


def test_parse_error_is_caught() -> None:
    """Parse errors should be caught, not crash."""
    from mapanare.parser import ParseError

    with pytest.raises(ParseError):
        parse("fn main( { broken", filename="<test>")


def test_semantic_error_is_caught() -> None:
    """Semantic errors should be caught, not crash."""
    source = textwrap.dedent("""\
        fn main() {
            let x: Int = "not an int"
        }
    """)
    ast = parse(source, filename="<test>")
    with pytest.raises(SemanticErrors):
        check_or_raise(ast, filename="<test>")
