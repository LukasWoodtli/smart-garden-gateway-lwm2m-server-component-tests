# SPDX-FileCopyrightText: 2026 GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

import asyncio
import contextlib

import aiocoap
import pytest

from tfw.coap_peer import CoapPeer

#: aiocoap's own default for how long it waits before sending an empty ACK while a
#: response is not ready yet (see aiocoap.numbers.constants.EMPTY_ACK_DELAY). Tests that
#: check cleanup after an unanswered request wait past this to catch a stray timer.
_EMPTY_ACK_DELAY = 0.1


def _start_unanswered_request(device: CoapPeer, server: CoapPeer) -> asyncio.Task:
    host, port = server.address
    return asyncio.create_task(
        device.request(
            aiocoap.Message(code=aiocoap.Code.GET, uri_path=("0", "0")),
            f"coap://[{host}]:{port}",
        )
    )


async def test_peer_receives_a_request_and_answers_it():
    async with CoapPeer() as device, CoapPeer() as server:
        host, port = server.address
        pending = asyncio.create_task(
            device.request(
                aiocoap.Message(code=aiocoap.Code.GET, uri_path=("0", "0")),
                f"coap://[{host}]:{port}",
            )
        )
        incoming = await server.next_request()
        assert incoming.message.opt.uri_path == ("0", "0")
        incoming.respond(aiocoap.Message(code=aiocoap.Code.CONTENT, payload=b"x"))
        response = await pending
    assert response.code == aiocoap.Code.CONTENT
    assert response.payload == b"x"


async def test_request_leaves_the_callers_message_unchanged():
    message = aiocoap.Message(code=aiocoap.Code.GET, uri_path=("0", "0"))
    async with CoapPeer() as device, CoapPeer() as server:
        host, port = server.address
        pending = asyncio.create_task(
            device.request(message, f"coap://[{host}]:{port}")
        )
        incoming = await server.next_request()
        incoming.respond(aiocoap.Message(code=aiocoap.Code.CONTENT))
        await pending
    assert message.remote is None
    assert message.opt.uri_host is None
    assert message.opt.uri_port is None
    assert message.opt.uri_path == ("0", "0")


async def test_next_request_times_out():
    async with CoapPeer() as peer:
        with pytest.raises(TimeoutError):
            await peer.next_request(timeout=0.2)


async def test_unanswered_request_does_not_raise_in_the_event_loop_at_exit():
    loop = asyncio.get_running_loop()
    loop_exceptions = []
    loop.set_exception_handler(lambda loop, context: loop_exceptions.append(context))
    try:
        async with CoapPeer() as device, CoapPeer() as server:
            pending = _start_unanswered_request(device, server)
            await server.next_request()
            # Deliberately leave the request unanswered and tear down both peers; a test
            # whose assertion fails between receiving a request and answering it must not
            # bury that failure under an unrelated traceback from the event loop.
            pending.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await pending
        await asyncio.sleep(_EMPTY_ACK_DELAY * 3)
    finally:
        loop.set_exception_handler(None)
    assert loop_exceptions == []


async def test_respond_after_peer_closed_raises_a_clear_error():
    async with CoapPeer() as device, CoapPeer() as server:
        pending = _start_unanswered_request(device, server)
        incoming = await server.next_request()
        pending.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pending
    # Both peers are closed now; CoapPeer already answered `incoming` on its own during
    # __aexit__, so answering it again must fail clearly instead of raising
    # asyncio.InvalidStateError from inside aiocoap.
    with pytest.raises(RuntimeError, match="0/0"):
        incoming.respond(aiocoap.Message(code=aiocoap.Code.CONTENT, payload=b"late"))


async def test_respond_twice_raises_a_clear_error():
    async with CoapPeer() as device, CoapPeer() as server:
        pending = _start_unanswered_request(device, server)
        incoming = await server.next_request()
        incoming.respond(aiocoap.Message(code=aiocoap.Code.CONTENT, payload=b"x"))
        with pytest.raises(RuntimeError, match="0/0"):
            incoming.respond(aiocoap.Message(code=aiocoap.Code.CONTENT, payload=b"y"))
        await pending
