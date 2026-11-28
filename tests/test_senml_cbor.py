# SPDX-FileCopyrightText: GARDENA GmbH
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unit tests for the SenML-CBOR encoder."""

from tfw.senml_cbor import encode_senml


def test_encode_senml_matches_rfc8949_bytes():
    expected = bytes.fromhex(
        "81a32168" + b"/3303/0/".hex() + "0064" + b"5700".hex() + "0215"
    )
    assert encode_senml([{"bn": "/3303/0/", "n": "5700", "v": 21}]) == expected


def test_encode_senml_encodes_text_bool_bytes_and_float():
    data = encode_senml(
        [
            {"n": "/1/0/1", "vs": "a"},
            {"n": "/1/0/2", "vb": True},
            {"n": "/1/0/3", "vd": b"\x01"},
            {"n": "/1/0/4", "v": 1.5},
        ]
    )
    assert data[0] == 0x84  # array of 4 records
