# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

import asyncio
from collections.abc import Callable

import aiocoap
import pytest

from tfw.bnw_rpc import BnwCommandClient, BnwEventClient
from tfw.coap_peer import CoapPeer
from tfw.inclusion import TEST_DEVICE_ENDPOINT, include_device

DEVICE_NAME = TEST_DEVICE_ENDPOINT.removeprefix("urn:dev:sg:")

# The trailing newline tells this line apart from "Device registered but is not included".
REGISTERED_INCLUDED = f'device="{DEVICE_NAME}"] Device registered\n'

#: Short timeout for the tests against a fake server that never answers.
#: These tests open the fake server first, so the device peer closes before the server
#: answers the abandoned requests with 5.03; otherwise aiocoap logs unmatched responses.
FAST_TIMEOUT = 0.3


class FakeEvents(BnwEventClient):
    """Returns the includable_device event at once."""

    def __init__(self) -> None:
        pass

    async def wait_for_event(
        self, predicate: Callable[[dict], bool], timeout: float = 5.0
    ) -> dict:
        event = {
            "op": "update",
            "entity": {"service": "lwm2mserver", "path": "includable_device/1"},
            "payload": {"identifier": {"vs": DEVICE_NAME}},
        }
        assert predicate(event)
        return event


class FakeCommands(BnwCommandClient):
    """Records each command and reports success."""

    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send(
        self,
        op: str,
        entity: dict,
        payload: dict | None = None,
        metadata: dict | None = None,
    ) -> dict:
        self.sent.append({"op": op, "entity": entity, "payload": payload})
        return {"success": True}


def _uri(peer: CoapPeer) -> str:
    host, port = peer.address
    return f"coap://[{host}]:{port}"


async def test_include_device_registers_an_included_device(
    lwm2m_server, bnw_event_client, bnw_command_client
):
    async with CoapPeer() as peer:
        registration_path = await include_device(
            peer, lwm2m_server.uri, bnw_event_client, bnw_command_client
        )
    assert registration_path.startswith("rd/")
    logs = lwm2m_server.wait_for_log(REGISTERED_INCLUDED)
    assert "Device registered but is not included" not in logs


async def test_include_device_names_the_step_when_the_server_never_reads_the_certificate():
    async with CoapPeer() as silent_server, CoapPeer() as device:
        with pytest.raises(TimeoutError, match="waiting for GET /0/0"):
            await include_device(
                device,
                _uri(silent_server),
                FakeEvents(),
                FakeCommands(),
                timeout=FAST_TIMEOUT,
            )


async def test_include_device_times_out_when_the_second_bootstrap_request_is_not_answered():
    commands = FakeCommands()
    async with CoapPeer() as server, CoapPeer() as device:
        inclusion = asyncio.create_task(
            include_device(
                device, _uri(server), FakeEvents(), commands, timeout=FAST_TIMEOUT
            )
        )
        await server.next_request()  # the first bootstrap request
        await server.request(
            aiocoap.Message(code=aiocoap.Code.GET, uri_path=("0", "0")), _uri(device)
        )
        with pytest.raises(TimeoutError, match="second bootstrap request"):
            await inclusion
    assert commands.sent == [
        {
            "op": "execute",
            "entity": {"service": "lwm2mserver", "path": "includable_device/1/include"},
            "payload": {},
        }
    ]
