# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A minimal SenML-CBOR encoder, enough to play a device that answers LwM2M reads."""

import struct

#: SenML labels and their CBOR integer keys (RFC 8428). "vlo" is a text key (LwM2M object link).
_LABEL_KEYS: dict[str, int | str] = {
    "bn": -2,
    "n": 0,
    "v": 2,
    "vs": 3,
    "vb": 4,
    "vd": 8,
    "vlo": "vlo",
}

_MAJOR_UNSIGNED = 0
_MAJOR_NEGATIVE = 1
_MAJOR_BYTES = 2
_MAJOR_TEXT = 3
_MAJOR_ARRAY = 4
_MAJOR_MAP = 5
_MAJOR_SIMPLE = 7


def encode_senml(records: list[dict]) -> bytes:
    """Encode SenML records (dicts keyed by SenML label) as a CBOR array of maps."""
    return _head(_MAJOR_ARRAY, len(records)) + b"".join(
        _encode_record(r) for r in records
    )


def _encode_record(record: dict) -> bytes:
    entries = b"".join(
        _encode(_LABEL_KEYS[label]) + _encode(value) for label, value in record.items()
    )
    return _head(_MAJOR_MAP, len(record)) + entries


def _head(major: int, argument: int) -> bytes:
    initial = major << 5
    if argument < 24:
        return bytes([initial | argument])
    for additional, size in ((24, 1), (25, 2), (26, 4), (27, 8)):
        if argument < 1 << (8 * size):
            return bytes([initial | additional]) + argument.to_bytes(size, "big")
    raise ValueError(f"CBOR argument too large: {argument}")


def _encode(value: bool | float | str | bytes) -> bytes:
    if isinstance(value, bool):
        return bytes([(_MAJOR_SIMPLE << 5) | (21 if value else 20)])
    if isinstance(value, int):
        if value >= 0:
            return _head(_MAJOR_UNSIGNED, value)
        return _head(_MAJOR_NEGATIVE, -1 - value)
    if isinstance(value, float):
        return bytes([(_MAJOR_SIMPLE << 5) | 27]) + struct.pack(">d", value)
    if isinstance(value, str):
        text = value.encode()
        return _head(_MAJOR_TEXT, len(text)) + text
    if isinstance(value, bytes):
        return _head(_MAJOR_BYTES, len(value)) + value
    raise TypeError(f"Cannot encode {type(value).__name__} as CBOR")
