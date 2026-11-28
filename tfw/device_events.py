# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Names and helpers shared by the tests that check the events and answers of the server."""

from tfw.inclusion import TEST_DEVICE_ENDPOINT

DEVICE_NAME = TEST_DEVICE_ENDPOINT.removeprefix("urn:dev:sg:")
URN = "urn:oma:lwm2m:x:32765:0.0"


def strip_ts(payload):
    """Remove every "ts" key (the server time) at any depth."""
    if isinstance(payload, dict):
        return {k: strip_ts(v) for k, v in payload.items() if k != "ts"}
    if isinstance(payload, list):
        return [strip_ts(v) for v in payload]
    return payload
