# SPDX-FileCopyrightText: 2026 GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for CoAP message comparison helpers."""

import pytest
from aiocoap import Code, Message, OptionNumber, Type

from tfw.coap_compare import assert_coap_messages_equal, assert_coap_requests_match


def _message(mtype: Type, mid: int | None = None, token: bytes = b"", **fields):
    """Build a message with its mtype, mid, and token set after creation.

    Passing them to the Message constructor is deprecated in aiocoap.
    """
    message = Message(**fields)
    message.mtype = mtype
    message.mid = mid
    message.token = token
    return message


def test_matching_messages_pass():
    a = _message(Type.ACK, code=Code.CHANGED, mid=1, token=b"a")
    b = _message(Type.ACK, code=Code.CHANGED, mid=2, token=b"b")
    assert_coap_messages_equal(a, b)  # mid/token differ, nothing else does


def test_code_mismatch_reports_both_values():
    a = _message(Type.ACK, code=Code.CHANGED)
    b = _message(Type.ACK, code=Code.CONTENT)
    with pytest.raises(AssertionError, match="CHANGED.*CONTENT|CONTENT.*CHANGED"):
        assert_coap_messages_equal(a, b)


def test_ignored_option_is_not_compared():
    a = Message(code=Code.CREATED, location_path=("rd", "17"))
    b = Message(code=Code.CREATED, location_path=("rd", "0"))
    assert_coap_messages_equal(a, b, ignore_options=(OptionNumber.LOCATION_PATH,))


def test_requests_match_ignores_payload():
    a = _message(Type.CON, code=Code.PUT, uri_path=("0", "1"), payload=b"live")
    b = _message(Type.CON, code=Code.PUT, uri_path=("0", "1"), payload=b"recorded")
    assert_coap_requests_match(a, b)


def test_requests_match_reports_path_difference():
    a = Message(code=Code.DELETE, uri_path=("1",))
    b = Message(code=Code.DELETE, uri_path=("0",))
    with pytest.raises(AssertionError, match="uri_path"):
        assert_coap_requests_match(a, b)


def test_option_order_difference_fails():
    a = Message(code=Code.CONTENT, uri_path=("0", "1"))
    b = Message(code=Code.CONTENT, uri_path=("1", "0"))
    with pytest.raises(AssertionError, match="options"):
        assert_coap_messages_equal(a, b)


def test_option_count_difference_fails():
    a = Message(code=Code.CONTENT, uri_path=("a", "a"))
    b = Message(code=Code.CONTENT, uri_path=("a",))
    with pytest.raises(AssertionError, match="options"):
        assert_coap_messages_equal(a, b)


def test_ignored_option_differs_other_option_fails():
    a = Message(code=Code.CONTENT, location_path=("rd", "17"), uri_path=("different",))
    b = Message(code=Code.CONTENT, location_path=("rd", "0"), uri_path=("same",))
    with pytest.raises(AssertionError, match="options"):
        assert_coap_messages_equal(a, b, ignore_options=(OptionNumber.LOCATION_PATH,))


def test_code_none_vs_code_reports_difference():
    a = Message(code=Code.CONTENT)
    b = Message()  # code defaults to None
    with pytest.raises(AssertionError, match="code"):
        assert_coap_messages_equal(a, b)
