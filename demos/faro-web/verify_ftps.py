"""Exercise the configured-server path using a private CA and mandatory FTPS."""

import contextlib
import datetime
import ipaddress
import json
import logging
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.handlers import TLS_FTPHandler
from pyftpdlib.log import config_logging
from pyftpdlib.servers import FTPServer

HERE = Path(__file__).resolve().parent


def certs(root):
    now = datetime.datetime.now(datetime.timezone.utc)

    def build(name, issuer, key):
        return (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(hours=1))
            .not_valid_after(now + datetime.timedelta(days=1))
        )

    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Faro test CA")])
    ca = (
        build(ca_name, ca_name, ca_key)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
        .sign(ca_key, hashes.SHA256())
    )
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    leaf = (
        build(name, ca_name, key)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            False,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
        .sign(ca_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    (root / "ca.pem").write_bytes(ca.public_bytes(pem))
    (root / "server.pem").write_bytes(
        key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        + leaf.public_bytes(pem)
    )


@contextlib.contextmanager
def gateway(port, env):
    child = subprocess.Popen(
        [
            sys.executable,
            str(HERE / "serve.py"),
            "--port",
            "0",
            "--ftp-host",
            "localhost",
            "--ftp-port",
            str(port),
        ],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        yield child.stdout.readline().strip().split()[-1]
    finally:
        child.terminate()
        child.wait(timeout=15)


def call(base, endpoint, data=None):
    req = urllib.request.Request(base + endpoint, data=data, headers={"X-Faro-Web": "1"})
    with urllib.request.urlopen(req, timeout=45) as res:
        return res.read()


def verify():
    config_logging(level=logging.ERROR)
    with tempfile.TemporaryDirectory(prefix="faro-ftps-check-") as temp:
        root = Path(temp)
        files = root / "files"
        files.mkdir()
        certs(root)
        password = secrets.token_urlsafe()
        auth = DummyAuthorizer()
        auth.add_user("ftps-check", password, str(files), perm="elradfmw")

        class Handler(TLS_FTPHandler):
            certfile = str(root / "server.pem")
            tls_control_required = True
            tls_data_required = True
            authorizer = auth

        with FTPServer(("127.0.0.1", 0), Handler) as upstream:
            port = upstream.socket.getsockname()[1]
            threading.Thread(
                target=upstream.serve_forever, kwargs={"timeout": 0.25}, daemon=True
            ).start()
            env = {**os.environ, "FARO_WEB_FTP_USER": "ftps-check", "FARO_WEB_FTP_PASS": password}
            env.pop("FARO_WEB_FTP_CA_PEM", None)
            with gateway(port, env) as base:
                try:
                    call(base, "api/list?path=/")
                except urllib.error.HTTPError as error:
                    reason = error.read()
                    assert error.code == 409 and b"UnknownIssuer" in reason, reason
                else:
                    raise AssertionError("Accepted an untrusted FTPS certificate")
            env["FARO_WEB_FTP_CA_PEM"] = str(root / "ca.pem")
            with gateway(port, env) as base:
                assert json.loads(call(base, "api/session")) == {
                    "fixture": False,
                    "host": "localhost",
                    "protocol": "FTPS",
                }
                payload = bytes(range(256)) * 257
                assert json.loads(
                    call(base, "api/upload?path=/test.bin&policy=0&modified=0", payload)
                )["bytes"] == len(payload)
                assert (files / "test.bin").read_bytes() == payload
                assert call(base, "api/download?path=/test.bin") == payload
            print(
                f"FTPS verified. Untrusted certificate rejected. {len(payload)} bytes matched "
                "on disk and after download."
            )


if __name__ == "__main__":
    verify()
