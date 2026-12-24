"""Identify the Mapanare checkouts that a paired benchmark compares.

Two builds under comparison often carry the same VERSION. Name them by role,
keep their homes, caches, executables and digests apart by that name, and
record what each one actually is.
"""

import functools
import hashlib
import json
import os
import site
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

LABELS = ("baseline", "candidate")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources_sha(tree: Path) -> str:
    """Hash the Python compiler, which has no single executable to identify."""
    digest = hashlib.sha256()
    for path in sorted((tree / "mapanare").glob("*")):
        if path.suffix in (".py", ".lark"):
            digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


@dataclass(frozen=True)
class Tree:
    label: str
    path: Path
    version: str

    @property
    def mnc(self) -> Path:
        return self.path / "mapanare/self/mnc-stage1"

    @property
    def runtime(self) -> Path:
        return self.path / "runtime/native/libmapanare_rt.a"

    def env(self, home: Path) -> dict[str, str]:
        """Import this tree's compiler and keep its grammar cache to itself."""
        env = dict(
            os.environ,
            HOME=str(home),
            # Python finds packages installed with pip --user through HOME.
            PYTHONUSERBASE=site.getuserbase(),
            PYTHONPATH=str(self.path),
            MAPANARE_FORCE_PYTHON="1",
            MAPANARE_RELEASE="1",
        )
        env.pop("MAPANARE_NO_PARSER_CACHE", None)
        return env

    def identity(self) -> dict[str, object]:
        def git(*options: str) -> str | None:
            command = ["git", "-C", str(self.path), *options]
            result = subprocess.run(command, capture_output=True, text=True)
            return result.stdout.strip() if result.returncode == 0 else None

        record: dict[str, object] = {
            "path": str(self.path),
            "version": self.version,
            "commit": git("rev-parse", "HEAD"),
            "modified_files": len((git("status", "--porcelain") or "").splitlines()),
            "bootstrap_sources_sha256": sources_sha(self.path),
        }
        for name, path in (("native_sha256", self.mnc), ("runtime_sha256", self.runtime)):
            record[name] = sha(path) if path.is_file() else None
        return record


def load_pair(baseline: Path, candidate: Path, native: bool = True) -> list[Tree]:
    """Return both trees. Equal versions are fine, but one tree twice is a mistake."""
    if baseline.resolve() == candidate.resolve():
        raise ValueError(f"Baseline and candidate are the same checkout: {baseline}")
    trees = []
    for label, path in zip(LABELS, (baseline, candidate)):
        tree = Tree(label, path.resolve(), (path / "VERSION").read_text().strip())
        if native:
            reported = subprocess.check_output([tree.mnc, "--version"], text=True)
            if tree.version not in reported:
                raise ValueError(f"{tree.mnc} reports {reported.strip()!r}, not {tree.version}")
        trees.append(tree)
    return trees


@functools.cache
def native_mir_flags(mnc: Path, source: Path, requested: str) -> tuple[str, ...]:
    """Return the emit-llvm flags for a native MIR setting, or refuse.

    ``default`` passes nothing. The native compiler has no documented level
    for emitted MIR: some releases reject -O and others accept and ignore it.
    Any other request must be accepted and must change the emitted module.
    """
    if requested == "default":
        return ()

    def emit(*flags: str) -> bytes:
        command = [str(mnc), "emit-llvm", str(source), *flags]
        result = subprocess.run(command, capture_output=True, timeout=120)
        if result.returncode or not result.stdout:
            detail = result.stderr.decode(errors="replace").strip()[:300]
            raise RuntimeError(f"{mnc} rejects {' '.join(flags) or 'emit-llvm'}: {detail}")
        return result.stdout

    if emit("-O0") == emit("-O3"):
        raise RuntimeError(
            f"{mnc} accepts -O{requested} and ignores it. Use the default native MIR setting."
        )
    return (f"-O{requested}",)


def write_metadata(out: Path, **settings: object) -> None:
    """Record what was measured beside the raw rows. Never replace a record."""
    settings["python"] = sys.version.split()[0]
    settings["affinity"] = sorted(os.sched_getaffinity(0))
    with out.with_suffix(".json").open("x") as stream:
        json.dump(settings, stream, indent=2, default=str)
        stream.write("\n")
