# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Include a scripted device into the lwm2mserver: bootstrap, user approval, registration."""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import Protocol

import aiocoap
from aiocoap.numbers.codes import Code

from tfw.coap_peer import CoapPeer, IncomingRequest

TEST_DEVICE_ENDPOINT = "urn:dev:sg:301400000000004000000047"

# Answer of a real device to GET /0/0, taken from a network capture of an inclusion.
TEST_DEVICE_SECURITY_OBJECT = bytes.fromhex(
    "82a321652f302f302f0061300370636f61703a2f2f5b666630323a3a315da2006133085901a43082"
    "01a030820146a003020102021100d1a2b01099933d8e068e99d89b75bf79300a06082a8648ce3d04"
    "030230163114301206035504030c0b736d61727473797374656d3020170d32323037303531333139"
    "35365a180f32313232303631313133313935365a302f312d302b06035504030c2464616463333231"
    "322d626261372d346235322d383766302d3066366633333032316361333059301306072a8648ce3d"
    "020106082a8648ce3d0301070342000418be73e72e9786e1dbbf20e3428fd4370a3707e364940cdf"
    "ef45ede5a21b905697d4a6ab6c836f34f1143aea5b05d63c92c0f05cf2be8ec5fa9545ea706dfa66"
    "a35a305830090603551d130402300030130603551d25040c300a06082b06010505070302300b0603"
    "551d0f04040302078030290603551d1104223020861e736774696e3a333031343030303030303030"
    "303034303030303030303437300a06082a8648ce3d0403020348003045022100fe0afea249e96cd4"
    "94eaeca8d60e599b9d8e0d102f7fee6057dbac2feb85498d02204273b127f794d7782f317c2ad97e"
    "81adc43cc3c15510fa475c063191a9c20001"
)

# Registration payload of the device in the same capture.
_REGISTRATION_LINKS = (
    b'</>;rt="oma.lwm2m";ct=112,</32765>;ver=0.0,</32765/0>,</32765/1>,'
    b"</28151>;ver=0.0,</28151/0>,</1/1>,</3>;ver=1.0,</3/0>,</5>;ver=1.0,</5/0>"
)

_SENML_CBOR = 112
_LINK_FORMAT = 40
_ENDPOINT_PREFIX = "urn:dev:sg:"


class EventSource(Protocol):
    """The part of BnwEventClient that the inclusion uses."""

    async def wait_for_event(
        self, predicate: Callable[[dict], bool], timeout: float = 5.0
    ) -> dict: ...


class CommandSender(Protocol):
    """The part of BnwCommandClient that the inclusion uses."""

    async def send(
        self,
        op: str,
        entity: dict,
        payload: dict | None = None,
        metadata: dict | None = None,
    ) -> dict: ...


async def include_device(
    peer: CoapPeer,
    server_uri: str,
    events: EventSource,
    commands: CommandSender,
    endpoint: str = TEST_DEVICE_ENDPOINT,
    security_object: bytes = TEST_DEVICE_SECURITY_OBJECT,
    timeout: float = 10.0,
) -> str:
    """Run a full inclusion for `endpoint` and return its registration path, e.g. "rd/17".

    Server requests that arrive after the registration stay in the peer's queue.
    """
    await _request_inclusion(peer, server_uri, endpoint, security_object, timeout)
    await approve_inclusion(events, commands, endpoint, timeout)
    response = await within(
        "second bootstrap request",
        peer.request(_bootstrap_request(endpoint), server_uri),
        timeout,
    )
    _expect_code(response, Code.CHANGED, "bootstrap request")
    await _answer_bootstrap_writes(peer, timeout)
    return await _register(peer, server_uri, endpoint, timeout)


async def within[T](step: str, awaitable: Awaitable[T], timeout: float) -> T:
    """Await `awaitable`, and raise a TimeoutError that names `step` if it takes too long."""
    try:
        return await asyncio.wait_for(awaitable, timeout)
    except TimeoutError as error:
        raise TimeoutError(f"{step}: timed out after {timeout}s") from error


