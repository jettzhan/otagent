import pytest

from otagent.core.errors import OtagError
from otagent.core.selector import (
    parse_bacnet_selector,
    parse_modbus_selector,
    parse_s7_selector,
    validate_opcua_selector,
)


@pytest.mark.parametrize(
    "text,area,address,fc,bit",
    [
        ("hr:0", "hr", 0, 3, False),
        ("coil:3", "coil", 3, 1, True),
        ("di:5", "di", 5, 2, True),
        ("ir:2", "ir", 2, 4, False),
        ("hr:65535", "hr", 65535, 3, False),
    ],
)
def test_modbus_valid(text, area, address, fc, bit):
    sel = parse_modbus_selector(text)
    assert (sel.area, sel.address, sel.function_code, sel.is_bit) == (area, address, fc, bit)


@pytest.mark.parametrize("text", ["hr", "hr:-1", "hr:01", "40001", "hr:65536", "", "HR:1"])
def test_modbus_invalid(text):
    with pytest.raises(OtagError) as exc:
        parse_modbus_selector(text)
    assert exc.value.code == "INVALID_ARGUMENT"
    assert "hr:0" in (exc.value.hint or "")


@pytest.mark.parametrize(
    "text,area,db,offset,bit,width,kind,default_type",
    [
        ("DB1.DBD0", "DB", 1, 0, None, 32, "dword", "u32"),
        ("DB1.DBW4", "DB", 1, 4, None, 16, "word", "u16"),
        ("DB1.DBB2", "DB", 1, 2, None, 8, "byte", "u8"),
        ("DB1.DBX0.0", "DB", 1, 0, 0, 1, "bit", "bool"),
        ("DB2.DBX3.7", "DB", 2, 3, 7, 1, "bit", "bool"),
        ("M0.0", "MK", 0, 0, 0, 1, "bit", "bool"),
        ("I0.2", "PE", 0, 0, 2, 1, "bit", "bool"),
        ("Q1.0", "PA", 0, 1, 0, 1, "bit", "bool"),
        ("MB10", "MK", 0, 10, None, 8, "byte", "u8"),
        ("MW10", "MK", 0, 10, None, 16, "word", "u16"),
        ("MD10", "MK", 0, 10, None, 32, "dword", "u32"),
    ],
)
def test_s7_valid(text, area, db, offset, bit, width, kind, default_type):
    sel = parse_s7_selector(text)
    assert (sel.area, sel.db_number, sel.byte_offset, sel.bit_offset, sel.width_bits, sel.kind, sel.default_type) == (
        area, db, offset, bit, width, kind, default_type
    )


@pytest.mark.parametrize("text", ["DB1.DBD", "DB1.DBX0", "M0.8", "MW", "DB0.DBD0", "X0.0", "DB1.DBD0.0"])
def test_s7_invalid(text):
    with pytest.raises(OtagError) as exc:
        parse_s7_selector(text)
    assert exc.value.code == "INVALID_ARGUMENT"
    assert "DB1.DBD0" in (exc.value.hint or "")


def test_bacnet_valid():
    sel = parse_bacnet_selector("analog-input:1/present-value")
    assert (sel.object_type, sel.instance, sel.property) == ("analog-input", 1, "present-value")
    sel2 = parse_bacnet_selector("device:100/object-name")
    assert sel2.object_type == "device" and sel2.instance == 100


@pytest.mark.parametrize("text", ["analog-input:1", "analog-input:1/PresentValue", "nope:1/present-value", "analog-input:1/nope", "analog-input:-1/present-value"])
def test_bacnet_invalid(text):
    with pytest.raises(OtagError) as exc:
        parse_bacnet_selector(text)
    assert exc.value.code == "INVALID_ARGUMENT"


@pytest.mark.parametrize("text", ["ns=2;s=Temp", "i=2258", "ns=0;i=85", "s=Hello", "ns=3;g=09087e75-8e5e-499b-954f-f2a9603db28a"])
def test_opcua_valid(text):
    assert validate_opcua_selector(text) == text


@pytest.mark.parametrize("text", ["", "Temp", "ns=x;s=Temp", "ns=2;q=1", "ns=2;"])
def test_opcua_invalid(text):
    with pytest.raises(OtagError):
        validate_opcua_selector(text)
