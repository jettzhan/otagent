import math

import pytest

from otagent.core.codec import (
    CodecOptions,
    bytes_to_registers,
    contains_nonfinite,
    decode_value,
    encode_value,
    json_number,
    registers_to_bytes,
    resolve_orders,
    values_equal,
)


def test_layouts_encode_decode():
    # 25.5 f32 canonical big-endian bytes: 41 cc 00 00
    expected = {
        "abcd": "41cc0000",
        "cdab": "000041cc",   # word swap (CDAB)
        "badc": "cc410000",   # byte swap within each word (BADC)
        "dcba": "0000cc41",   # full reverse (DCBA)
    }
    for layout, wire_hex in expected.items():
        opts = CodecOptions(layout=layout)
        raw = encode_value(25.5, "f32", 1, opts)
        assert raw.hex() == wire_hex, layout
        value, uncertain = decode_value(raw, "f32", 1, opts)
        assert value == pytest.approx(25.5)
        assert not uncertain
    # decode from an explicitly wire-ordered value
    assert decode_value(bytes.fromhex("000041cc"), "f32", 1, CodecOptions(layout="cdab"))[0] == pytest.approx(25.5)


def test_layout_mutual_exclusion():
    with pytest.raises(ValueError):
        resolve_orders("big", None, "abcd")
    with pytest.raises(ValueError):
        resolve_orders("middle", None, None)


@pytest.mark.parametrize(
    "type_name,value,count,expected_hex",
    [
        ("u16", 230, 1, "00e6"),
        ("i16", -1234, 1, "fb2e"),
        ("u32", 1000000, 1, "000f4240"),
        ("i32", 42, 1, "0000002a"),
        ("f32", 25.5, 1, "41cc0000"),
        ("f64", 3.141592653589793, 1, "400921fb54442d18"),
        ("u16", [1, 2], 2, "00010002"),
    ],
)
def test_encode_decode_numeric(type_name, value, count, expected_hex):
    opts = CodecOptions()
    raw = encode_value(value, type_name, count, opts)
    assert raw.hex() == expected_hex
    decoded, uncertain = decode_value(raw, type_name, count, opts)
    assert not uncertain
    assert decoded == value or (isinstance(value, float) and decoded == pytest.approx(value))


def test_string_and_raw():
    raw = encode_value("abc", "string", 5)
    assert raw == b"abc\x00\x00"
    value, uncertain = decode_value(raw, "string", 5)
    assert value == "abc\x00\x00" and not uncertain
    value, uncertain = decode_value(b"\xff\xfe", "string", 2)
    assert uncertain
    assert decode_value(bytes.fromhex("0a0b"), "raw", 2) == ("0a0b", False)


def test_string_too_long_and_range_errors():
    with pytest.raises(ValueError):
        encode_value("abcdef", "string", 3)
    with pytest.raises(ValueError):
        encode_value(70000, "u16", 1)
    with pytest.raises(ValueError):
        encode_value([1, 2, 3], "u16", 2)
    with pytest.raises(ValueError):
        encode_value("zz", "raw", 1)


def test_register_helpers():
    regs = bytes_to_registers(bytes.fromhex("41cc0000"))
    assert regs == [0x41CC, 0x0000]
    assert registers_to_bytes(regs).hex() == "41cc0000"


def test_json_number_and_nonfinite():
    assert json_number(5) == 5
    assert json_number(2**53) == str(2**53)
    assert json_number(2**53 - 1) == 2**53 - 1
    assert contains_nonfinite(float("nan"))
    assert contains_nonfinite([1.0, float("inf")])
    nan_raw = encode_value(float("nan"), "f32", 1)
    val, _ = decode_value(nan_raw, "f32", 1)
    assert math.isnan(val)


def test_values_equal():
    assert values_equal(25.5, 25.5)
    assert values_equal(42, 42.0)
    assert values_equal([1, 2], [1, 2])
    assert not values_equal([1], [1, 2])
    assert not values_equal(True, 1)
    assert not values_equal(float("nan"), float("nan"))
    assert values_equal("abc", "abc")
