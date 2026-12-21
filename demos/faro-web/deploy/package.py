"""Package the built web UI and the source inputs needed to build the Linux gateway."""

import re
import tarfile
from pathlib import Path

DEPLOY = Path(__file__).resolve().parent
DEMO = DEPLOY.parent
MAPANARE = DEMO.parents[1]
FARO = MAPANARE.parent / "Faro"
ARCHIVE = DEMO / "build" / "faro-hosted.tar.gz"


def inputs():
    for name in ("Dockerfile", "compose.yaml", "Caddyfile", "DEPLOY.md"):
        yield DEPLOY / name, name
    for name in ("hosted.py", "worker_limit.py", "connections.py"):
        yield DEMO / name, "gateway/" + name
    for name in ("Cargo.toml", "Cargo.lock", "build.rs", "src/main.rs", "src/sftp.rs"):
        yield DEMO / name, "native/" + name
    for name in ("src/remotefs/mod.rs", "src/remotefs/ftp.rs", "src/copyto.rs"):
        yield FARO / "src-tauri" / name, "Faro/src-tauri/" + name
    vendor = FARO / "src-tauri/vendor/suppaftp"
    for file in [vendor / name for name in ("Cargo.toml", "README.md", "FARO_PATCH.md")] + sorted(
        vendor.rglob("*.rs")
    ):
        yield file, "Faro/" + file.relative_to(FARO).as_posix()
    yield FARO / "LICENSE", "licenses/Faro.txt"
    yield FARO / "THIRD_PARTY_LICENSES.md", "licenses/Faro-third-party.md"
    yield MAPANARE / "LICENSE", "licenses/Mapanare.txt"
    dist = DEMO / "dist"
    for name in ("index.html", "policy.wasm"):
        yield dist / name, "dist/" + name
    assets = sorted((dist / "assets").iterdir())
    if not any(f.suffix == ".js" for f in assets):
        raise ValueError("Build the Faro web frontend before packaging")
    for file in assets:
        if not re.fullmatch(r"[\w.-]+-[\w-]+\.(?:js|css|png|woff2?)", file.name):
            raise ValueError("Unexpected file in dist/assets: " + file.name)
        yield file, "dist/assets/" + file.name


if __name__ == "__main__":
    ARCHIVE.parent.mkdir(exist_ok=True)
    with tarfile.open(ARCHIVE.with_suffix(".tmp"), "w:gz") as archive:
        for source, name in inputs():
            if not source.is_file() or source.is_symlink():
                raise ValueError(f"Expected regular input file {source}")
            archive.add(source, arcname=name, recursive=False)
    ARCHIVE.with_suffix(".tmp").replace(ARCHIVE)
    print(ARCHIVE)
