"""Single-process WSGI entry point for the public HTTPS gateway."""

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

from connections import Profile
from flask import Flask, abort, jsonify, make_response, request, send_from_directory
from werkzeug.exceptions import HTTPException

HERE = Path(__file__).resolve().parent
LIMIT = 16 * 1024 * 1024
COOKIE = "__Host-faro-visitor"


def public_ip(value):
    ip = ipaddress.ip_address(value)
    if ip.version == 4 and (
        ip in ipaddress.ip_network("192.88.99.0/24") or value == "168.63.129.16"
    ):
        return False
    if ip.version == 6:
        if "%" in value or ip not in ipaddress.ip_network("2000::/3") or ip.sixtofour or ip.teredo:
            return False
    return ip.is_global and not (
        ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local
    )


def pin_destination(profile):
    host = profile.env["FARO_WEB_FTP_HOST"]
    port = int(profile.env["FARO_WEB_FTP_PORT"])
    allowed = {22, 2222} if profile.info["protocol"] == "SFTP" else {21, 2121}
    if port not in allowed:
        abort(
            400, "Hosted SFTP accepts ports 22 and 2222. FTP and explicit FTPS accept 21 and 2121."
        )
    try:
        answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        abort(400, "Could not resolve the server hostname.")
    addresses = [row[4][0] for row in answers]
    if not addresses or not all(public_ip(addr) for addr in addresses):
        abort(400, "The hosted gateway requires a publicly routable server address.")
    # Prefer IPv4 on providers that do not route outbound IPv6.
    pin = next((ip for ip in addresses if ":" not in ip), addresses[0])
    profile.env["FARO_WEB_DIAL_IP"] = pin
    return pin


class GuestSessions:
    def __init__(self):
        self.key = secrets.token_bytes(32)
        self.items = {}
        self.counts = OrderedDict()
        self.lock = threading.Lock()
        threading.Thread(target=self.reap, daemon=True).start()

    def visitor(self, issue=False):
        raw = request.cookies.get(COOKIE, "")
        nonce, _, signature = raw.partition(".")

        def sign(value):
            return hmac.new(self.key, value.encode(), hashlib.sha256).hexdigest()

        if (
            len(nonce) == 32
            and nonce.isascii()
            and signature.isascii()
            and hmac.compare_digest(sign(nonce), signature)
        ):
            return raw
        if not issue:
            abort(403, "Open the Faro workspace to start a session.")
        nonce = secrets.token_hex(16)
        return nonce + "." + sign(nonce)

    def reap(self):
        while True:
            time.sleep(30)
            with self.lock:
                now = time.monotonic()
                self.items = {k: v for k, v in self.items.items() if now - v[1].touched < 3600}

    def save(self, owner, profile):
        with self.lock:
            if (
                len(self.items) >= 256
                or sum(entry[0] == owner for entry in self.items.values()) >= 4
            ):
                abort(
                    429,
                    "Session capacity reached. Disconnect an unused connection or try again later.",
                )
            token = secrets.token_urlsafe(32)
            self.items[token] = (owner, profile)
            return token

    def find(self, owner, token, remove=False):
        with self.lock:
            entry = self.items.get(token)
            if not entry or entry[0] != owner or time.monotonic() - entry[1].touched >= 3600:
                abort(410, "Connection expired. Open New connection to reconnect.")
            if remove:
                self.items.pop(token)
            entry[1].touched = time.monotonic()
            return entry[1]

    def limit(self, key, maximum, period=60):
        with self.lock:
            now = time.monotonic()
            until, count = self.counts.get(key, (0, 0))
            if now >= until:
                until, count = now + period, 0
            if count >= maximum:
                abort(429, "Too many requests. Try again later.")
            self.counts[key] = (until, count + 1)
            self.counts.move_to_end(key)
            if len(self.counts) > 4096:
                self.counts.popitem(last=False)


def execute(profile, args, data=b""):
    # Only protocol configuration enters a worker which handles visitor data.
    env = {k: v for k, v in profile.env.items() if k.startswith("FARO_WEB_")}
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            result = subprocess.run(
                [sys.executable, str(HERE / "worker_limit.py"), *args],
                input=data,
                stdout=out,
                stderr=err,
                env=env,
                timeout=40,
            )
        except subprocess.TimeoutExpired:
            abort(504, "The remote server timed out.")
        if result.returncode:
            err.seek(0)
            abort(409, err.read(400).decode("utf-8", "replace") or "Remote operation failed.")
        limit = LIMIT if args[0] == "download" else 2 * 1024 * 1024
        if out.tell() > limit:
            abort(413, "Server response exceeds the hosted transfer limit.")
        out.seek(0)
        return out.read()


