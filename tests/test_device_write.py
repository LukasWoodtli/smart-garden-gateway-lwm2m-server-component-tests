# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""IPC device write: the server sends a CoAP PUT/POST to the device, in blocks if the value is large."""

import asyncio

from tfw.coap_peer import CoapPeer
from tfw.device_events import DEVICE_NAME
from tfw.inclusion import include_device

#: The Python server sets the CoAP block size to 512 bytes at startup.
BLOCK_SIZE = 512


async def start_write(bnw_command_client, path: str, value: str) -> asyncio.Task:
    entity = {"device": DEVICE_NAME, "path": path}
    return asyncio.create_task(
        bnw_command_client.send("write", entity, payload={"vs": value})
    )


async def test_large_write_is_sent_in_blocks_of_512_bytes(
    lwm2m_server, bnw_event_client, bnw_command_client
):
    value = "x" * (BLOCK_SIZE + 100)
    async with CoapPeer() as peer:
        await include_device(
            peer, lwm2m_server.uri, bnw_event_client, bnw_command_client
        )
        write = await start_write(bnw_command_client, "testing/0/string_single", value)
        try:
            request = await peer.next_request()
            block1 = request.message.opt.block1
            assert block1 is not None, "a large write must use Block1"
            assert block1.size == BLOCK_SIZE
            assert block1.block_number == 0
            assert block1.more
            assert len(request.message.payload) == BLOCK_SIZE
        finally:
            write.cancel()
