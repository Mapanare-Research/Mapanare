"""Run the New Connection browser test with isolated FTP and SSH servers."""

import asyncio
import hashlib
import logging
import os
import secrets
import tempfile
import threading
from pathlib import Path

import asyncssh
from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.handlers import FTPHandler
from pyftpdlib.log import config_logging
from pyftpdlib.servers import FTPServer

HERE = Path(__file__).resolve().parent


async def verify():
    with tempfile.TemporaryDirectory(prefix="faro-new-connection-") as tmp:
        root = Path(tmp)
        for folder in ["ftp", "sftp", "downloads"]:
            (root / folder).mkdir()
        user, password = "browser-test", secrets.token_hex(12)
        client_key = asyncssh.generate_private_key("ssh-ed25519")
        phrase = secrets.token_hex(12)
        (root / "client.key").write_bytes(client_key.export_private_key("openssh", phrase))
        host_key = asyncssh.generate_private_key("ssh-ed25519")
        payload = bytes(range(256)) * 256 + b"\x00\r\n\xff"
        (root / "round-trip.bin").write_bytes(payload)
        for proto in ("ftp", "sftp"):
            (root / proto / "inbox").mkdir()
            (root / proto / "inbox" / (proto + ".txt")).write_text(proto)
        auth = DummyAuthorizer()
        auth.add_user(user, password, str(root / "ftp"), perm="elradfmw")

        class FTP(FTPHandler):
            authorizer = auth

        class SSH(asyncssh.SSHServer):
            def begin_auth(self, username):
                return True

            def password_auth_supported(self):
                return True

            def validate_password(self, username, value):
                return username == user and value == password

            def public_key_auth_supported(self):
                return True

            def validate_public_key(self, username, key):
                return username == user and key == client_key.convert_to_public()

        config_logging(level=logging.ERROR)
        with FTPServer(("127.0.0.1", 0), FTP) as ftp:
            threading.Thread(target=ftp.serve_forever, kwargs={"timeout": 0.2}, daemon=True).start()
            async with await asyncssh.create_server(
                SSH,
                "127.0.0.1",
                0,
                server_host_keys=[host_key],
                sftp_factory=lambda channel: asyncssh.SFTPServer(
                    channel, chroot=os.fsencode(root / "sftp")
                ),
            ) as ssh:
                env = {
                    **os.environ,
                    "TEST_ROOT": tmp,
                    "TEST_FTP": str(ftp.socket.getsockname()[1]),
                    "TEST_SFTP": str(ssh.get_port()),
                    "TEST_USER": user,
                    "TEST_PASS": password,
                    "TEST_PHRASE": phrase,
                    "TEST_PIN": host_key.get_fingerprint(),
                }
                proc = await asyncio.create_subprocess_exec(
                    "node", str(HERE / "verify_connections.mjs"), env=env
                )
                if await proc.wait() != 0:
                    raise SystemExit(1)
        for proto in ("ftp", "sftp"):
            assert (root / proto / "inbox" / "round-trip.bin").read_bytes() == payload
        print(
            "Both upstream files verified on disk. SHA-256 " + hashlib.sha256(payload).hexdigest()
        )


if __name__ == "__main__":
    asyncio.run(verify())
