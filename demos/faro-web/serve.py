"""Serve a loopback web workspace for a disposable or configured FTP server."""

import argparse
import contextlib
import json
import logging
import os
import secrets
import subprocess
import tempfile
import threading
import zipfile
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from connections import Profile, Profiles

HERE = Path(__file__).resolve().parent
LIMIT = 16 * 1024 * 1024


@contextlib.contextmanager
def connection(args):
    if args.ftp_host:
        if not os.getenv("FARO_WEB_FTP_USER") or "FARO_WEB_FTP_PASS" not in os.environ:
            raise SystemExit(
                "Set FARO_WEB_FTP_USER and FARO_WEB_FTP_PASS in the server environment."
            )
        yield {
            **os.environ,
            "FARO_WEB_FTP_HOST": args.ftp_host,
            "FARO_WEB_FTP_PORT": str(args.ftp_port),
            "FARO_WEB_FTP_MODE": args.protocol,
        }, {"fixture": False, "host": args.ftp_host, "protocol": args.protocol.upper()}
        return
    from pyftpdlib.authorizers import DummyAuthorizer
    from pyftpdlib.handlers import FTPHandler
    from pyftpdlib.log import config_logging
    from pyftpdlib.servers import FTPServer

    with tempfile.TemporaryDirectory(prefix="faro-web-") as root:
        data = Path(root)
        (data / "releases").mkdir()
        (data / "assets").mkdir()
        (data / "README.md").write_text(
            "# Faro FTP workspace\n\nFiles uploaded here live for this server session.\n",
            encoding="utf-8",
        )
        (data / "assets" / "palette.json").write_text(
            '{"graphite":"#111317","amber":"#f0a63c"}\n', encoding="utf-8"
        )
        with zipfile.ZipFile(data / "releases" / "sample.zip", "w") as z:
            z.writestr("release.txt", "Faro browser transfer sample\n")

        password = secrets.token_urlsafe(32)
        auth = DummyAuthorizer()
        auth.add_user("workspace", password, root, perm="elradfmw")

        class Fixture(FTPHandler):
            authorizer = auth

        config_logging(level=logging.WARNING)
        ftp = FTPServer(("127.0.0.1", 0), Fixture)
        thread = threading.Thread(target=ftp.serve_forever, kwargs={"timeout": 0.25}, daemon=True)
        thread.start()
        try:
            yield {
                **os.environ,
                "FARO_WEB_FTP_HOST": "127.0.0.1",
                "FARO_WEB_FTP_USER": "workspace",
                "FARO_WEB_FTP_PORT": str(ftp.socket.getsockname()[1]),
                "FARO_WEB_FTP_PASS": password,
                "FARO_WEB_FTP_MODE": "ftp",
            }, {"fixture": True, "host": "Local FTP server", "protocol": "FTP"}
        finally:
            ftp.close_all()
            thread.join(timeout=1)


