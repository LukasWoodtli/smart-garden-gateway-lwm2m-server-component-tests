# SPDX-FileCopyrightText: 2026 GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

import asyncio
import json
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest

from tfw.bnw_rpc import BnwCommandClient, decode_envelope, encode_command


def test_encode_command_omits_absent_fields():
    line = encode_command(
        "execute", {"service": "lwm2mserver", "path": "includable_device/1/include"}
    )
    assert line.endswith(b"\n")
    assert json.loads(line) == [
        {
            "op": "execute",
            "entity": {"service": "lwm2mserver", "path": "includable_device/1/include"},
        }
    ]


def test_decode_envelope_returns_list_of_messages():
    line = b'[{"success":true}]\n'
    assert decode_envelope(line) == [{"success": True}]


def test_decode_envelope_real_event():
    line = (
        b'[{"op":"update","entity":{"service":"lwm2mserver","path":"includable_device/1"},'
        b'"payload":{"identifier":{"vs":"mydevice-eui64","ts":1704103200}}}]\n'
    )
    [event] = decode_envelope(line)
    assert event["entity"] == {"service": "lwm2mserver", "path": "includable_device/1"}
    assert event["payload"]["identifier"]["vs"] == "mydevice-eui64"


@dataclass
class FakeCommandServer:
    """A fake command socket that replies with a single, fixed response line."""

    socket_path: Path


@pytest.fixture
async def fake_command_server():
    # A pytest tmp_path can be too long for a Unix socket path (~107 bytes), so use a
    # short directory under /tmp instead.
    directory = tempfile.mkdtemp(dir="/tmp")
    socket_path = Path(directory) / "command.ipc"

    async def handle(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        line = await reader.readuntil(b"\n")
        decode_envelope(line)
        writer.write(b'[{"success": true}]\n')
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_unix_server(handle, path=str(socket_path))
    try:
        yield FakeCommandServer(socket_path=socket_path)
    finally:
        server.close()
        await server.wait_closed()
        shutil.rmtree(directory, ignore_errors=True)


async def test_send_returns_the_single_response(fake_command_server: FakeCommandServer):
    async with BnwCommandClient(fake_command_server.socket_path) as client:
        response = await client.send(
            "execute", {"service": "lwm2mserver", "path": "includable_device/1/include"}
        )
    assert response == {"success": True}


async def test_send_retries_until_the_socket_file_exists(tmp_path: Path):
    socket_path = tmp_path / "not-there-yet.ipc"
    with pytest.raises(TimeoutError):
        async with BnwCommandClient(socket_path, connect_timeout=0.2):
            pass
