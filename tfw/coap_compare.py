# SPDX-FileCopyrightText: 2026 GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Comparison helpers for CoAP messages in tests."""

from aiocoap import Message


def assert_coap_messages_equal(
    actual: Message, expected: Message, ignore_options: tuple[int, ...] = ()
) -> None:
    """Compare two CoAP messages, ignoring message ID and token.

    Raises AssertionError with all differences listed.
    """
    differences = _header_differences(actual, expected)

    # Compare payload
    if actual.payload != expected.payload:
        differences.append(
            f"payload: expected {expected.payload!r}, got {actual.payload!r}"
        )

    # Compare options (as normalized list of (number, value) pairs)
    actual_options = _options(actual, ignore_options)
    expected_options = _options(expected, ignore_options)
    if actual_options != expected_options:
        differences.append(
            f"options: expected {expected_options}, got {actual_options}"
        )

    _raise_if_any(differences)


def assert_coap_requests_match(actual: Message, expected: Message) -> None:
    """Compare two CoAP requests, ignoring payload.

    Compares mtype, code, uri_path, uri_query, and content_format.
    Raises AssertionError with all differences listed.
    """
    differences = _header_differences(actual, expected)

    # Compare uri_path
    if actual.opt.uri_path != expected.opt.uri_path:
        differences.append(
            f"uri_path: expected {expected.opt.uri_path}, got {actual.opt.uri_path}"
        )

    # Compare uri_query
    if actual.opt.uri_query != expected.opt.uri_query:
        differences.append(
            f"uri_query: expected {expected.opt.uri_query}, got {actual.opt.uri_query}"
        )

    # Compare content_format
    if actual.opt.content_format != expected.opt.content_format:
        differences.append(
            f"content_format: expected {expected.opt.content_format}, got {actual.opt.content_format}"
        )

    _raise_if_any(differences)


def _header_differences(actual: Message, expected: Message) -> list[str]:
    """List the differences in mtype and code."""
    differences: list[str] = []
    if actual.mtype != expected.mtype:
        differences.append(f"mtype: expected {expected.mtype}, got {actual.mtype}")
    if actual.code != expected.code:
        differences.append(
            f"code: expected {_code_name(expected)}, got {_code_name(actual)}"
        )
    return differences


def _options(
    message: Message, ignore_options: tuple[int, ...]
) -> list[tuple[int, object]]:
    return [
        (opt.number, opt.value)
        for opt in message.opt.option_list()
        if opt.number not in ignore_options
    ]


def _code_name(message: Message) -> str | None:
    return message.code.name if message.code is not None else None


def _raise_if_any(differences: list[str]) -> None:
    if differences:
        raise AssertionError("\n".join(differences))
