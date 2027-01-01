"""Parser for protocol-specific point selectors."""

from __future__ import annotations

import re
from dataclasses import dataclass

from otagent.core.errors import OtagError

MODBUS_AREAS = {
    "coil": 1,
    "di": 2,
    "hr": 3,
    "ir": 4,
}

_MODBUS_RE = re.compile(r"^(coil|di|hr|ir):(0|[1-9][0-9]*)$")
_MODBUS_HINT = "Modbus selectors use `(coil|di|hr|ir):<0-based address>`, e.g. hr:0, coil:3, di:5, ir:2"


@dataclass(frozen=True)
class ModbusSelector:
    area: str
    address: int

    @property
    def function_code(self) -> int:
        return MODBUS_AREAS[self.area]

    @property
    def is_bit(self) -> bool:
        return self.area in ("coil", "di")


def parse_modbus_selector(text: str) -> ModbusSelector:
    match = _MODBUS_RE.match(text or "")
    if not match:
        raise OtagError("INVALID_ARGUMENT", f"invalid Modbus selector: {text!r}", hint=_MODBUS_HINT)
    area, address = match.group(1), int(match.group(2))
    if address > 65535:
        raise OtagError(
            "INVALID_ARGUMENT",
            f"Modbus address out of range: {address}",
            hint="Modbus PDU addresses are 0..65535, e.g. hr:0 or hr:65535.",
        )
    return ModbusSelector(area=area, address=address)


@dataclass(frozen=True)
class S7Selector:
    area: str          # DB, MK, PE, PA
    db_number: int
    byte_offset: int
    bit_offset: int | None
    width_bits: int    # 1, 8, 16, 32
    kind: str          # bit, byte, word, dword

    @property
    def default_type(self) -> str:
        return {"bit": "bool", "byte": "u8", "word": "u16", "dword": "u32"}[self.kind]

    @property
    def default_count(self) -> int:
        return 1


_S7_DB_RE = re.compile(r"^DB([0-9]+)\.(DBX|DBB|DBW|DBD)([0-9]+)(?:\.([0-7]))?$")
_S7_MIQ_BIT_RE = re.compile(r"^([MIQ])([0-9]+)\.([0-7])$")
_S7_MIQ_BYTE_RE = re.compile(r"^([MIQ])(B|W|D)([0-9]+)$")
_S7_HINT = (
    "S7 selectors use absolute addresses: DB1.DBD0, DB1.DBW4, DB1.DBB2, DB1.DBX0.0, "
    "M0.0, MB0, MW10, MD0, I0.0, Q0.0"
)


def parse_s7_selector(text: str) -> S7Selector:
    text = text or ""
    match = _S7_DB_RE.match(text)
    if match:
        db_number = int(match.group(1))
        if db_number < 1:
            raise OtagError("INVALID_ARGUMENT", f"invalid S7 data block number: {text!r}", hint=_S7_HINT)
        token = match.group(2)
        offset = int(match.group(3))
        bit = match.group(4)
        if token == "DBX":
            if bit is None:
                raise OtagError("INVALID_ARGUMENT", f"invalid S7 bit address: {text!r}", hint=_S7_HINT)
            return S7Selector("DB", db_number, offset, int(bit), 1, "bit")
        if bit is not None:
            raise OtagError("INVALID_ARGUMENT", f"invalid S7 address: {text!r}", hint=_S7_HINT)
        kind, width = {"DBB": ("byte", 8), "DBW": ("word", 16), "DBD": ("dword", 32)}[token]
        return S7Selector("DB", db_number, offset, None, width, kind)

    match = _S7_MIQ_BIT_RE.match(text)
    if match:
        area = {"M": "MK", "I": "PE", "Q": "PA"}[match.group(1)]
        return S7Selector(area, 0, int(match.group(2)), int(match.group(3)), 1, "bit")

    match = _S7_MIQ_BYTE_RE.match(text)
    if match:
        area = {"M": "MK", "I": "PE", "Q": "PA"}[match.group(1)]
        kind, width = {"B": ("byte", 8), "W": ("word", 16), "D": ("dword", 32)}[match.group(2)]
        return S7Selector(area, 0, int(match.group(3)) or 0, None, width, kind)

    raise OtagError("INVALID_ARGUMENT", f"invalid S7 selector: {text!r}", hint=_S7_HINT)


