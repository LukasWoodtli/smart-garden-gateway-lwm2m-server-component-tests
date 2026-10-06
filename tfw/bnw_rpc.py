# SPDX-FileCopyrightText: 2026 GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""BNW-RPC wire codec and clients for the command and event Unix domain sockets."""

import asyncio
import json
import time
from pathlib import Path
from typing import Self

#: How long to wait between connection attempts while the socket file does not exist yet.
_CONNECT_RETRY_INTERVAL = 0.05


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
            return await asyncio.open_unix_connection(str(socket_path))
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
