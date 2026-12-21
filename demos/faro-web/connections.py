"""Browser-selected connections. Only opaque session handles leave the gateway."""

import ipaddress
import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field


def text_field(data, key, limit, *, multiline=False):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value.encode("utf-8")) > limit or "\0" in value:
        raise ValueError(f"Invalid {key}")
    if not multiline and any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError(f"Invalid {key}")
    return value


def hostname(value):
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        ascii_name = value.encode("idna").decode("ascii").rstrip(".")
        if len(ascii_name) > 253 or not all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", part)
            for part in ascii_name.split(".")
        ):
            raise ValueError("Enter a hostname or IP address")
        return ascii_name.lower()


@dataclass(repr=False)
class Profile:
    env: dict
    info: dict
    lock: threading.Lock = field(default_factory=threading.Lock)
    touched: float = field(default_factory=time.monotonic)

    @classmethod
    def from_form(cls, payload):
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError("Expected connection fields")
        protocol = data.get("protocol")
        if protocol not in ("sftp", "ftp", "ftps"):
            raise ValueError("Choose FTP, FTPS, or SFTP")
        host = hostname(text_field(data, "host", 255))
        port = data.get("port")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Port must be between 1 and 65535")
        user = text_field(data, "username", 512).strip()
        if not user:
            raise ValueError("Enter a username")
        start = text_field(data, "path", 2048) or "."
        # A fixed upstream's account must never supply defaults for a new one.
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("FARO_WEB_") or k == "FARO_WEB_FTP_CA_PEM"
        }
        env.update(
            FARO_WEB_FTP_MODE=protocol,
            FARO_WEB_FTP_HOST=host,
            FARO_WEB_FTP_PORT=str(port),
            FARO_WEB_FTP_USER=user,
        )
        kind = data.get("auth", "password")
        if kind == "key" and protocol == "sftp":
            key = text_field(data, "privateKey", 16384, multiline=True)
            if not key:
                raise ValueError("Choose a private key file")
            env.update(
                FARO_WEB_PRIVATE_KEY=key,
                FARO_WEB_KEY_PASSPHRASE=text_field(data, "passphrase", 4096),
            )
        elif kind == "password":
            env["FARO_WEB_FTP_PASS"] = text_field(data, "password", 4096)
        else:
            raise ValueError("Unsupported authentication method")
        if protocol == "sftp":
            pin = text_field(data, "hostKey", 64)
            if pin and not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", pin):
                raise ValueError("Invalid SSH host key fingerprint")
            env["FARO_WEB_HOST_KEY"] = pin
        info = {
            "fixture": False,
            "host": host,
            "port": port,
            "protocol": protocol.upper(),
            "name": text_field(data, "name", 256).strip() or host,
            "path": start,
        }
        return cls(env, info)


class Profiles:
    def __init__(self):
        self._items = {}
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._reap, daemon=True)
        self._thread.start()

    def _reap(self):
        while not self._done.wait(60):
            with self._lock:
                now = time.monotonic()
                self._items = {k: p for k, p in self._items.items() if now - p.touched < 3600}

    def add(self, profile):
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._items[token] = profile
        return token

    def get(self, token):
        with self._lock:
            profile = self._items.get(token)
            if profile:
                profile.touched = time.monotonic()
            return profile

    def remove(self, token):
        with self._lock:
            self._items.pop(token, None)

    def close(self):
        self._done.set()
        self._thread.join()
        with self._lock:
            self._items.clear()
