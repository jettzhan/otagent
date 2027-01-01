"""Byte-level codec shared by register/byte-oriented protocols (Modbus, S7)."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

TYPES = ("bool", "u8", "i8", "u16", "i16", "u32", "i32", "u64", "i64", "f32", "f64", "string", "raw")

# width in bytes
TYPE_WIDTH = {
    "bool": 1,
    "u8": 1,
    "i8": 1,
    "u16": 2,
    "i16": 2,
    "u32": 4,
    "i32": 4,
    "u64": 8,
    "i64": 8,
    "f32": 4,
    "f64": 8,
}

STRUCT_FORMATS = {
    "u8": ">B",
    "i8": ">b",
    "u16": ">H",
    "i16": ">h",
    "u32": ">I",
    "i32": ">i",
    "u64": ">Q",
    "i64": ">q",
    "f32": ">f",
    "f64": ">d",
}

FLOAT_TYPES = {"f32", "f64"}
LAYOUTS = ("abcd", "cdab", "badc", "dcba")
JS_SAFE_INT = 2**53 - 1
MAX_UNSIGNED_64 = 2**64 - 1
MIN_SIGNED_64 = -(2**63)
MAX_SIGNED_64 = 2**63 - 1


def layout_orders(layout: str) -> tuple[bool, bool]:
    """Return (byte_little, word_little) for a classic layout name."""
    mapping = {
        "abcd": (False, False),
        "cdab": (False, True),
        "badc": (True, False),
        "dcba": (True, True),
    }
    if layout not in mapping:
        raise ValueError(f"invalid layout: {layout}")
    return mapping[layout]


def resolve_orders(
    byte_order: str | None = None,
    word_order: str | None = None,
    layout: str | None = None,
) -> tuple[bool, bool]:
    """Resolve byte/word order flags into (byte_little, word_little)."""
    if layout is not None and (byte_order is not None or word_order is not None):
        raise ValueError("--layout is mutually exclusive with --byte-order/--word-order")
    if layout is not None:
        return layout_orders(layout)
    byte_order = byte_order or "big"
    word_order = word_order or "big"
    if byte_order not in ("big", "little"):
        raise ValueError(f"invalid byte order: {byte_order}")
    if word_order not in ("big", "little"):
        raise ValueError(f"invalid word order: {word_order}")
    return byte_order == "little", word_order == "little"


@dataclass(frozen=True)
class CodecOptions:
    byte_order: str | None = None
    word_order: str | None = None
    layout: str | None = None

    @property
    def orders(self) -> tuple[bool, bool]:
        return resolve_orders(self.byte_order, self.word_order, self.layout)


def _swap_pairs(data: bytearray) -> None:
    for i in range(0, len(data) - 1, 2):
        data[i], data[i + 1] = data[i + 1], data[i]


def _swap_words(data: bytearray) -> None:
    words = [data[i : i + 2] for i in range(0, len(data), 2)]
    words.reverse()
    data[:] = b"".join(words)


def wire_to_canonical(wire: bytes, byte_little: bool, word_little: bool) -> bytes:
    """Convert wire-ordered bytes into canonical big-endian value bytes."""
    data = bytearray(wire)
    if byte_little:
        _swap_pairs(data)
    if word_little:
        _swap_words(data)
    return bytes(data)


def canonical_to_wire(canonical: bytes, byte_little: bool, word_little: bool) -> bytes:
    """Convert canonical big-endian value bytes into wire order."""
    data = bytearray(canonical)
    if word_little:
        _swap_words(data)
    if byte_little:
        _swap_pairs(data)
    return bytes(data)


def bytes_to_registers(data: bytes) -> list[int]:
    if len(data) % 2:
        raise ValueError("register data must have even length")
    return [struct.unpack(">H", data[i : i + 2])[0] for i in range(0, len(data), 2)]


def registers_to_bytes(registers: list[int]) -> bytes:
    return b"".join(struct.pack(">H", int(r) & 0xFFFF) for r in registers)


def element_count_for_type(type_name: str, count: int, opts: CodecOptions) -> int:
    """Number of 16-bit registers needed for `count` elements of `type_name`."""
    if type_name in ("string", "raw"):
        return (count + 1) // 2
    if type_name == "bool":
        return 1
    width = TYPE_WIDTH[type_name]
    return (width * count + 1) // 2


def decode_value(raw: bytes, type_name: str, count: int = 1, opts: CodecOptions | None = None):
    """Decode raw wire bytes to a JSON-ready value.

    Returns (value, uncertain: bool).
    """
    opts = opts or CodecOptions()
    byte_little, word_little = opts.orders
    if type_name == "string":
        raw_bytes = raw[:count] if count else raw
        text = raw_bytes.decode("utf-8", errors="replace")
        uncertain = "\ufffd" in text
        return text, uncertain
    if type_name == "raw":
        raw_bytes = raw[:count] if count else raw
        return raw_bytes.hex(), False
    if type_name == "bool":
        # bit values are normally handled by the protocol adapter; byte bool = truthiness
        return bool(raw[0]) if raw else False, False
    fmt = STRUCT_FORMATS.get(type_name)
    if fmt is None:
        raise ValueError(f"unsupported type: {type_name}")
    width = TYPE_WIDTH[type_name]
    need = width * count
    if len(raw) < need:
        raise ValueError(f"not enough data: need {need} bytes for {count}x{type_name}, got {len(raw)}")
    values = []
    for i in range(count):
        chunk = wire_to_canonical(raw[i * width : (i + 1) * width], byte_little, word_little)
        values.append(struct.unpack(fmt, chunk)[0])
    return (values[0] if count == 1 else values), False


def _pack_one(value, type_name: str) -> bytes:
    fmt = STRUCT_FORMATS.get(type_name)
    if fmt is None:
        raise ValueError(f"unsupported type: {type_name}")
    if type_name in FLOAT_TYPES:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"value {value!r} is not a number for {type_name}")
        value = float(value)
    else:
        if isinstance(value, bool):
            value = int(value)
        if not isinstance(value, int):
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            else:
                raise ValueError(f"value {value!r} is not an integer for {type_name}")
    try:
        return struct.pack(fmt, value)
    except (struct.error, OverflowError) as exc:
        raise ValueError(f"value {value!r} out of range for {type_name}") from exc


def encode_value(value, type_name: str, count: int = 1, opts: CodecOptions | None = None) -> bytes:
    """Encode a JSON value into wire bytes."""
    opts = opts or CodecOptions()
    byte_little, word_little = opts.orders
    if type_name in ("string", "raw"):
        if type_name == "string":
            if not isinstance(value, str):
                value = str(value)
            data = value.encode("utf-8")
        else:
            if not isinstance(value, str):
                raise ValueError("raw value must be a hex string")
            try:
                data = bytes.fromhex(value)
            except ValueError as exc:
                raise ValueError("raw value must be a hex string") from exc
        if count and len(data) > count:
            raise ValueError(f"value length {len(data)} exceeds count {count}")
        if count:
            data = data + b"\x00" * (count - len(data))
        return data
    if type_name == "bool":
        return bytes([1 if value else 0])
    values = value if isinstance(value, list) else [value]
    if isinstance(value, list) and count == 1 and len(values) == 1:
        values = value
    if len(values) != count:
        raise ValueError(f"expected {count} values, got {len(values)}")
    out = bytearray()
    for item in values:
        canonical = _pack_one(item, type_name)
        out.extend(canonical_to_wire(canonical, byte_little, word_little))
    return bytes(out)


def contains_nonfinite(value) -> bool:
    if isinstance(value, float):
        return math.isnan(value) or math.isinf(value)
    if isinstance(value, list):
        return any(contains_nonfinite(v) for v in value)
    return False


def json_number(value):
    """Apply the JSON number convention: big 64-bit ints become strings."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and abs(value) > JS_SAFE_INT:
        return str(value)
    if isinstance(value, list):
        return [json_number(v) for v in value]
    return value


def values_equal(expected, actual) -> bool:
    """Type-aware equality used by --verify."""
    if contains_nonfinite(expected) or contains_nonfinite(actual):
        return False
    if isinstance(expected, list) or isinstance(actual, list):
        if not (isinstance(expected, list) and isinstance(actual, list)):
            return False
        return len(expected) == len(actual) and all(values_equal(e, a) for e, a in zip(expected, actual))
    if isinstance(expected, bool) or isinstance(actual, bool):
        return isinstance(expected, bool) and isinstance(actual, bool) and expected == actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return float(expected) == float(actual)
    if isinstance(expected, str) and isinstance(actual, str):
        return expected == actual
    return expected == actual
