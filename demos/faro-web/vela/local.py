"""Run the real Vela dashboard and PhotoCraft release on isolated local demo ports."""

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import threading
import time
import zipfile
import zlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode, urlsplit

HERE = Path(__file__).resolve().parent
DEMO = HERE.parent
BUILD = DEMO / "build/vela"
VELA = DEMO.parents[2] / "vela"
HUB = "http://127.0.0.1:65441"
RELEASE = "photocraft-web-0.23.1"
DIGEST = "3a498eb517bca6cec89f9c6b1fc6448269a05428c8a3a4637c16817da157f03c"


def sample():
    """A reproducible opaque sunset with horizon and mountains, suitable for a pixel check."""
    width, height = 320, 200
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            rgb = (50 + y // 2, 64 + y // 3, 128 + y // 4)
            if (x - 221) ** 2 + (y - 66) ** 2 < 29**2:
                rgb = (255, 212, 135)
            if y > 78 + abs(x % 152 - 76) // 2:
                rgb = (68, 74, 108)
            if y > 112 + abs((x + 63) % 172 - 86) // 3:
                rgb = (36, 65, 78)
            if y > 155:
                rgb = (37 + (height - y) // 3, 81 + (height - y) // 2, 99 + (height - y) // 2)
            raw.extend(rgb)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


class PhotoServer(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BUILD / RELEASE), **kwargs)

    def do_GET(self):
        if self.headers.get("Host") != "127.0.0.1:65443":
            return self.send_error(403)
        route = urlsplit(self.path).path
        if route in ("/", "/integration.js"):
            file = HERE / ("editor.html" if route == "/" else "editor.js")
            data = file.read_bytes()
            self.send_response(200)
            self.send_header(
                "Content-Type", "text/html; charset=utf-8" if route == "/" else "text/javascript"
            )
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif route.startswith("/editor/"):
            self.path = self.path[len("/editor") :]
            super().do_GET()
        else:
            self.send_error(404)

    def end_headers(self):
        self.send_header("Content-Security-Policy", "frame-ancestors 'self' " + HUB)
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404)

    def log_message(self, *args):
        pass


def seed():
    import httpx

    with httpx.Client(timeout=15, trust_env=False) as client:
        for _ in range(150):
            try:
                first = client.get(HUB + "/api/session", headers={"X-Vela-Bootstrap": "1"})
                source = client.get(
                    "http://127.0.0.1:65442/api/session", headers={"X-Faro-Web": "1"}
                ).json()
                assert source["fixture"], "Expected the isolated FTP fixture"
                break
            except httpx.ConnectError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Demo listeners failed to start")
        first.raise_for_status()
        token = {"Authorization": "Bearer " + first.json()["token"]}

        def api(method, path, **kwargs):
            res = client.request(method, HUB + "/api/" + path, headers=token, **kwargs)
            if res.is_error:
                raise RuntimeError(f"{method} {path}: {res.status_code} {res.text[:240]}")
            return res.json()

        desk = api("GET", "desktops")["defaultId"]
        views = []
        for app_id in ("faro", "photocraft"):
            if not api("GET", "apps/" + app_id)["installed"]:
                api("POST", f"apps/{app_id}/install")
            api("POST", f"apps/{app_id}/launch")
            views.append(
                api("POST", f"desktops/{desk}/views", json={"kind": "app", "appId": app_id})["id"]
            )
        layout = api("GET", f"desktops/{desk}/layout")
        api(
            "PUT",
            f"desktops/{desk}/layout",
            json={
                "revision": layout["revision"],
                "arrangement": "split",
                "primaryView": views[0],
                "secondaryView": views[1],
                "dividerRatio": 0.40,
            },
        )
        params = urlencode({"path": "/Sierra.png", "modified": "1", "policy": "0"})
        res = client.post(
            "http://127.0.0.1:65442/api/upload?" + params,
            content=sample(),
            headers={"X-Faro-Web": "1"},
        )
        res.raise_for_status()
        print("Vela desk ready at " + HUB + "/desktops/" + desk, flush=True)


def prepare_editor():
    package = BUILD / (RELEASE + ".zip")
    if hashlib.sha256(package.read_bytes()).hexdigest() != DIGEST:
        raise RuntimeError("PhotoCraft archive failed verification")
    with zipfile.ZipFile(package) as archive:
        archive.extractall(BUILD)
    # 0.23.1 ships eframe's text helper at the root; its child ES module imports ./snippets.
    release = BUILD / RELEASE
    shutil.copytree(release / "snippets", release / "app/snippets", dirs_exist_ok=True)


def main():
    import uvicorn

    prepare_editor()
    if not (BUILD / "desk/index.html").is_file():
        raise RuntimeError("Build the Vela dashboard first")
    apps = BUILD / "sources"
    for app_id, name, port in [("faro", "Faro", 65442), ("photocraft", "PhotoCraft", 65443)]:
        directory = apps / app_id
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "app.json").write_text(
            json.dumps(
                {
                    "id": app_id,
                    "name": name,
                    "version": "1.0.0",
                    "description": name + " local workspace",
                    "category": "Desktop",
                    "author": "Local demo",
                    "platforms": {"web": {"entry": "index.html"}},
                }
            )
        )
        (directory / "index.html").write_text(
            f"<!doctype html><title>{name}</title>"
            f'<script>location.replace("http://127.0.0.1:{port}/")</script>'
        )
    os.environ["VELA_DATA_DIR"] = str(BUILD / "data")
    os.environ["VELA_PORT"] = "65441"
    sys.path.insert(0, str(VELA))
    from vela.api import create_app
    from vela.config import Config

    config = Config(BUILD / "data", apps, BUILD / "desk", app_gateway_port=65441)
    config.ensure_dirs()
    app = create_app(config)
    python = os.environ.get("FARO_PYTHON") or str(
        DEMO.parents[2] / "Faro/src-tauri/target/s3-lab-venv/Scripts/python.exe"
    )
    with ThreadingHTTPServer(("127.0.0.1", 65443), PhotoServer) as photo:
        faro = subprocess.Popen([python, str(DEMO / "serve.py"), "--port", "65442", "--vela-desk"])
        try:
            threading.Thread(target=photo.serve_forever, daemon=True).start()
            threading.Thread(target=seed, daemon=True).start()
            uvicorn.run(app, host="127.0.0.1", port=65441, access_log=False, log_level="warning")
        finally:
            faro.terminate()
            faro.wait()
            photo.shutdown()


if __name__ == "__main__":
    main()