def serve(args):
    worker_name = "faro-web-ftp" + (".exe" if os.name == "nt" else "")
    worker = next(
        (
            p / "debug" / worker_name
            for p in [HERE / "build/rust", HERE / "target"]
            if (p / "debug" / worker_name).is_file()
        ),
        None,
    )
    if not worker or not (HERE / "dist/index.html").is_file():
        raise SystemExit("Build the Rust worker and browser bundle first.")
    with connection(args) as (env, info), contextlib.closing(Profiles()) as profiles:
        default = Profile(env, info)

        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(HERE / "dist"), **kwargs)

            def end_headers(self):
                self.send_header("X-Content-Type-Options", "nosniff")
                if getattr(args, "vela_desk", False):
                    self.send_header(
                        "Content-Security-Policy", "frame-ancestors http://127.0.0.1:65441"
                    )
                else:
                    self.send_header("X-Frame-Options", "DENY")
                self.send_header("Cache-Control", "no-store")
                super().end_headers()

            def reply(self, status, body, kind="application/json"):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def failure(self, status, message):
                self.reply(status, json.dumps({"error": message}).encode())

            def allowed(self):
                host = f"127.0.0.1:{self.server.server_port}"
                return (
                    self.headers.get("Host") == host
                    and self.headers.get("Origin", f"http://{host}") == f"http://{host}"
                )

            def list_directory(self, path):
                self.send_error(HTTPStatus.NOT_FOUND)

            def do_GET(self):
                if not self.allowed():
                    return self.failure(403, "Use this workspace's loopback address")
                if urlsplit(self.path).path.startswith("/api/"):
                    return self.api()
                return super().do_GET()

            def do_POST(self):
                self.api()

            def connect_profile(self, cmd):
                if self.command != "POST":
                    return self.failure(405, "Use POST")
                if self.headers.get_content_type() != "application/json":
                    return self.failure(415, "Use a JSON connection form")
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 65536:
                    return self.failure(413, "Invalid connection form size")
                profile = Profile.from_form(self.rfile.read(length))
                result = subprocess.run(
                    [str(worker), "connect", profile.info["path"]],
                    env=profile.env,
                    input=b"",
                    capture_output=True,
                    timeout=40,
                )
                if result.returncode:
                    return self.failure(409, result.stderr.decode("utf-8", "replace").strip()[:400])
                checked = json.loads(result.stdout)
                if "hostKey" in checked:
                    return self.reply(428, json.dumps(checked).encode())
                profile.info["path"] = checked["path"]
                token = profiles.add(profile) if cmd == "connect" else ""
                self.reply(200, json.dumps({**profile.info, "id": token}).encode())

            def api(self):
                if not self.allowed() or self.headers.get("X-Faro-Web") != "1":
                    return self.failure(403, "Workspace origin required")
                url = urlsplit(self.path)
                cmd = url.path.removeprefix("/api/")
                if cmd in ("connect", "test"):
                    try:
                        return self.connect_profile(cmd)
                    except (ValueError, UnicodeError, TypeError):
                        return self.failure(400, "Check the connection fields, port and key file")
                    except subprocess.TimeoutExpired:
                        return self.failure(504, "Connection timed out")
                token = self.headers.get("X-Faro-Connection", "")
                if cmd == "disconnect" and self.command == "POST":
                    profiles.remove(token)
                    return self.reply(200, b"{}")
                profile = profiles.get(token) if token else default
                if profile is None:
                    return self.failure(
                        410, "This connection has expired. Open New connection to reconnect."
                    )
                if cmd == "session" and self.command == "GET":
                    return self.reply(200, json.dumps(profile.info).encode())
                if not url.path.startswith("/api/") or cmd not in (
                    "list",
                    "download",
                    "upload",
                    "mkdir",
                    "rename",
                    "remove",
                ):
                    return self.failure(404, "Unknown operation")
                if (cmd in ("list", "download")) != (self.command == "GET"):
                    return self.failure(405, "Incorrect request method")
                try:
                    q = parse_qs(url.query, max_num_fields=6)
                    args = [str(worker), cmd, q["path"][0]]
                    if cmd == "rename":
                        args.append(q["to"][0])
                    if cmd == "upload":
                        policy = q["policy"][0]
                        modified = int(q["modified"][0])
                        if (
                            policy not in {"0", "1", "2"}
                            or not 0 <= modified <= 8_640_000_000_000_000
                        ):
                            raise ValueError("Invalid upload metadata")
                        args.extend([policy, str(modified), secrets.token_hex(16)])
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= length <= (LIMIT if cmd == "upload" else 0):
                        return self.failure(413, "Maximum file size is 16 MiB")
                    payload = self.rfile.read(length)
                    if length != len(payload):
                        return self.failure(400, "Incomplete request body")
                    with profile.lock:
                        result = subprocess.run(
                            args, input=payload, capture_output=True, env=profile.env, timeout=40
                        )
                    if result.returncode:
                        return self.failure(
                            409, result.stderr.decode("utf-8", "replace").strip()[:400]
                        )
                    if cmd == "download":
                        return self.reply(200, result.stdout, "application/octet-stream")
                    self.reply(200, result.stdout or b"{}")
                except (ValueError, KeyError, IndexError, OverflowError) as error:
                    self.failure(400, f"Invalid request ({error})")
                except subprocess.TimeoutExpired:
                    self.failure(504, "FTP operation timed out")

        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as web:
            print(f"Faro web workspace at http://127.0.0.1:{web.server_port}/", flush=True)
            web.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=65431)
    parser.add_argument(
        "--vela-desk", action="store_true", help="Allow embedding in the local Vela demo"
    )
    parser.add_argument(
        "--ftp-host", help="Use this fixed upstream server instead of the disposable account"
    )
    parser.add_argument("--ftp-port", type=int, default=21)
    parser.add_argument(
        "--protocol", choices=["ftp", "ftps"], default="ftps", help="ftps uses explicit TLS"
    )
    with contextlib.suppress(KeyboardInterrupt):
        serve(parser.parse_args())
