# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The pure Python ``lwm2mserver`` package from this repository, as a server implementation
under test.
"""

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import IO

logger = logging.getLogger(__name__)

# Arbitrary 16-byte key, hex encoded, passed to implementations that need one.
TEST_NETWORK_KEY = "000102030405060708090a0b0c0d0e0f"


class PythonServer:
    """The ``lwm2mserver`` Python package built and run through Poetry."""

    #: Short identifier, used in the log messages of the fixtures.
    name = "python"

    #: Substring that appears in the server's log output once it is ready to
    #: accept requests.
    startup_marker = "Started lwm2mserver at"

    #: How long to wait for ``startup_marker`` to show up, in seconds.
    #: Generous, because the Python interpreter and the module imports are slow.
    startup_timeout = 20.0

    def __init__(self, project_root: Path) -> None:
        """``project_root`` is the checkout of ``sg-bnw-lwm2m-server`` to build and run."""
        self.project_root = project_root

    def bnw_socket_dir(self, work_dir: Path) -> Path:
        return work_dir

    def build(self) -> None:
        """Install the server, including its native wakaama extension, into the venv that
        runs the tests. Called once per test session."""
        logger.debug("Uninstall lwm2mserver first")
        subprocess.run(
            [sys.executable, "-m", "pip", "uninstall", "-y", "lwm2mserver"],
            check=False,
            stdin=subprocess.DEVNULL,
        )
        # Installs the server's dependencies and the server itself in editable mode. The
        # build script of the server builds the wakaama extension.
        cmd = ["poetry", "install", "--only", "main"]
        logger.info("Building Python server with command: %s", " ".join(cmd))
        subprocess.run(
            cmd,
            cwd=self.project_root,
            env=_test_venv_environment(),
            check=True,
            stdin=subprocess.DEVNULL,
        )

    def start(self, *, port: int, log: IO[str], work_dir: Path) -> subprocess.Popen:
        """Spawn the server process.

        It listens for CoAP traffic on ``[::1]:port`` and writes all of its log
        output to ``log``. ``work_dir`` is a scratch directory private to the
        test that is used for generated config files, the event bus sockets and
        the persisted device state.
        """
        key_file = work_dir / "network_key.json"
        key_file.write_text(json.dumps({"network_key": TEST_NETWORK_KEY}))

        return subprocess.Popen(
            [
                "poetry",
                "run",
                "lwm2mserver",
                "lo",
                str(work_dir),
                "--port",
                str(port),
                "--server-uri",
                f"coap://[::1]:{port}",
                "--lb-key-file",
                str(key_file),
                "--state-storage",
                str(work_dir),
                # The tests talk to the server over unicast ::1. Without this flag, the
                # server drops every bootstrap request (lwm2mserver.py:770-776).
                "--unicast-bootstrap",
            ],
            cwd=self.project_root,
            env=_test_venv_environment(),
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.name!r}>"


def _test_venv_environment() -> dict[str, str]:
    """Make Poetry use the venv that runs the tests instead of the server's own venv."""
    return {**os.environ, "VIRTUAL_ENV": sys.prefix}