S7_AREA_ENUM = {"DB": 0, "MK": 0, "PE": 0, "PA": 0}  # db number carried separately

@dataclass(frozen=True)
class BacnetSelector:
    object_type: str      # kebab-case, e.g. analog-input
    instance: int
    property: str         # kebab-case, e.g. present-value


_BACNET_RE = re.compile(r"^([a-z][a-z0-9-]*):([0-9]+)/([a-z][a-z0-9-]*)$")
_BACNET_HINT = (
    "BACnet selectors use <object-type>:<instance>/<property>, e.g. analog-input:1/present-value, device:100/object-name"
)


def kebab_to_camel(name: str) -> str:
    parts = name.split("-")
    return parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:])


def parse_bacnet_selector(text: str) -> BacnetSelector:
    match = _BACNET_RE.match(text or "")
    if not match:
        raise OtagError("INVALID_ARGUMENT", f"invalid BACnet selector: {text!r}", hint=_BACNET_HINT)
    obj_type, instance, prop = match.group(1), int(match.group(2)), match.group(3)
    if obj_type not in BACNET_OBJECT_TYPES:
        raise OtagError(
            "INVALID_ARGUMENT",
            f"unknown BACnet object type: {obj_type!r}",
            hint="Standard object types: " + ", ".join(sorted(BACNET_OBJECT_TYPES)) + f". {_BACNET_HINT}",
        )
    if instance > 4194303:
        raise OtagError("INVALID_ARGUMENT", f"BACnet instance out of range: {instance}", hint=_BACNET_HINT)
    if prop not in BACNET_PROPERTIES:
        raise OtagError(
            "INVALID_ARGUMENT",
            f"unknown BACnet property: {prop!r}",
            hint="Standard properties: " + ", ".join(sorted(BACNET_PROPERTIES)) + f". {_BACNET_HINT}",
        )
    return BacnetSelector(object_type=obj_type, instance=instance, property=prop)


BACNET_OBJECT_TYPES = {
    "analog-input", "analog-output", "analog-value",
    "binary-input", "binary-output", "binary-value",
    "multi-state-input", "multi-state-output", "multi-state-value",
    "device", "calendar", "command", "file", "group", "loop",
    "notification-class", "program", "schedule", "trend-log",
}

BACNET_PROPERTIES = {
    "present-value", "object-name", "object-identifier", "object-type", "description",
    "units", "status-flags", "reliability", "out-of-service", "event-state",
    "priority-array", "relinquish-default", "number-of-states", "state-text",
    "vendor-name", "vendor-identifier", "model-name", "firmware-revision",
    "application-software-version", "protocol-version", "protocol-revision",
    "max-apdu-length-accepted", "segmentation-supported", "object-list",
    "polarity", "device-type", "system-status", "location", "serial-number",
    "active-text", "inactive-text", "min-pres-value", "max-pres-value",
    "resolution", "precision", "high-limit", "low-limit",
}

_OPCUA_RE = re.compile(r"^(ns=[0-9]+;)?(i=[0-9]+|s=.*|g=[0-9a-fA-F-]+|b=.*)$")


def validate_opcua_selector(text: str) -> str:
    text = text or ""
    if not _OPCUA_RE.match(text):
        raise OtagError(
            "INVALID_ARGUMENT",
            f"invalid OPC UA NodeId: {text!r}",
            hint="OPC UA selectors are NodeId strings, e.g. \"ns=2;s=Temp\", i=2258",
        )
    return text
