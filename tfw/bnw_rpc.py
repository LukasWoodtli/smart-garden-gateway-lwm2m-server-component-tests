# SPDX-FileCopyrightText: 2026 GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""BNW-RPC wire codec and clients for the command and event Unix domain sockets."""

import asyncio
import contextlib
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Self

#: How long to wait between connection attempts while the socket file does not exist yet.
_CONNECT_RETRY_INTERVAL = 0.05

#: Maximum length of one BNW-RPC line. asyncio's default of 64 KiB is too small for
#: large responses and events, e.g. a read of all devices.
_LINE_LIMIT = 16 * 1024 * 1024


def encode_command(
    op: str, entity: dict, payload: dict | None = None, metadata: dict | None = None
) -> bytes:
    """Build one BNW-RPC request line for ``op`` on ``entity``."""
    message = {"op": op, "entity": entity}
    if payload is not None:
        message["payload"] = payload
    if metadata is not None:
        message["metadata"] = metadata
    return json.dumps([message]).encode() + b"\n"


def decode_envelope(line: bytes) -> list[dict]:
    """Decode one BNW-RPC envelope line into its list of messages."""
    return json.loads(line)


async def _connect_with_retry(
    socket_path: Path, connect_timeout: float
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Connect to a Unix socket, retrying while the socket file does not exist yet."""
    deadline = time.monotonic() + connect_timeout
    while True:
        try:
            return await asyncio.open_unix_connection(
                str(socket_path), limit=_LINE_LIMIT
            )
        except (FileNotFoundError, ConnectionRefusedError):
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"could not connect to {socket_path} within {connect_timeout}s"
                ) from None
            await asyncio.sleep(_CONNECT_RETRY_INTERVAL)


class BnwCommandClient:
    """A client for the BNW-RPC command socket: one request in, one response out."""

    def __init__(self, socket_path: Path, connect_timeout: float = 5.0):
        self.socket_path = socket_path
        self.connect_timeout = connect_timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    async def __aenter__(self) -> Self:
        self._reader, self._writer = await _connect_with_retry(
            self.socket_path, self.connect_timeout
        )
        return self

    async def __aexit__(self, *exc) -> None:
        assert self._writer is not None
        self._writer.close()
        await self._writer.wait_closed()

    async def send(
        self,
        op: str,
        entity: dict,
        payload: dict | None = None,
        metadata: dict | None = None,
    ) -> dict:
        assert self._reader is not None
        assert self._writer is not None
        self._writer.write(encode_command(op, entity, payload, metadata))
        await self._writer.drain()
        line = await self._reader.readuntil(b"\n")
        [response] = decode_envelope(line)
        return response


class BnwEventClient:
    """A client for the BNW-RPC event socket: the server pushes events, we only read."""

    def __init__(self, socket_path: Path, connect_timeout: float = 5.0):
        self.socket_path = socket_path
        self.connect_timeout = connect_timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._buffer: list[dict] = []
        self._new_event = asyncio.Event()
        self._reader_task: asyncio.Task | None = None
        self._read_error: Exception | None = None

    async def __aenter__(self) -> Self:
        self._reader, self._writer = await _connect_with_retry(
            self.socket_path, self.connect_timeout
        )
        self._reader_task = asyncio.create_task(self._read_events())
        return self

    async def __aexit__(self, *exc) -> None:
        assert self._reader_task is not None
        assert self._writer is not None
        self._reader_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._reader_task
        self._writer.close()
        await self._writer.wait_closed()

    async def _read_events(self) -> None:
        assert self._reader is not None
        while True:
            try:
                line = await self._reader.readuntil(b"\n")
                self._buffer.extend(decode_envelope(line))
            except asyncio.IncompleteReadError:
                # The server closed the connection. End the background task cleanly: any
                # wait_for_event() in progress will still stop at its own timeout.
                return
            except Exception as error:  # noqa: BLE001 - wait_for_event() re-raises it
                # Keep the error for wait_for_event(), which raises it at once instead of
                # running into its timeout.
                self._read_error = error
                self._new_event.set()
                return
            self._new_event.set()

    def _pop_matching(self, predicate: Callable[[dict], bool]) -> dict | None:
        for index, event in enumerate(self._buffer):
            if predicate(event):
                return self._buffer.pop(index)
        return None

    async def wait_for_event(
        self, predicate: Callable[[dict], bool], timeout: float = 5.0
    ) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            event = self._pop_matching(predicate)
            if event is not None:
                return event
            if self._read_error is not None:
                raise self._read_error

            self._new_event.clear()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                name = getattr(predicate, "__name__", repr(predicate))
                raise TimeoutError(
                    f"no event matching {name} arrived within {timeout}s:\n{self._buffer}"
                )
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._new_event.wait(), timeout=remaining)
