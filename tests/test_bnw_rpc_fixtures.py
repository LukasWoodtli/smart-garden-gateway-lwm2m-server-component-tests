# SPDX-FileCopyrightText: 2026 GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests that exercise the bnw_command_client and bnw_event_client fixtures end to end."""


async def test_bnw_command_client_reports_no_such_includable_device(
    lwm2m_server, bnw_command_client
):
    response = await bnw_command_client.send(
        "execute", {"service": "lwm2mserver", "path": "includable_device/999/include"}
    )
    assert response["success"] is False
