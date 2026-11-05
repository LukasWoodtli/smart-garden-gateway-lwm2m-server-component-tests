# SPDX-FileCopyrightText: 2026 GARDENA GmbH
# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

from aiocoap.numbers.codes import Code

from conftest import Lwm2mServer
from tfw.lwm2m_client import Lwm2mClient

DEVICE_ID = "3034F8319C0075400000006F"
ENDPOINT = f"urn:dev:sg:{DEVICE_ID}"

# The server strips the "urn:dev:sg:" prefix off the endpoint and logs the rest as the device
# name in the structured data of every registration message.
DEVICE_SD_FIELD = f'device="{DEVICE_ID}"'

# The server runs without --allow-all, so a device that was never included is registered by
# wakaama and then factory reset. Match the whole message: a plain "Device registered" is a
# prefix of this line as well as of the success line, and passes on either path.
NOT_INCLUDED = "Device registered but is not included. Sending factory reset"


async def test_registration_of_not_included_device_triggers_factory_reset(
    lwm2m_server: Lwm2mServer,
):
    async with Lwm2mClient(lwm2m_server.uri, ENDPOINT) as client:
        response = await client.register()

    assert response.code == Code.CREATED
    assert client.registration_path is not None
    assert client.registration_path.startswith("rd/")

    logs = lwm2m_server.wait_for_log(NOT_INCLUDED)
    assert DEVICE_SD_FIELD in logs