def create_app():
    origin = os.environ["FARO_PUBLIC_ORIGIN"].rstrip("/")
    public = urlsplit(origin)
    if (
        public.scheme != "https"
        or not public.hostname
        or public.username
        or public.password
        or public.path
        or public.query
        or public.fragment
    ):
        raise ValueError("FARO_PUBLIC_ORIGIN must be the full HTTPS origin.")
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = LIMIT
    sessions = GuestSessions()
    slots = threading.BoundedSemaphore(4)
    idle = {"hosted": True, "fixture": False, "host": "", "protocol": ""}

    @app.before_request
    def check_origin():
        if request.path == "/healthz":
            return None
        if not request.is_secure or request.host.lower() != public.netloc.lower():
            abort(403)
        if request.path.startswith("/api/"):
            if request.headers.get("X-Faro-Web") != "1":
                abort(403)
            sent = request.headers.get("Origin")
            if (request.method == "POST" or sent is not None) and sent != origin:
                abort(403)

    @app.after_request
    def security_headers(response):
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY",
                "Strict-Transport-Security": "max-age=31536000",
                "Content-Security-Policy": (
                    "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; "
                    "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                    "font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
                    "base-uri 'none'; form-action 'self'; object-src 'none'"
                ),
            }
        )
        return response

    @app.errorhandler(HTTPException)
    def problem(error):
        return jsonify(error=error.description), error.code

    @app.get("/healthz")
    def health():
        return "ok"

    @app.get("/")
    def index():
        return send_from_directory(HERE / "dist", "index.html")

    @app.get("/policy.wasm")
    def wasm():
        return send_from_directory(HERE / "dist", "policy.wasm", mimetype="application/wasm")

    @app.get("/assets/<path:name>")
    def asset(name):
        return send_from_directory(HERE / "dist/assets", name)

    @app.get("/api/session")
    def session():
        token = request.headers.get("X-Faro-Connection")
        owner = sessions.visitor(issue=not token)
        response = make_response(jsonify(sessions.find(owner, token).info if token else idle))
        if request.cookies.get(COOKIE) != owner:
            response.set_cookie(
                COOKIE, owner, secure=True, httponly=True, samesite="Strict", path="/"
            )
        return response

    @app.route("/api/<op>", methods=["GET", "POST"])
    def operation(op):
        reads = {"list", "download"}
        if op not in reads | {
            "connect",
            "test",
            "disconnect",
            "upload",
            "rename",
            "remove",
            "mkdir",
        }:
            abort(404)
        if (op in reads) != (request.method == "GET"):
            abort(405)
        owner = sessions.visitor()
        token = request.headers.get("X-Faro-Connection", "")
        if op == "disconnect":
            sessions.find(owner, token, remove=True)
            return jsonify({})
        sessions.limit(("visitor", owner), 120)
        if not slots.acquire(blocking=False):
            abort(429, "The gateway is busy. Retry shortly.")
        try:
            if op in {"connect", "test"}:
                if (
                    request.mimetype != "application/json"
                    or not 0 < (request.content_length or 0) <= 65536
                ):
                    abort(400, "Expected a JSON connection form up to 64 KiB.")
                # The bundled edge overwrites this header from the TCP peer address.
                peer = request.headers.get("X-Faro-Client-IP", request.remote_addr)
                sessions.limit(("attempts", peer), 20, 300)
                sessions.limit(("all-attempts",), 90)
                try:
                    profile = Profile.from_form(request.get_data())
                except (ValueError, TypeError, UnicodeError):
                    abort(400, "Check the connection fields and credentials.")
                target = pin_destination(profile)
                sessions.limit(("destination", target), 24, 300)
                checked = json.loads(execute(profile, ["connect", profile.info["path"]]))
                if "hostKey" in checked:
                    return jsonify(checked), 428
                profile.info.update(hosted=True, path=checked["path"])
                return jsonify(
                    **profile.info, id=sessions.save(owner, profile) if op == "connect" else ""
                )
            profile = sessions.find(owner, token)
            remote = request.args.get("path", "")
            if not remote or len(remote) > 4096:
                abort(400, "Invalid remote path.")
            args = [op, remote]
            if op == "rename":
                args.append(request.args.get("to", ""))
            if op == "upload":
                policy = request.args.get("policy")
                stamp = request.args.get("modified", "")
                if (
                    policy not in {"0", "1", "2"}
                    or not stamp.isascii()
                    or not stamp.isdecimal()
                    or len(stamp) > 16
                    or int(stamp) > 8640000000000000
                ):
                    abort(400, "Invalid transfer policy or timestamp.")
                args.extend([policy, stamp, secrets.token_hex(16)])
            elif request.content_length or request.environ.get("HTTP_TRANSFER_ENCODING"):
                abort(400, "Unexpected request body.")
            data = request.get_data() if op == "upload" else b""
            if not profile.lock.acquire(timeout=3):
                abort(429, "Another transfer is in progress.")
            try:
                out = execute(profile, args, data)
            finally:
                profile.lock.release()
            return app.response_class(
                out if op == "download" else out or b"{}",
                mimetype="application/octet-stream" if op == "download" else "application/json",
            )
        finally:
            slots.release()

    return app
