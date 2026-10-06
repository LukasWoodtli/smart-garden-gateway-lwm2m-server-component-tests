# SPDX-FileCopyrightText: 2026 GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

import asyncio
import json
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from tfw.bnw_rpc import (
    BnwCommandClient,
    BnwEventClient,
    decode_envelope,
    encode_command,
)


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
        # Real command sockets stay open for many requests, so keep reading until the
        # client disconnects instead of closing after the first response.
        while True:
            try:
                line = await reader.readuntil(b"\n")
            except asyncio.IncompleteReadError:
                break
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


async def test_send_times_out_when_the_socket_never_appears(tmp_path: Path):
    socket_path = tmp_path / "not-there-yet.ipc"
    with pytest.raises(TimeoutError):
        async with BnwCommandClient(socket_path, connect_timeout=0.2):
            pass


async def test_send_retries_until_the_socket_file_exists():
    directory = tempfile.mkdtemp(dir="/tmp")
    socket_path = Path(directory) / "command.ipc"

    async def handle(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        await reader.readuntil(b"\n")
        writer.write(b'[{"success": true}]\n')
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    async def start_server_late() -> asyncio.Server:
        await asyncio.sleep(0.2)
        return await asyncio.start_unix_server(handle, path=str(socket_path))

    late_server = asyncio.create_task(start_server_late())
    try:
        async with BnwCommandClient(socket_path, connect_timeout=2.0) as client:
            response = await client.send("read", {"service": "lwm2mserver"})
        assert response == {"success": True}
    finally:
        server = await late_server
        server.close()
        await server.wait_closed()
        shutil.rmtree(directory, ignore_errors=True)


async def test_send_can_be_called_twice_on_one_connection(
    fake_command_server: FakeCommandServer,
):
    async with BnwCommandClient(fake_command_server.socket_path) as client:
        first = await client.send("execute", {"service": "lwm2mserver", "path": "a"})
        second = await client.send("execute", {"service": "lwm2mserver", "path": "b"})
    assert first == {"success": True}
    assert second == {"success": True}


@dataclass
class FakeEventServer:
    """A fake event socket. ``publish`` pushes a line to every connected subscriber.

    Lines published before a subscriber connects are replayed to it once it connects.
    """

    socket_path: Path
    _writers: list[asyncio.StreamWriter] = field(default_factory=list)
    _history: list[bytes] = field(default_factory=list)

    async def publish(self, line: bytes) -> None:
        self._history.append(line)
        for writer in list(self._writers):
            writer.write(line)
            await writer.drain()


@pytest.fixture
async def fake_event_server():
    directory = tempfile.mkdtemp(dir="/tmp")
    socket_path = Path(directory) / "event.ipc"
    fake = FakeEventServer(socket_path=socket_path)

    async def handle(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        for line in fake._history:
            writer.write(line)
        if fake._history:
            await writer.drain()
        fake._writers.append(writer)
        try:
            # The server ignores anything the client writes; read just to notice disconnects.
            while await reader.read(1024):
                pass
        finally:
            fake._writers.remove(writer)
            writer.close()

    server = await asyncio.start_unix_server(handle, path=str(socket_path))
    try:
        yield fake
    finally:
        server.close()
        await server.wait_closed()
        shutil.rmtree(directory, ignore_errors=True)


async def test_wait_for_event_returns_a_buffered_event(
    fake_event_server: FakeEventServer,
):
    await fake_event_server.publish(
        b'[{"op":"update","entity":{"service":"lwm2mserver","path":"includable_device/1"},"payload":{}}]\n'
    )
    async with BnwEventClient(fake_event_server.socket_path) as client:
        event = await client.wait_for_event(
            lambda e: e["entity"]["path"] == "includable_device/1"
        )
    assert event["op"] == "update"


async def test_wait_for_event_times_out(fake_event_server: FakeEventServer):
    # An event that does not match stays buffered, and must show up in the error so the
    # message is actually useful for debugging (same intent as wait_for_log's log excerpt).
    await fake_event_server.publish(
        b'[{"op":"update","entity":{"service":"lwm2mserver","path":"other"},"payload":{}}]\n'
    )
    async with BnwEventClient(fake_event_server.socket_path) as client:
        with pytest.raises(TimeoutError) as exc_info:
            await client.wait_for_event(
                lambda e: e["entity"]["path"] == "nonexistent", timeout=0.2
            )
    message = str(exc_info.value)
    assert "<lambda>" in message
    assert "0.2s" in message
    assert "other" in message


async def test_event_client_times_out_when_the_socket_never_appears(tmp_path: Path):
    socket_path = tmp_path / "not-there-yet.ipc"
    with pytest.raises(TimeoutError):
        async with BnwEventClient(socket_path, connect_timeout=0.2):
            pass


@pytest.fixture
async def closing_event_server():
    """A fake event socket that accepts a connection and closes it right away."""
    directory = tempfile.mkdtemp(dir="/tmp")
    socket_path = Path(directory) / "event.ipc"

    async def handle(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_unix_server(handle, path=str(socket_path))
    try:
        yield socket_path
    finally:
        server.close()
        await server.wait_closed()
        shutil.rmtree(directory, ignore_errors=True)


async def test_event_client_exit_does_not_raise_when_server_closes_connection(
    closing_event_server: Path,
):
    async with BnwEventClient(closing_event_server):
        await asyncio.sleep(0.2)


async def test_wait_for_event_times_out_after_server_closes_connection(
    closing_event_server: Path,
):
    async with BnwEventClient(closing_event_server) as client:
        start = time.monotonic()
        with pytest.raises(TimeoutError):
            await client.wait_for_event(lambda e: False, timeout=0.2)
        elapsed = time.monotonic() - start
    assert elapsed < 1.0


async def test_wait_for_event_receives_an_event_larger_than_64_kib(
    fake_event_server: FakeEventServer,
):
    data = "x" * 100_000
    event = {"op": "update", "entity": {"path": "large"}, "payload": {"data": data}}
    await fake_event_server.publish(json.dumps([event]).encode() + b"\n")
    async with BnwEventClient(fake_event_server.socket_path) as client:
        received = await client.wait_for_event(
            lambda e: e["entity"]["path"] == "large", timeout=1.0
        )
    assert received["payload"]["data"] == data


async def test_wait_for_event_raises_the_error_that_stopped_reading_at_once(
    fake_event_server: FakeEventServer,
):
    await fake_event_server.publish(b"not json\n")
    async with BnwEventClient(fake_event_server.socket_path) as client:
        start = time.monotonic()
        with pytest.raises(json.JSONDecodeError):
            await client.wait_for_event(lambda e: True, timeout=2.0)
        elapsed = time.monotonic() - start
    assert elapsed < 1.0
