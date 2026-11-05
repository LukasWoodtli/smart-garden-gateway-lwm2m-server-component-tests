# SPDX-FileCopyrightText: 2026 GARDENA GmbH
# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

import errno
import socket

import pytest

from conftest import Lwm2mServer


def test_server_starts_on_loopback(lwm2m_server: Lwm2mServer):
    assert lwm2m_server.process.poll() is None

    # The UDP port must be taken by the server: binding it ourselves fails.
    with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as sock:
        with pytest.raises(OSError) as excinfo:
            sock.bind(("::", lwm2m_server.port))
        assert excinfo.value.errno == errno.EADDRINUSE
