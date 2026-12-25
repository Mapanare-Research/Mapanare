"""Every registry request names Mapanare, because Cloudflare blocks Python's default name."""

import argparse
import io
import json
from pathlib import Path
from unittest.mock import patch

from mapanare import cli
from stdlib import pkg
from tests.registry.test_install_integrity import _project, _registry, _tarball


def test_every_request_names_mapanare(tmp_path: Path) -> None:
    _project(tmp_path)
    data = _tarball(tmp_path)
    replies = [
        io.BytesIO(b"{}"),  # search
        _registry(data),  # install: package info
        io.BytesIO(data),  # install: download
        io.BytesIO(b"{}"),  # publish
        io.BytesIO(json.dumps({"status": "ready", "token": "t", "username": "ana"}).encode()),
    ]
    with (
        patch("urllib.request.urlopen", side_effect=replies) as remote,
        patch("webbrowser.open"),
        patch("time.sleep"),
        patch("stdlib.pkg._save_token") as save,
    ):
        pkg.search_packages("json")
        pkg.install_all(str(tmp_path))
        pkg.publish_package(str(tmp_path / "source"), token="t")
        cli.cmd_login(argparse.Namespace())

    save.assert_called_once_with("t")
    names = [call.args[0].get_header("User-agent") for call in remote.call_args_list]
    assert names == [pkg.USER_AGENT] * len(replies)
