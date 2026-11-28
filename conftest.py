# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Pytest fixtures for running an LwM2M server implementation on loopback."""

import logging
import signal
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from tfw.bnw_rpc import BnwCommandClient, BnwEventClient
from tfw.python_server_sut import PythonServer
from tfw.rust_server_sut import RustServer

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent

#: Maps a ``--server`` name to its SUT class, its default checkout path (a
#: sibling directory of this repository) and the CLI option that overrides
#: that path.
SERVER_IMPLS = {
    "python": (
        PythonServer,
        REPO_ROOT.parent / "sg-bnw-lwm2m-server",
        "python_server_path",
    ),
    "rust": (
        RustServer,
        REPO_ROOT.parent / "smart-garden-gateway-lwm2m-server-rs",
        "rust_server_path",
    ),
}


def pytest_addoption(parser):
    parser.addoption(
        "--server",
        default="python,rust",
        help="Comma-separated list of server implementations to test against: python, rust.",
    )
    parser.addoption(
        "--python-server-path",
        default=None,
        help="Path to the sg-bnw-lwm2m-server checkout (default: sibling directory).",
    )
    parser.addoption(
        "--rust-server-path",
        default=None,
        help="Path to the smart-garden-gateway-lwm2m-server-rs checkout (default: sibling directory).",
    )


def pytest_generate_tests(metafunc):
    if "server_impl" not in metafunc.fixturenames:
        return

    names = [name.strip() for name in metafunc.config.getoption("--server").split(",")]
    unknown = [name for name in names if name not in SERVER_IMPLS]
    if unknown:
        raise pytest.UsageError(
            f"Unknown server implementation(s) {unknown} in --server; choose from {sorted(SERVER_IMPLS)}."
        )

    metafunc.parametrize(
        "server_impl", names, indirect=True, ids=names, scope="session"
    )


@dataclass
class Lwm2mServer:
    """Handle to a running LwM2M server instance bound on loopback."""

    process: subprocess.Popen
    port: int
    log_file: Path

    @property
    def uri(self) -> str:
        return f"coap://[::1]:{self.port}"

    def logs(self) -> str:
        return self.log_file.read_text()

    def wait_for_log(self, text: str, timeout: float = 5.0) -> str:
        """Wait until ``text`` shows up in the log, then return the whole log.

        The server writes some lines from background tasks, after it answered the request
        that started them. A single read right after the response can therefore miss them.
        """
        deadline = time.monotonic() + timeout
        while True:
            logs = self.logs()
            if text in logs:
                return logs
            if time.monotonic() >= deadline:
                raise AssertionError(
                    f"{text!r} did not show up in the log within {timeout}s:\n{logs}"
                )
            time.sleep(0.05)


def _free_udp_port() -> int:
    """Return a UDP port that is free right now.

    The server binds the wildcard address, so the probe binds it too. A port that is free
    on the loopback address alone can still be taken by another process on the wildcard.
    """
    with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as sock:
        sock.bind(("::", 0))
        return sock.getsockname()[1]


def _wait_for_startup(process: subprocess.Popen, log_file: Path, impl) -> None:
    deadline = time.monotonic() + impl.startup_timeout
    logs = ""
    while time.monotonic() < deadline:
        logs = log_file.read_text() if log_file.exists() else ""
        if process.poll() is not None:
            raise RuntimeError(
                f"{impl.name} server exited early (rc={process.returncode}):\n{logs}"
            )
        if impl.startup_marker in logs:
            return
        time.sleep(0.05)
    raise TimeoutError(
        f"{impl.name} server did not start within {impl.startup_timeout}s:\n{logs}"
    )


@pytest.fixture(scope="session")
def server_impl(request):
    impl_cls, default_path, path_option = SERVER_IMPLS[request.param]
    path = Path(request.config.getoption(path_option) or default_path)
    if not path.is_dir():
        raise pytest.UsageError(f"{request.param} server path {path} does not exist.")

    extra = {}
    if request.param == "rust":
        # The Rust server reads the IPSO definitions of the Python checkout.
        python_default = SERVER_IMPLS["python"][1]
        python_path = Path(
            request.config.getoption("python_server_path") or python_default
        )
        extra["ipso_directory"] = (
            python_path / "lwm2mserver_registry" / "ipso_registry" / "definitions"
        )
    server = impl_cls(project_root=path, **extra)
    server.build()
    return server


@pytest.fixture
def lwm2m_server(server_impl, tmp_path: Path):
    """Run the server implementation on loopback and tear it down after the test."""
    port = _free_udp_port()
    log_file = tmp_path / "lwm2mserver.log"

    with log_file.open("w") as log:
        process = server_impl.start(port=port, log=log, work_dir=tmp_path)

    try:
        _wait_for_startup(process, log_file, server_impl)
        logger.info(f"LwM2M server started on port: {port}")
        logger.info(f"Log file: {log_file}")
        yield Lwm2mServer(process=process, port=port, log_file=log_file)
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


@pytest.fixture
async def bnw_command_client(server_impl, lwm2m_server, tmp_path):
    socket_dir = server_impl.bnw_socket_dir(tmp_path)
    async with BnwCommandClient(socket_dir / "lwm2mserver-command.ipc") as client:
        yield client


@pytest.fixture
async def bnw_event_client(server_impl, lwm2m_server, tmp_path):
    socket_dir = server_impl.bnw_socket_dir(tmp_path)
    async with BnwEventClient(socket_dir / "lwm2mserver-event.ipc") as client:
        yield client
