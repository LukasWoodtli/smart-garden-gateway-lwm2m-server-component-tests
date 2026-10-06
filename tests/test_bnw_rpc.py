# SPDX-FileCopyrightText: 2026 GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

import json

from tfw.bnw_rpc import decode_envelope, encode_command


def test_encode_command_omits_absent_fields():
    line = encode_command(
        "execute", {"service": "lwm2mserver", "path": "includable_device/1/include"}
    )
    assert line.endswith(b"\n")
    assert json.loads(line) == [
        {
            "op": "execute",
            "entity": {"service": "lwm2mserver", "path": "includable_device/1/include"},
        }
    ]


def test_decode_envelope_returns_list_of_messages():
    line = b'[{"success":true}]\n'
    assert decode_envelope(line) == [{"success": True}]


def test_decode_envelope_real_event():
    line = (
        b'[{"op":"update","entity":{"service":"lwm2mserver","path":"includable_device/1"},'
        b'"payload":{"identifier":{"vs":"mydevice-eui64","ts":1704103200}}}]\n'
    )
    [event] = decode_envelope(line)
    assert event["entity"] == {"service": "lwm2mserver", "path": "includable_device/1"}
    assert event["payload"]["identifier"]["vs"] == "mydevice-eui64"
