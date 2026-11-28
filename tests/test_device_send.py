# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""LwM2M Send (POST /dp): the shape of the update event the server publishes."""

import aiocoap

from tfw.coap_peer import CoapPeer
from tfw.device_events import DEVICE_NAME, URN, strip_ts
from tfw.inclusion import include_device
from tfw.senml_cbor import encode_senml

SENML_CBOR = 112


async def send_and_wait_for_update(
    lwm2m_server,
    bnw_event_client,
    bnw_command_client,
    records: list[dict],
    path: str,
) -> dict:
    """Include a device, let it send `records` with POST /dp and return its update event at `path`."""
    async with CoapPeer() as peer:
        await include_device(
            peer, lwm2m_server.uri, bnw_event_client, bnw_command_client
        )
        response = await peer.request(
            aiocoap.Message(
                code=aiocoap.Code.POST,
                uri_path=("dp",),
                content_format=SENML_CBOR,
                payload=encode_senml(records),
            ),
            lwm2m_server.uri,
        )
        assert response.code.is_successful()
        return await bnw_event_client.wait_for_event(
            lambda e: (
                e.get("op") == "update"
                and e.get("entity") == {"device": DEVICE_NAME, "path": path}
            )
        )


async def test_send_one_resource_uses_instance_path(
    lwm2m_server, bnw_event_client, bnw_command_client
):
    event = await send_and_wait_for_update(
        lwm2m_server,
        bnw_event_client,
        bnw_command_client,
        [{"bn": "/32765/0/1", "vs": "a"}],
        "testing/0",
    )
    # Python narrows to the instance, not the resource: the values sit on the instance.
    assert event["entity"]["path"] == "testing/0"
    assert strip_ts(event["payload"]) == {"string_single": {"vs": "a"}, "_urn": URN}


async def test_send_one_object_uses_object_path(
    lwm2m_server, bnw_event_client, bnw_command_client
):
    event = await send_and_wait_for_update(
        lwm2m_server,
        bnw_event_client,
        bnw_command_client,
        [
            {"bn": "/32765/0/1", "vs": "a"},
            {"bn": "/32765/1/1", "vs": "b"},
        ],
        "testing",
    )
    assert event["entity"]["path"] == "testing"
    assert strip_ts(event["payload"]) == {
        "_urn": URN,
        "0": {"string_single": {"vs": "a"}},
        "1": {"string_single": {"vs": "b"}},
    }


async def test_send_two_objects_uses_root_path(
    lwm2m_server, bnw_event_client, bnw_command_client
):
    event = await send_and_wait_for_update(
        lwm2m_server,
        bnw_event_client,
        bnw_command_client,
        [
            {"bn": "/32765/0/1", "vs": "a"},
            {"bn": "/3/0/0", "vs": "GARDENA"},
        ],
        "",
    )
    assert event["entity"]["path"] == ""
    assert {"testing", "device"} <= set(event["payload"])
