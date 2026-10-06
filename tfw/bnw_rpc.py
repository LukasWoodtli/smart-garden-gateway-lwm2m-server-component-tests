# SPDX-FileCopyrightText: 2026 GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""BNW-RPC wire codec for the command and event Unix domain sockets."""

import json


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
