"""Offline integration test on an isolated Docker network with the release gateway."""

import asyncio
import datetime
import hashlib
import http.client
import http.cookiejar
import ipaddress
import json
import logging
import os
import secrets
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import asyncssh
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from hosted import public_ip
from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.handlers import FTPHandler
from pyftpdlib.log import config_logging
from pyftpdlib.servers import FTPServer

ORIGIN = "https://localhost:8443"


def certificate(root):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False)
        .sign(key, hashes.SHA256())
    )
    (root / "cert").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (root / "key").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return ssl.create_default_context(cafile=str(root / "cert"))


class Browser:
    def __init__(self, tls):
        self.cookies = http.cookiejar.CookieJar()
        self.client = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=tls),
            urllib.request.HTTPCookieProcessor(self.cookies),
        )

    def fetch(self, path, data=None, token="", expected=200, origin=ORIGIN):
        headers = {"X-Faro-Web": "1", "X-Faro-Connection": token, "Origin": origin}
        if isinstance(data, dict):
            data = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(ORIGIN + path, data, headers)
        try:
            response = self.client.open(req, timeout=45)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            body = response.read()
            assert response.status == expected, (path, response.status, body[:160])
            return (
                json.loads(body)
                if response.headers.get_content_type() == "application/json"
                else body
            )


def roundtrip(root, address, password, tls, pin):
    a, b = Browser(tls), Browser(tls)
    for _ in range(60):
        try:
            assert a.fetch("/healthz") == b"ok"
            break
        except (urllib.error.URLError, http.client.RemoteDisconnected):
            time.sleep(0.15)
    assert b'<div id="root">' in a.fetch("/")
    assert a.fetch("/policy.wasm").startswith(b"\x00asm")
    idle = a.fetch("/api/session")
    assert idle["hosted"] and not idle["fixture"] and not idle["host"]
    assert b.fetch("/api/session") == idle
    assert next(iter(a.cookies)).secure
    data = bytes(range(256)) * 256 + b"\x00\r\n\xff"
    for protocol, port in (("ftp", 2121), ("sftp", 2222)):
        form = dict(
            protocol=protocol, host=address, port=port, username="fixture", password=password
        )
        a.fetch("/api/connect", form, expected=403, origin="https://other.invalid")
        a.fetch("/api/connect", {**form, "host": "127.0.0.1"}, expected=400)
        a.fetch("/api/connect", {**form, "port": 8080}, expected=400)
        if protocol == "sftp":
            challenge = a.fetch("/api/connect", form, expected=428)
            assert challenge["hostKey"] == pin
            form["hostKey"] = pin
        connection = a.fetch("/api/connect", form)
        token = connection["id"]
        assert token and connection["hosted"]
        b.fetch("/api/list?path=/", token=token, expected=410)
        b.fetch("/api/disconnect", b"", token, expected=410)
        a.fetch("/api/upload?path=/test.bin&policy=0&modified=1000", data, token)
        assert any(
            row["name"] == "test.bin" for row in a.fetch("/api/list?path=/", token=token)["entries"]
        )
        assert a.fetch("/api/download?path=/test.bin", token=token) == data
        assert (root / protocol / "test.bin").read_bytes() == data
        a.fetch("/api/disconnect", b"", token)
        a.fetch("/api/list?path=/", token=token, expected=410)
        print(
            protocol.upper(), len(data), "bytes matched SHA-256", hashlib.sha256(data).hexdigest()
        )


async def main():
    address = socket.gethostbyname(socket.gethostname())
    assert ipaddress.ip_address(address) in ipaddress.ip_network(
        "11.253.251.0/28"
    ), "Use the isolated test network"
    assert public_ip(address)
    assert not any(
        public_ip(ip)
        for ip in (
            "::1",
            "127.0.0.1",
            "10.0.0.1",
            "169.254.169.254",
            "ff02::1",
            "::ffff:192.168.1.1",
            "2002:c000:201::",
            "192.88.99.1",
            "168.63.129.16",
            "100.64.0.1",
        )
    )
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for folder in ("ftp", "sftp"):
            (root / folder).mkdir()
        tls = certificate(root)
        password = secrets.token_hex(16)
        users = DummyAuthorizer()
        users.add_user("fixture", password, str(root / "ftp"), perm="elradfmw")

        class FTP(FTPHandler):
            authorizer = users

        class SSH(asyncssh.SSHServer):
            def begin_auth(self, username):
                return True

            def password_auth_supported(self):
                return True

            def validate_password(self, username, value):
                return username == "fixture" and value == password

        key = asyncssh.generate_private_key("ssh-ed25519")
        config_logging(level=logging.ERROR)
        with FTPServer((address, 2121), FTP) as ftp:
            threading.Thread(target=ftp.serve_forever, kwargs={"timeout": 0.1}, daemon=True).start()
            async with await asyncssh.create_server(
                SSH,
                address,
                2222,
                server_host_keys=[key],
                sftp_factory=lambda channel: asyncssh.SFTPServer(
                    channel, chroot=os.fsencode(root / "sftp")
                ),
            ):
                web = subprocess.Popen(
                    [
                        "gunicorn",
                        "--bind",
                        "127.0.0.1:8443",
                        "--threads",
                        "8",
                        "--certfile",
                        str(root / "cert"),
                        "--keyfile",
                        str(root / "key"),
                        "hosted:create_app()",
                    ],
                    env={**os.environ, "FARO_PUBLIC_ORIGIN": ORIGIN},
                )
                try:
                    await asyncio.to_thread(
                        roundtrip, root, address, password, tls, key.get_fingerprint()
                    )
                finally:
                    web.terminate()
                    web.wait(timeout=10)


if __name__ == "__main__":
    asyncio.run(main())
