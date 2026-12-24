from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

import mapanare.toolchain as toolchain


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    return path


def _pyinstaller_root(monkeypatch, root: Path) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    exe = _touch(root / "mapanare.exe")
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)


def _stub_probe(monkeypatch) -> None:
    monkeypatch.setattr(toolchain, "_probe_compiler", lambda _path: True)
    monkeypatch.setattr(toolchain, "_candidate_install_paths", lambda: [])


def test_pyinstaller_sdk_clang_wins(monkeypatch, tmp_path):
    root = tmp_path / "install"
    sdk_clang = _touch(root / "sdk" / "bin" / "clang.exe")
    _touch(root / "toolchain" / "bin" / "gcc.exe")
    _pyinstaller_root(monkeypatch, root)
    _stub_probe(monkeypatch)
    monkeypatch.setattr(toolchain.shutil, "which", lambda name: f"C:/system/{name}.exe")

    detected = toolchain.detect_toolchain()

    assert detected is not None
    assert detected.name == "clang"
    assert Path(detected.compiler) == sdk_clang
    assert Path(detected.bin_dir or "") == sdk_clang.parent


def test_pyinstaller_legacy_toolchain_gcc_still_works(monkeypatch, tmp_path):
    root = tmp_path / "install"
    legacy_gcc = _touch(root / "toolchain" / "bin" / "gcc.exe")
    _pyinstaller_root(monkeypatch, root)
    _stub_probe(monkeypatch)
    monkeypatch.setattr(toolchain.shutil, "which", lambda _name: None)

    detected = toolchain.detect_toolchain()

    assert detected is not None
    assert detected.name == "gcc"
    assert Path(detected.compiler) == legacy_gcc
    assert Path(detected.bin_dir or "") == legacy_gcc.parent


def test_clang_only_sdk_does_not_fall_through_to_system_gcc(monkeypatch, tmp_path):
    root = tmp_path / "install"
    sdk_clang = _touch(root / "sdk" / "bin" / "clang.exe")
    _pyinstaller_root(monkeypatch, root)
    _stub_probe(monkeypatch)
    monkeypatch.setattr(
        toolchain.shutil,
        "which",
        lambda name: "C:/system/gcc.exe" if name == "gcc" else None,
    )

    detected = toolchain.detect_toolchain()

    assert detected is not None
    assert detected.name == "clang"
    assert Path(detected.compiler) == sdk_clang


def test_bundled_runtime_archive_is_detected(monkeypatch, tmp_path):
    root = tmp_path / "install"
    _touch(root / "sdk" / "bin" / "clang.exe")
    rt_archive = _touch(root / "sdk" / "lib" / "mapanare" / "libmapanare_rt.a")
    _pyinstaller_root(monkeypatch, root)
    _stub_probe(monkeypatch)
    monkeypatch.setattr(toolchain.shutil, "which", lambda _name: None)

    detected = toolchain.detect_toolchain()

    assert detected is not None
    assert detected.rt_archive == str(rt_archive)


def test_no_bundled_sdk_falls_back_to_path(monkeypatch, tmp_path):
    root = tmp_path / "install"
    _pyinstaller_root(monkeypatch, root)
    _stub_probe(monkeypatch)
    system_gcc = "C:/system/gcc.exe"
    monkeypatch.setattr(
        toolchain.shutil,
        "which",
        lambda name: system_gcc if name == "gcc" else None,
    )

    detected = toolchain.detect_toolchain()

    assert detected is not None
    assert detected.name == "gcc"
    assert detected.compiler == system_gcc
    assert detected.bin_dir is None


