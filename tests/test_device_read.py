# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""IPC device read: the server sends a CoAP GET to the device and returns the decoded value."""

import asyncio

import aiocoap

from tfw.coap_peer import CoapPeer
from tfw.inclusion import TEST_DEVICE_ENDPOINT, include_device
from tfw.senml_cbor import encode_senml

DEVICE_NAME = TEST_DEVICE_ENDPOINT.removeprefix("urn:dev:sg:")
URN = "urn:oma:lwm2m:x:32765:0.0"
SENML_CBOR = 112
OBJECT_BASE = "/32765/"


def strip_ts(payload):
    """Remove every "ts" key (the server time) at any depth."""
    if isinstance(payload, dict):
        return {k: strip_ts(v) for k, v in payload.items() if k != "ts"}
    if isinstance(payload, list):
        return [strip_ts(v) for v in payload]
    return payload


def read_entity(path: str) -> dict:
    # No "service" key: the Python server routes entities with it to its own resources.
    return {"device": DEVICE_NAME, "path": path}


async def wait_for_overwrite(bnw_event_client, path: str) -> dict:
    """Wait for the overwrite event of the read of `path`, ignoring other overwrites."""
    return await bnw_event_client.wait_for_event(
        lambda e: e.get("op") == "overwrite" and e.get("entity") == read_entity(path)
    )


async def read_from_device(
    lwm2m_server,
    bnw_event_client,
    bnw_command_client,
    path: str,
    records: list[dict] | None,
    code: aiocoap.Code = aiocoap.Code.CONTENT,
) -> dict:
    """Include a device, send the IPC read and answer the GET the device receives."""
    async with CoapPeer() as peer:
        await include_device(
            peer, lwm2m_server.uri, bnw_event_client, bnw_command_client
        )
        read = asyncio.create_task(bnw_command_client.send("read", read_entity(path)))
        try:
            request = await peer.next_request()
            assert request.message.code == aiocoap.Code.GET
            assert request.message.opt.accept == SENML_CBOR
            if records is None:
                request.respond(aiocoap.Message(code=code))
            else:
                request.respond(
                    aiocoap.Message(
                        code=code,
                        content_format=SENML_CBOR,
                        payload=encode_senml(records),
                    )
                )
            return await read
        finally:
            read.cancel()


def string_single(value: str) -> list[dict]:
    return [{"bn": OBJECT_BASE + "0/", "n": "1", "vs": value}]


async def test_read_resource_returns_value_and_metadata(
    lwm2m_server, bnw_event_client, bnw_command_client
):
    response = await read_from_device(
        lwm2m_server,
        bnw_event_client,
        bnw_command_client,
        "testing/0/string_single",
        string_single("hello"),
    )
    assert response["success"] is True
    assert strip_ts(response["payload"]) == {"vs": "hello", "_urn": URN}
    metadata = response["metadata"]
    assert metadata["lwm2m_uri"] == [32765, 0, 1]
    assert metadata["lwm2m_response"] == "CONTENT"
    assert metadata["lwm2m_response_code"] == 69
    assert "lwm2m_client_id" in metadata


async def test_read_instance_returns_all_resources(
    lwm2m_server, bnw_event_client, bnw_command_client
):
    response = await read_from_device(
        lwm2m_server,
        bnw_event_client,
        bnw_command_client,
        "testing/0",
        [
            {"bn": "/32765/0/", "n": "1", "vs": "a"},
            {"n": "3", "v": 7},
        ],
    )
    assert response["success"] is True
    assert strip_ts(response["payload"]) == {
        "string_single": {"vs": "a"},
        "integer_single": {"vi": 7},
        "_urn": URN,
    }


async def test_read_object_returns_instances(
    lwm2m_server, bnw_event_client, bnw_command_client
):
    response = await read_from_device(
        lwm2m_server,
        bnw_event_client,
        bnw_command_client,
        "testing",
        [
            {"bn": "/32765/0/1", "vs": "a"},
            {"bn": "/32765/1/1", "vs": "b"},
        ],
    )
    assert response["success"] is True
    assert strip_ts(response["payload"]) == {
        "_urn": URN,
        "0": {"string_single": {"vs": "a"}},
        "1": {"string_single": {"vs": "b"}},
    }


async def test_read_multiple_instance_resource_returns_array(
    lwm2m_server, bnw_event_client, bnw_command_client
):
    response = await read_from_device(
        lwm2m_server,
        bnw_event_client,
        bnw_command_client,
        "testing/0/string_multiple",
        [
            {"bn": "/32765/0/2/0", "vs": "x"},
            {"bn": "/32765/0/2/2", "vs": "z"},
        ],
    )
    assert response["success"] is True
    assert strip_ts(response["payload"]) == {"as": ["x", None, "z"], "_urn": URN}


async def test_read_value_key_follows_ipso_type(
    lwm2m_server, bnw_event_client, bnw_command_client
):
    response = await read_from_device(
        lwm2m_server,
        bnw_event_client,
        bnw_command_client,
        "testing/0/unsigned_integer_single",
        [{"bn": "/32765/0/15", "v": 5}],
    )
    assert response["success"] is True
    assert strip_ts(response["payload"]) == {"vi": 5, "_urn": URN}


async def test_read_by_id_path(lwm2m_server, bnw_event_client, bnw_command_client):
    response = await read_from_device(
        lwm2m_server,
        bnw_event_client,
        bnw_command_client,
        "32765/0/1",
        string_single("hello"),
    )
    assert response["success"] is True
    assert strip_ts(response["payload"]) == {"vs": "hello", "_urn": URN}
    event = await wait_for_overwrite(bnw_event_client, "32765/0/1")
    assert event["entity"] == {"device": DEVICE_NAME, "path": "32765/0/1"}


async def test_read_publishes_overwrite_event(
    lwm2m_server, bnw_event_client, bnw_command_client
):
    await read_from_device(
        lwm2m_server,
        bnw_event_client,
        bnw_command_client,
        "testing/0/string_single",
        string_single("hello"),
    )
    event = await wait_for_overwrite(bnw_event_client, "testing/0/string_single")
    assert strip_ts(event["payload"]) == {"vs": "hello", "_urn": URN}


async def test_read_error_code_returns_metadata(
    lwm2m_server, bnw_event_client, bnw_command_client
):
    response = await read_from_device(
        lwm2m_server,
        bnw_event_client,
        bnw_command_client,
        "testing/0/string_single",
        None,
        code=aiocoap.Code.NOT_FOUND,
    )
    assert response["success"] is False
    assert response["metadata"]["lwm2m_response"] == "NOT_FOUND"
    assert response["metadata"]["lwm2m_response_code"] == 132
    assert "payload" not in response
