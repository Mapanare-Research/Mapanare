"""Opt-in incremental LLVM emission for standalone Mapanare sources.

    python scripts/incremental_llvm.py app.mn -O0 -o app.ll
    python scripts/incremental_llvm.py app.mn -O0 -o app.ll --mnc mapanare/self/mnc-stage1

Reuse the whole module when inputs match. Imported and package-managed
sources go through normal compilation every time. Plain C function
declarations are safe because linking is outside this tool.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = b"mapanare-llvm-v1"
MAX_ENTRY = 32 * 1024 * 1024


def _private(path: Path, directory: bool) -> bool:
    info = path.lstat()
    check = stat.S_ISDIR if directory else stat.S_ISREG
    return check(info.st_mode) and (
        sys.platform == "win32" or (info.st_uid == os.getuid() and not info.st_mode & 0o077)
    )


def _replace(path: Path, data: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def _identity(path: Path) -> tuple[object, ...]:
    # Avoid rereading a 100+ MB native executable on every invocation.
    # On POSIX replacing the file changes its inode, and editing it changes
    # ctime even if mtime and length are restored.
    info = path.stat()
    return (
        str(path),
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
        hashlib.sha256(path.read_bytes()).digest() if os.name == "nt" else None,
    )


def _entry(args: argparse.Namespace, env: dict[str, str]) -> Path | None:
    try:
        source = args.source.resolve()
        data = source.read_bytes()
        # Both spellings are keywords. A false positive in a comment or
        # string is harmless and preferable to caching an untracked import.
        if re.search(rb"\b(import|usa)\b", data):
            return None
        parents = set(source.parents).union(args.source.absolute().parents)
        if any((p / "mapanare.toml").exists() for p in parents):
            return None

        folder = args.cache_dir or Path.home() / ".mapanare" / "llvm-v1"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not _private(folder, directory=True):
            return None

        key = hashlib.sha256(SCHEMA)
        key.update(hashlib.sha256(data).digest())
        relevant = {
            k: v
            for k, v in env.items()
            if k.startswith(("MAPANARE_", "MNC_", "LLVM_", "PYTHON", "LD_", "DYLD_"))
            or k in ("PATH", "HOME", "LANG", "LC_ALL")
        }
        identity = (
            str(Path.cwd()),
            str(args.source),
            str(source),
            args.opt,
            args.target,
            sys.platform,
            (os.uname().machine if hasattr(os, "uname") else env.get("PROCESSOR_ARCHITECTURE")),
            sorted(relevant.items()),
        )
        key.update(repr(identity).encode())
        if args.mnc:
            key.update(repr(_identity(args.mnc)).encode())
        else:
            spec = importlib.util.find_spec("lark")
            if spec is None or spec.origin is None:
                return None
            key.update(repr((sys.version, _identity(Path(sys.executable)))).encode())
            key.update((ROOT / "VERSION").read_bytes())
            for package in (ROOT / "mapanare", Path(spec.origin).parent):
                for file in sorted(package.rglob("*")):
                    if file.suffix in (".py", ".lark"):
                        key.update(repr(_identity(file)).encode())
        return folder / (key.hexdigest() + ".ir")
    except (OSError, RuntimeError):
        return None


def _read(path: Path) -> tuple[bytes, bytes] | None:
    try:
        if not _private(path, directory=False) or path.stat().st_size > MAX_ENTRY:
            return None
        data = path.read_bytes()
        digest, payload = data[:32], data[32:]
        if digest != hashlib.sha256(path.stem.encode() + payload).digest():
            return None
        size = int.from_bytes(payload[:8], "big")
        if len(payload) <= 8 + size:
            return None
        return payload[8 : 8 + size], payload[8 + size :]
    except OSError:
        return None


def incremental_llvm(args: argparse.Namespace) -> int:
    env = os.environ.copy()
    if not args.mnc:
        env["MAPANARE_FORCE_PYTHON"] = "1"
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(ROOT), env.get("PYTHONPATH"))))
    entry = _entry(args, env)
    cached = _read(entry) if entry else None
    if cached:
        warnings, ir = cached
        print("incremental: hit", file=sys.stderr)
    else:
        print("incremental: miss" if entry else "incremental: bypass", file=sys.stderr)
        flags = ["emit-llvm", str(args.source)]
        if args.mnc:
            # Native emit-llvm has no optimization level, and may reject one.
            result = subprocess.run([args.mnc, *flags], capture_output=True, env=env)
            ir = result.stdout
        else:
            flags.append(f"-O{args.opt}")
            if args.target:
                flags.extend(["--target", args.target])
            with tempfile.TemporaryDirectory() as temp:
                output = Path(temp) / "module.ll"
                result = subprocess.run(
                    [sys.executable, "-P", "-m", "mapanare", *flags, "-o", output],
                    capture_output=True,
                    env=env,
                )
                ir = output.read_bytes() if result.returncode == 0 else b""
        warnings = result.stderr
        if result.returncode or not ir:
            sys.stderr.buffer.write(warnings)
            return result.returncode or 1
        if entry and len(ir) + len(warnings) + 40 <= MAX_ENTRY and entry == _entry(args, env):
            payload = len(warnings).to_bytes(8, "big") + warnings + ir
            digest = hashlib.sha256(entry.stem.encode() + payload).digest()
            try:
                _replace(entry, digest + payload)
            except OSError:
                pass
    sys.stderr.buffer.write(warnings)
    _replace(args.output, ir)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--mnc", type=Path, help="Self-hosted executable (default is bootstrap)")
    parser.add_argument("--target", help="Bootstrap target triple")
    parser.add_argument(
        "-O",
        dest="opt",
        choices=("0", "1", "2", "3"),
        default="2",
        help="Bootstrap optimization level. Native emit-llvm uses its default MIR settings.",
    )
    options = parser.parse_args()
    if options.mnc:
        if options.target:
            parser.error("native emit-llvm uses the host target")
        options.mnc = options.mnc.resolve()
    if options.source.suffix != ".mn" or options.output.suffix != ".ll":
        parser.error("expected a .mn input and a .ll output")
    try:
        if options.output.resolve() == options.source.resolve():
            parser.error("refusing to overwrite input")
        sys.exit(incremental_llvm(options))
    except OSError as exc:
        parser.exit(1, f"incremental: {exc}\n")
