# SPDX-FileCopyrightText: 2026 GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A scripted CoAP peer: one socket that both sends requests and answers requests from a remote."""

import asyncio
import socket
from typing import Self

import aiocoap
from aiocoap import resource

#: How long __aexit__ waits, after answering any request a test never responded to, before
#: it shuts the context down. aiocoap only cancels its own EMPTY_ACK_DELAY timer for a
#: request once it actually sends that request's response (see messagemanager.py's
#: send_message popping _piggyback_opportunities); this delay gives the event loop time to
#: run that send before the transport closes, so the timer cannot later fire on a closed
#: socket.
_SHUTDOWN_FLUSH_DELAY = 0.05


def _free_udp_port(bind_host: str) -> int:
    """Return a UDP port that is free right now on `bind_host`.

    aiocoap resolves ``bind=(host, 0)`` to a random port internally, but offers no public
    way to read back which port the OS picked. Probing a free port ourselves, the same way
    ``conftest._free_udp_port`` does, lets us bind aiocoap to a port we already know.
    """
    family = socket.AF_INET6 if ":" in bind_host else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.bind((bind_host, 0))
        return sock.getsockname()[1]


class IncomingRequest:
    """A request a :class:`CoapPeer` received, waiting for a reply via :meth:`respond`."""

    def __init__(
        self, message: aiocoap.Message, future: "asyncio.Future[aiocoap.Message]"
    ):
        self.message = message
        self._future = future

    def respond(self, response: aiocoap.Message) -> None:
        """Send `response` back as the answer to this request.

        Raises RuntimeError if this request was already answered, including by the
        owning CoapPeer answering it on its own at shutdown (see CoapPeer.__aexit__).
        """
        if self._future.done():
            path = "/".join(self.message.opt.uri_path)
            raise RuntimeError(
                f"cannot respond to /{path}: it was already answered, or its CoapPeer "
                "already shut down"
            )
        self._future.set_result(response)


class _CatchAllResource(resource.Resource):
    """Queues every incoming request instead of answering it right away.

    This lets a test receive the request with :meth:`CoapPeer.next_request` and answer it
    whenever it is ready to, instead of answering inline in `render`.
    """

    def __init__(
        self,
        queue: "asyncio.Queue[tuple[aiocoap.Message, asyncio.Future]]",
        in_flight: list[tuple[aiocoap.Message, asyncio.Future]],
    ):
        super().__init__()
        self._queue = queue
        self._in_flight = in_flight

    async def needs_blockwise_assembly(self, request: aiocoap.Message) -> bool:
        # This resource answers whole requests as-is; it must not ask aiocoap to
        # assemble or split blocks, which would delay or alter plain requests.
        return False

    async def render(self, request: aiocoap.Message) -> aiocoap.Message:
        future: asyncio.Future[aiocoap.Message] = (
            asyncio.get_running_loop().create_future()
        )
        # Tracked so CoapPeer.__aexit__ can answer this request too, if the caller never
        # does, whether or not next_request() ever picked it up from the queue below.
        self._in_flight.append((request, future))
        await self._queue.put((request, future))
        return await future


class CoapPeer:
    """A scripted device-side CoAP endpoint: sends requests and answers a remote's requests.

    Both directions share one UDP socket, so a remote always sees requests from this peer
    coming from the same source address and port.
    """

    def __init__(self, bind_host: str = "::1"):
        self.bind_host = bind_host
        self._context: aiocoap.Context | None = None
        self._port: int | None = None
        self._queue: asyncio.Queue[tuple[aiocoap.Message, asyncio.Future]] = (
            asyncio.Queue()
        )
        self._in_flight: list[tuple[aiocoap.Message, asyncio.Future]] = []

    async def __aenter__(self) -> Self:
        self._port = _free_udp_port(self.bind_host)
        self._context = await aiocoap.Context.create_server_context(
            _CatchAllResource(self._queue, self._in_flight),
            bind=(self.bind_host, self._port),
        )
        return self

    async def __aexit__(self, *exc) -> None:
        assert self._context is not None
        unanswered = [
            future for _request, future in self._in_flight if not future.done()
        ]
        for future in unanswered:
            # A caller that never called respond() still needs an answer, both so the
            # remote is not left hanging and so aiocoap sends it before shutdown cancels
            # the per-request EMPTY_ACK_DELAY timer below (see _SHUTDOWN_FLUSH_DELAY).
            future.set_result(aiocoap.Message(code=aiocoap.Code.SERVICE_UNAVAILABLE))
        if unanswered:
            await asyncio.sleep(_SHUTDOWN_FLUSH_DELAY)
        await self._context.shutdown()
        self._context = None

    @property
    def address(self) -> tuple[str, int]:
        assert self._port is not None
        return (self.bind_host, self._port)

    async def request(
        self, message: aiocoap.Message, remote_uri: str
    ) -> aiocoap.Message:
        """Send `message` to `remote_uri`, keeping the Uri-Path and Uri-Query it already has.

        This sends a copy, so the caller's `message` stays unchanged.
        """
        assert self._context is not None
        message = message.copy()
        uri_path = message.opt.uri_path
        uri_query = message.opt.uri_query
        # set_request_uri() overwrites uri_path/uri_query from remote_uri's (empty) path,
        # so put the original ones back once it has set the remote host and port.
        message.set_request_uri(remote_uri)
        message.opt.uri_path = uri_path
        message.opt.uri_query = uri_query
        return await self._context.request(message).response

    async def next_request(self, timeout: float = 5.0) -> IncomingRequest:
        """Return the next request a remote sent to this peer.

        Raises TimeoutError if no request arrives within `timeout` seconds.
        """
        try:
            message, future = await asyncio.wait_for(self._queue.get(), timeout=timeout)
        except TimeoutError:
            raise TimeoutError(f"no request arrived within {timeout}s") from None
        return IncomingRequest(message=message, future=future)
