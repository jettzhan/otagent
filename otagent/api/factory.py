"""Lazy adapter factory — the only place that imports concrete protocol modules."""

from __future__ import annotations

import importlib
from typing import Type

from otagent.api.errors import ApiError
from otagent.api.interfaces import ProtocolAdapter

_MODULES = {
    "modbus": "otagent.protocols.modbus",
    "opcua": "otagent.protocols.opcua",
    "bacnet": "otagent.protocols.bacnet",
    "s7": "otagent.protocols.s7",
}

_CLASSES = {
    "modbus": "ModbusAdapter",
    "opcua": "OpcUaAdapter",
    "bacnet": "BacnetAdapter",
    "s7": "S7Adapter",
}

_CACHE: dict[str, ProtocolAdapter] = {}


def get_adapter(protocol: str) -> ProtocolAdapter:
    if protocol in _CACHE:
        return _CACHE[protocol]
    module_name = _MODULES.get(protocol)
    if module_name is None:
        raise ApiError("UNSUPPORTED", f"unknown protocol: {protocol}")
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise ApiError(
            "UNSUPPORTED",
            f"protocol driver for {protocol} is not installed: {exc}",
            hint=f"Install the optional dependency for {protocol}.",
        ) from exc
    adapter_cls: Type[ProtocolAdapter] = getattr(module, _CLASSES[protocol])
    adapter = adapter_cls()
    _CACHE[protocol] = adapter
    return adapter
