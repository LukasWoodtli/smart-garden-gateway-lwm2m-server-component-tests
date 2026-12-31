# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The server drops CoAP datagrams larger than 1024 bytes without answering them."""

import asyncio

import pytest
from aiocoap.numbers.codes import Code

from conftest import Lwm2mServer
from tfw.lwm2m_client import Lwm2mClient

DEVICE_ID = "3034F8319C0075400000006F"
ENDPOINT = f"urn:dev:sg:{DEVICE_ID}"

#: Registration links that make the datagram larger than 1024 bytes but smaller than 1500.
OVERSIZED_OBJECTS = ",".join(f"</{4000 + i}/0>" for i in range(100))


async def test_oversized_datagram_is_not_answered(lwm2m_server: Lwm2mServer):
    async with Lwm2mClient(lwm2m_server.uri, ENDPOINT) as client:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(client.register(objects=OVERSIZED_OBJECTS), 3)


async def test_regular_datagram_is_answered_after_an_oversized_one(
    lwm2m_server: Lwm2mServer,
):
    async with Lwm2mClient(lwm2m_server.uri, ENDPOINT) as oversized_client:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(
                oversized_client.register(objects=OVERSIZED_OBJECTS), 3
            )

    async with Lwm2mClient(lwm2m_server.uri, ENDPOINT) as client:
        response = await client.register()

    assert response.code == Code.CREATED
