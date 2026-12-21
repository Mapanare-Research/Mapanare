"""Offline checks for lock reuse and safe package replacement."""

import hashlib
import io
import json
import os
import shutil
from pathlib import Path
from unittest.mock import DEFAULT, patch

import pytest

from stdlib import pkg


def _project(root: Path) -> None:
    manifest = pkg.MapanareManifest(
        name="client", version="1.0.0", dependencies={"lib": pkg.Dependency("lib", "^1.0.0")}
    )
    pkg.save_manifest(manifest, str(root))


def _tarball(root: Path) -> bytes:
    source = root / "source"
    source.mkdir()
    pkg.save_manifest(pkg.MapanareManifest(name="lib", version="1.0.0"), str(source))
    (source / "mod.mn").write_text("pub fn answer() -> Int { return 42 }\n")
    return pkg._build_tarball(str(source))


def _registry(data: bytes) -> io.BytesIO:
    checksum = "sha256:" + hashlib.sha256(data).hexdigest()
    metadata = {"versions": [{"version": "1.0.0", "checksum": checksum}]}
    return io.BytesIO(json.dumps(metadata).encode())


def test_lock_reuse(tmp_path: Path) -> None:
    _project(tmp_path)
    data = _tarball(tmp_path)
    with patch("urllib.request.urlopen", side_effect=[_registry(data), io.BytesIO(data)]):
        (pin,) = pkg.install_all(str(tmp_path))
    lock = tmp_path / "mapanare.lock"
    original = lock.read_bytes()
    installed = tmp_path / "mn_modules" / "lib-1.0.0"
    with patch("urllib.request.urlopen", side_effect=AssertionError("must reuse installed copy")):
        assert pkg.install_all(str(tmp_path)) == [pin]
        (installed / "mod.mn").write_text("changed")
        with pytest.raises(pkg.PackageError, match="content differs"):
            pkg.install_all(str(tmp_path))
    # A clean checkout has the lock but no installed tree. Fetch the exact
    # pinned bytes directly, without asking for a newer compatible release.
    shutil.rmtree(installed)
    with patch("urllib.request.urlopen", return_value=io.BytesIO(b"different")):
        with pytest.raises(pkg.PackageError, match="mismatch"):
            pkg.install_all(str(tmp_path))
    assert not installed.exists()
    with patch("urllib.request.urlopen", return_value=io.BytesIO(data)) as download:
        assert pkg.install_all(str(tmp_path)) == [pin]
        download.assert_called_once()
        assert download.call_args.args[0].full_url == pin.git
    assert "42" in (installed / "mod.mn").read_text()
    assert lock.read_bytes() == original


@pytest.mark.parametrize("failure", ["mismatch", "missing", "corrupt", "rename"])
def test_failed_registry_install(tmp_path: Path, failure: str) -> None:
    _project(tmp_path)
    old = tmp_path / "mn_modules" / "lib-1.0.0" / "mod.mn"
    old.parent.mkdir(parents=True)
    old.write_text("old")
    lock = tmp_path / "mapanare.lock"
    pkg.save_lockfile(pkg.LockFile(), str(tmp_path))
    before = lock.read_bytes()
    data = b"invalid tarball" if failure == "corrupt" else _tarball(tmp_path)
    metadata = _registry(data)
    if failure == "missing":
        metadata = io.BytesIO(b'{"versions":[{"version":"1.0.0"}]}')
    if failure == "mismatch":
        data += b"modified"
    real_replace = os.replace
    with (
        patch("urllib.request.urlopen", side_effect=[metadata, io.BytesIO(data)]),
        patch("stdlib.pkg._install_from_git") as fallback,
        patch("stdlib.pkg.os.replace", wraps=real_replace) as replace,
    ):
        if failure == "rename":
            # Move previous content aside, fail promotion, allow rollback.
            replace.side_effect = [DEFAULT, OSError("rename failed"), DEFAULT]
        with pytest.raises(pkg.PackageError):
            pkg.install_all(str(tmp_path))
        fallback.assert_not_called()
    assert old.read_text() == "old"
    assert lock.read_bytes() == before
    assert list(old.parent.parent.iterdir()) == [old.parent]


def test_invalid_lock(tmp_path: Path) -> None:
    _project(tmp_path)
    pkg.save_lockfile(pkg.LockFile(lockfile_version=2), str(tmp_path))
    with patch("urllib.request.urlopen") as remote:
        with pytest.raises(pkg.PackageError, match="unsupported"):
            pkg.install_all(str(tmp_path))
        remote.assert_not_called()


def test_lock_source_guard(tmp_path: Path) -> None:
    _project(tmp_path)
    digest = "sha256:" + "a" * 64
    pin = pkg.LockedDependency(
        "lib", "1.0.0", "https://different.invalid/api/packages/lib/1.0.0/download", digest, digest
    )
    pkg.save_lockfile(pkg.LockFile(packages=[pin]), str(tmp_path))
    with patch("urllib.request.urlopen") as remote, patch("stdlib.pkg._install_from_git") as git:
        with pytest.raises(pkg.PackageError, match="source differs"):
            pkg.install_all(str(tmp_path))
        remote.assert_not_called()
        git.assert_not_called()


def test_locked_git(tmp_path: Path) -> None:
    _project(tmp_path)
    target = tmp_path / "mn_modules" / "lib-1.0.0"
    target.mkdir(parents=True)
    (target / "mod.mn").write_text("old")
    pin = pkg.LockedDependency(
        "lib", "1.0.0", pkg._default_git_url("lib"), "a" * 40, pkg._compute_integrity(str(target))
    )
    pkg.save_lockfile(pkg.LockFile(packages=[pin]), str(tmp_path))
    with (
        patch("urllib.request.urlopen") as remote,
        patch("stdlib.pkg._get_git_commit", return_value=pin.commit),
        patch("stdlib.pkg.subprocess.run") as git,
    ):
        assert pkg.install_all(str(tmp_path)) == [pin]
        git.assert_not_called()
        remote.assert_not_called()