def _bootstrap_request(endpoint: str, reliable: bool = True) -> aiocoap.Message:
    return aiocoap.Message(
        transport_tuning=aiocoap.Reliable if reliable else aiocoap.Unreliable,
        code=Code.POST,
        uri_path=("bs",),
        uri_query=(f"ep={endpoint}", f"pct={_SENML_CBOR}"),
    )


async def _request_inclusion(
    peer: CoapPeer,
    server_uri: str,
    endpoint: str,
    security_object: bytes,
    timeout: float,
) -> None:
    """Send the first bootstrap request and let the server read the certificate.

    The server never answers this first request (the capture has no reply either), so
    it runs in the background and is cancelled once the security object is read. It is
    sent as NON: an unanswered CON would hold aiocoap's one open exchange per remote
    (NSTART=1) for about 93 s and keep the next bootstrap request in the backlog.
    """
    pending = asyncio.create_task(
        peer.request(_bootstrap_request(endpoint, reliable=False), server_uri)
    )
    try:
        await _answer_security_object_read(peer, security_object, timeout)
    finally:
        pending.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pending


async def _answer_security_object_read(
    peer: CoapPeer, security_object: bytes, timeout: float
) -> None:
    incoming = await within("waiting for GET /0/0", peer.next_request(timeout), timeout)
    if incoming.message.code != Code.GET or _path(incoming) != "0/0":
        raise AssertionError(f"expected GET /0/0, got {_describe(incoming)}")
    incoming.respond(
        aiocoap.Message(
            code=Code.CONTENT, content_format=_SENML_CBOR, payload=security_object
        )
    )


async def approve_inclusion(
    events: EventSource, commands: CommandSender, endpoint: str, timeout: float
) -> None:
    """Wait for the includable_device event of `endpoint` and execute its include."""
    device_name = endpoint.removeprefix(_ENDPOINT_PREFIX)

    def is_includable_device(event: dict) -> bool:
        path = event.get("entity", {}).get("path", "")
        identifier = event.get("payload", {}).get("identifier", {}).get("vs")
        return path.startswith("includable_device/") and identifier == device_name

    event = await within(
        "waiting for the includable_device event",
        events.wait_for_event(is_includable_device, timeout),
        timeout,
    )
    instance_id = event["entity"]["path"].split("/")[1]
    response = await within(
        "inclusion approval",
        commands.send(
            "execute",
            {
                "service": "lwm2mserver",
                "path": f"includable_device/{instance_id}/include",
            },
            payload={},
        ),
        timeout,
    )
    if response.get("success") is not True:
        raise AssertionError(f"inclusion approval failed: {response}")


async def _answer_bootstrap_writes(peer: CoapPeer, timeout: float) -> None:
    """Acknowledge the server's bootstrap DELETEs and PUTs until bootstrap finish."""
    while True:
        incoming = await within(
            "waiting for bootstrap writes", peer.next_request(timeout), timeout
        )
        code = incoming.message.code
        if code == Code.DELETE:
            incoming.respond(aiocoap.Message(code=Code.DELETED))
        elif code == Code.PUT:
            incoming.respond(aiocoap.Message(code=Code.CHANGED))
        elif code == Code.POST and _path(incoming) == "bs":
            incoming.respond(aiocoap.Message(code=Code.CHANGED))
            return
        else:
            raise AssertionError(f"unexpected bootstrap request {_describe(incoming)}")


async def _register(
    peer: CoapPeer, server_uri: str, endpoint: str, timeout: float
) -> str:
    request = aiocoap.Message(
        code=Code.POST,
        uri_path=("rd",),
        uri_query=("lwm2m=1.1", f"ep={endpoint}", "lt=86400"),
        content_format=_LINK_FORMAT,
        payload=_REGISTRATION_LINKS,
    )
    response = await within("registration", peer.request(request, server_uri), timeout)
    _expect_code(response, Code.CREATED, "registration")
    return "/".join(response.opt.location_path)


def _expect_code(response: aiocoap.Message, expected: Code, what: str) -> None:
    if response.code != expected:
        raise AssertionError(f"{what}: expected {expected}, got {response.code}")


def _path(incoming: IncomingRequest) -> str:
    return "/".join(incoming.message.opt.uri_path)


def _describe(incoming: IncomingRequest) -> str:
    return f"{incoming.message.code} /{_path(incoming)}"