def test_unix_ignores_windows_sdk_in_shared_checkout(monkeypatch, tmp_path):
    root = tmp_path / "install"
    _touch(root / "sdk" / "bin" / "clang.exe")
    _touch(root / "toolchain" / "bin" / "gcc.exe")
    _pyinstaller_root(monkeypatch, root)
    _stub_probe(monkeypatch)
    monkeypatch.setattr(
        toolchain.shutil, "which", lambda name: "/usr/bin/gcc" if name == "gcc" else None
    )

    for platform in ("linux", "darwin"):
        monkeypatch.setattr(sys, "platform", platform)
        assert toolchain._bundle_root() is None
        detected = toolchain.detect_toolchain()
        assert detected is not None
        assert detected.compiler == "/usr/bin/gcc"
        assert detected.bin_dir is None
        assert detected.rt_archive is None


@pytest.mark.parametrize("layout", ["sdk/bin", "llvm/bin", "llvm", "toolchain/bin"])
def test_windows_installer_fallback(monkeypatch, tmp_path, layout):
    _pyinstaller_root(monkeypatch, tmp_path / "minimal")
    local = tmp_path / "Local AppData"
    compiler = _touch(local / "Mapanare" / "bin" / layout / "clang.exe")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.delenv("MAPANARE_INSTALL_DIR", raising=False)
    monkeypatch.setattr(toolchain, "_probe_compiler", lambda path: path == str(compiler))
    monkeypatch.setattr(toolchain.shutil, "which", lambda _: None)
    original = os.environ.get("PATH")
    tc = toolchain.detect_toolchain()
    assert tc is not None and Path(tc.compiler) == compiler
    assert tc.rt_archive is None
    assert toolchain.invocation_env(tc)["PATH"].startswith(str(compiler.parent) + os.pathsep)
    assert os.environ.get("PATH") == original


def test_windows_explicit_install_and_path_priority(monkeypatch, tmp_path):
    _pyinstaller_root(monkeypatch, tmp_path / "minimal")
    custom = tmp_path / "sdk install"
    gcc = _touch(custom / "toolchain" / "bin" / "gcc.exe")
    monkeypatch.setenv("MAPANARE_INSTALL_DIR", str(custom))
    monkeypatch.setattr(toolchain, "_probe_compiler", lambda _: True)
    monkeypatch.setattr(toolchain.shutil, "which", lambda name: f"system/{name}.exe")
    assert toolchain.detect_toolchain().compiler == "system/gcc.exe"
    monkeypatch.setattr(toolchain.shutil, "which", lambda _: None)
    assert Path(toolchain.detect_toolchain().compiler) == gcc


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_windows_version_manager_host_selection(monkeypatch, tmp_path, encoding):
    home = tmp_path / ".mapanare"
    home.mkdir()
    (home / "default").write_text("5.56.0\n", encoding=encoding)
    monkeypatch.setenv("MAPANARE_HOME", str(home))
    monkeypatch.delenv("MAPANARE_VERSION", raising=False)
    default = str(home / "versions" / "5.56.0" / "sdk" / "bin")
    assert default in toolchain._managed_sdk_bins()
    monkeypatch.setenv("MAPANARE_VERSION", "v5.57.0")
    assert str(home / "versions" / "5.57.0" / "sdk" / "bin") in toolchain._managed_sdk_bins()
    assert default not in toolchain._managed_sdk_bins()


def test_sdk_lookup_ignores_workspace_and_relative_roots(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _touch(tmp_path / "sdk" / "bin" / "gcc.exe")
    (tmp_path / ".mapanare-version").write_text("5.56.0", encoding="utf-8")
    monkeypatch.setenv("MAPANARE_INSTALL_DIR", ".")
    monkeypatch.setenv("MAPANARE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MAPANARE_VERSION", "../outside")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("USERPROFILE", raising=False)
    assert not toolchain._managed_sdk_bins()
    monkeypatch.setattr(sys, "platform", "win32")
    assert all(Path(root).is_absolute() for root in toolchain._candidate_install_paths())
    monkeypatch.setenv("MAPANARE_INSTALL_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "platform", "linux")
    assert not toolchain._candidate_install_paths()
