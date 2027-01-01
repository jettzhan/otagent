"""OPC UA protocol adapter built on asyncua (one-shot session)."""

from __future__ import annotations

import asyncio
import json
import math
import time
from typing import Any, AsyncIterator
from urllib.parse import urlparse

from otagent.api.errors import ApiError, UnsupportedCapability
from otagent.api.interfaces import ProtocolAdapter, ProtocolSession
from otagent.api.models import (
    BrowseItem,
    BrowseOptions,
    BrowsePage,
    CallOptions,
    CallOutput,
    DiscoverOptions,
    DiscoverResult,
    Identity,
    PointError,
    PointResult,
    PointSpec,
    ProbeResult,
    ReadOptions,
    Target,
    WatchOptions,
    WatchSample,
    WriteItem,
    WriteOptions,
    WriteResult,
)
from otagent.core.codec import JS_SAFE_INT, contains_nonfinite, json_number, values_equal
from otagent.core.errors import OtagError
from otagent.core.selector import validate_opcua_selector
from otagent.core.util import now_iso, to_iso

_ATTRIBUTES = {
    "Value": "Value",
    "DisplayName": "DisplayName",
    "Description": "Description",
    "DataType": "DataType",
    "NodeClass": "NodeClass",
    "BrowseName": "BrowseName",
    "AccessLevel": "AccessLevel",
    "StatusCode": "StatusCode",
}

_BUILTIN_IDS = {
    1: ("Boolean", "Boolean"),
    2: ("SByte", "SByte"),
    3: ("Byte", "Byte"),
    4: ("Int16", "Int16"),
    5: ("UInt16", "UInt16"),
    6: ("Int32", "Int32"),
    7: ("UInt32", "UInt32"),
    8: ("Int64", "Int64"),
    9: ("UInt64", "UInt64"),
    10: ("Float", "Float"),
    11: ("Double", "Double"),
    12: ("String", "String"),
    13: ("DateTime", "DateTime"),
    14: ("Guid", "Guid"),
    15: ("ByteString", "ByteString"),
    16: ("XmlElement", "XmlElement"),
    17: ("NodeId", "NodeId"),
    18: ("ExpandedNodeId", "ExpandedNodeId"),
    19: ("StatusCode", "StatusCode"),
    20: ("QualifiedName", "QualifiedName"),
    21: ("LocalizedText", "LocalizedText"),
}

_NOT_FOUND_STATUSES = {
    "BadNodeIdUnknown", "BadNodeIdInvalid", "BadNodeIdRejected", "BadAttributeIdInvalid",
    "BadUnknownNode", "BadNoMatch", "BadIndexRangeNoData", "BadNotFound",
}


def _status_name(status: Any) -> str:
    try:
        name = getattr(status, "name", None)
        if callable(name):
            return name()
        if name:
            return str(name)
        return str(status)
    except Exception:
        return str(status)


def _get_node(client: Any, selector: str) -> Any:
    from asyncua import ua

    nid = selector if hasattr(selector, "Identifier") else ua.NodeId.from_string(selector)
    return client.get_node(nid)


def _status_quality(status: Any) -> str:
    try:
        if status.is_good():
            return "good"
        if status.is_uncertain():
            return "uncertain"
        return "bad"
    except Exception:
        return "bad"


def _status_error_code(name: str) -> str:
    if name in _NOT_FOUND_STATUSES or "NodeIdUnknown" in name or "AttributeIdInvalid" in name:
        return "NOT_FOUND"
    if name.startswith("BadUser") or name.startswith("BadIdentity") or name.startswith("BadSecurity"):
        return "AUTH_FAILED"
    if "Timeout" in name:
        return "TIMEOUT"
    return "DEVICE_ERROR"


def _to_json_value(value: Any) -> tuple[str, Any]:
    """Convert a Python/ua value to (type_name, json-ready value)."""
    from asyncua import ua

    if value is None:
        return "Null", None
    if isinstance(value, bool):
        return "Boolean", value
    if isinstance(value, int):
        type_name = "Int64" if abs(value) > 2**31 - 1 else "Int32"
        return type_name, (str(value) if abs(value) > JS_SAFE_INT else value)
    if isinstance(value, float):
        return "Double", value
    if isinstance(value, str):
        return "String", value
    if isinstance(value, (bytes, bytearray)):
        return "ByteString", bytes(value).hex()
    if isinstance(value, ua.LocalizedText):
        return "LocalizedText", {"locale": getattr(value, "Locale", None), "text": getattr(value, "Text", None)}
    if isinstance(value, ua.QualifiedName):
        return "QualifiedName", f"{getattr(value, 'NamespaceIndex', 0)}:{getattr(value, 'Name', '')}"
    if isinstance(value, ua.NodeId):
        return "NodeId", value.to_string()
    if isinstance(value, ua.StatusCode):
        return "StatusCode", {"code": int(value), "name": _status_name(value)}
    if hasattr(value, "isoformat"):
        return "DateTime", to_iso(value)
    return type(value).__name__, str(value)


def _variant_to_json(variant: Any) -> tuple[str, Any, bool]:
    """Convert ua.Variant to (type_name, value, is_array)."""
    if variant is None:
        return "Null", None, False
    vt = getattr(variant, "VariantType", None)
    base = vt.name if vt is not None else "Unknown"
    raw = variant.Value
    is_array = False
    try:
        is_array = bool(variant.is_array())
    except Exception:
        is_array = isinstance(raw, (list, tuple)) and getattr(vt, "name", "") not in ("ByteString",)
    if isinstance(raw, (bytes, bytearray)):
        is_array = False
    if is_array and isinstance(raw, (list, tuple)):
        converted = []
        element_type = base
        for item in raw:
            t, v = _to_json_value(item)
            element_type = t
            converted.append(v)
        return f"{element_type}[]", converted, True
    t, v = _to_json_value(raw)
    # trust variant type name when available for scalar builtins
    if base in ("Boolean", "SByte", "Byte", "Int16", "UInt16", "Int32", "UInt32", "Int64", "UInt64", "Float", "Double", "String", "DateTime", "ByteString", "NodeId", "QualifiedName", "LocalizedText", "StatusCode", "Guid", "XmlElement", "Null"):
        type_name = base
    else:
        type_name = t
    if base in ("Float", "Double"):
        return type_name, v, False
    return type_name, json_number(v) if isinstance(v, int) and not isinstance(v, bool) else v, False


def _map_connect_error(exc: Exception) -> ApiError:
    text = str(exc).lower()
    if "timeout" in text or "timed out" in text:
        return ApiError("TIMEOUT", f"OPC UA connection timed out: {exc}", retryable=True, details={"protocol": "opcua"})
    if "badidentity" in text or "baduser" in text or "badtool" in text or "accessdenied" in text or "security" in text:
        return ApiError("AUTH_FAILED", f"OPC UA authentication failed: {exc}", retryable=False, details={"protocol": "opcua"})
    return ApiError("CONNECTION_FAILED", f"OPC UA connection failed: {exc}", retryable=True, details={"protocol": "opcua"})


def _map_ua_exception(exc: Exception) -> ApiError:
    try:
        from asyncua.ua.uaerrors import UaStatusCodeError

        if isinstance(exc, UaStatusCodeError):
            name = type(exc).__name__
            code = _status_error_code(name)
            return ApiError(code, f"OPC UA status: {name}", retryable=False, details={"protocol": "opcua", "status": name})
    except Exception:
        pass
    return _map_connect_error(exc)


class OpcUaSession(ProtocolSession):
    def __init__(self, target: Target, timeout: float) -> None:
        self.target = target
        self.timeout = timeout
        self.client = None

    async def _connect(self) -> None:
        from asyncua import Client

        if self.target.security and self.target.security.lower() != "none":
            raise UnsupportedCapability(
                f"security policy {self.target.security!r} requires certificate credentials, which are not implemented in this build",
                hint="Use --security none (optionally with --username/--password) for v1.",
            )
        endpoint = self.target.endpoint or ""
        client = Client(url=endpoint, timeout=max(0.1, self.timeout))
        if self.target.username:
            client.set_user(self.target.username)
            if self.target.password:
                client.set_password(self.target.password)
        try:
            await client.connect()
        except Exception as exc:
            raise _map_connect_error(exc) from exc
        self.client = client

    async def close(self) -> None:
        if self.client is not None:
            client, self.client = self.client, None
            try:
                await client.disconnect()
            except Exception:
                pass

    # ---------- read ----------

    async def _read_one(self, spec: PointSpec, options: ReadOptions) -> PointResult:
        from asyncua import ua

        selector = validate_opcua_selector(spec.selector)
        attr_name = options.attribute or "Value"
        if attr_name not in _ATTRIBUTES:
            raise OtagError("INVALID_ARGUMENT", f"unsupported OPC UA attribute: {attr_name!r}", hint="Use one of: " + ", ".join(_ATTRIBUTES))
        attr_id = getattr(ua.AttributeIds, _ATTRIBUTES[attr_name])
        assert self.client is not None
        ts = now_iso()
        try:
            node = _get_node(self.client, selector)
            try:
                values = await node.read_attributes([attr_id])
                dv = values[0]
            except Exception as exc:
                # read_attributes raises on bad status in some asyncua versions
                name = type(exc).__name__
                if name.startswith("Bad"):
                    code = _status_error_code(name)
                    return PointResult(selector=spec.selector, quality="bad", timestamp=ts,
                                       error=PointError(code, f"OPC UA status: {name}", {"protocol": "opcua", "status": name}))
                raise
        except Exception as exc:
            if isinstance(exc, (OtagError, ApiError)):
                raise
            mapped = _map_ua_exception(exc)
            if mapped.code in ("NOT_FOUND", "DEVICE_ERROR", "AUTH_FAILED"):
                return PointResult(selector=spec.selector, quality="bad", timestamp=ts,
                                   error=PointError(mapped.code, mapped.message, mapped.details))
            raise mapped

        status = getattr(dv, "StatusCode", None)
        quality_status = _status_quality(status)
        status_name = _status_name(status) if status is not None else "Good"
        variant = getattr(dv, "Value", None)
        type_name: str | None = None
        value: Any = None
        if variant is not None and getattr(variant, "VariantType", None) is not None and getattr(variant.VariantType, "name", "Null") != "Null":
            type_name, value, _is_array = _variant_to_json(variant)
        source_ts = to_iso(getattr(dv, "SourceTimestamp", None))
        raw_hex = None
        if options.include_raw:
            try:
                encoded = ua.encode(dv)
            except Exception:
                encoded = None
            raw_hex = encoded.hex() if isinstance(encoded, (bytes, bytearray)) else None
            if raw_hex is None and isinstance(value, str):
                raw_hex = value.encode("utf-8").hex()

        if quality_status == "bad":
            return PointResult(
                selector=spec.selector, type=type_name, value=None, quality="bad",
                timestamp=ts, source_timestamp=source_ts, raw=raw_hex,
                error=PointError(_status_error_code(status_name), f"OPC UA status: {status_name}",
                                 {"protocol": "opcua", "status": status_name}),
            )
        if contains_nonfinite(value):
            return PointResult(
                selector=spec.selector, type=type_name, value=None, quality="bad",
                timestamp=ts, source_timestamp=source_ts, raw=raw_hex,
                error=PointError("PROTOCOL_ERROR", "non-finite floating point value",
                                 {"protocol": "opcua", "status": status_name}),
            )
        return PointResult(
            selector=spec.selector, type=type_name, value=value, quality=quality_status,
            timestamp=ts, source_timestamp=source_ts, raw=raw_hex,
        )

    async def read(self, points: list[PointSpec], options: ReadOptions) -> list[PointResult]:
        out = []
        for spec in points:
            out.append(await self._read_one(spec, options))
        return out

    # ---------- write ----------

    async def _convert_for_write(self, value: Any, data_type_id: int | None, data_type_name: str) -> Any:
        vt_name = _BUILTIN_IDS.get(data_type_id, (data_type_name, None))[0] if data_type_id is not None else data_type_name
        if data_type_name == "Boolean":
            if isinstance(value, bool):
                return value
            if isinstance(value, str) and value.lower() in ("true", "false"):
                return value.lower() == "true"
            if isinstance(value, (int, float)) and value in (0, 1):
                return bool(value)
            raise ValueError(f"cannot convert {value!r} to Boolean")
        if data_type_name in ("SByte", "Byte", "Int16", "UInt16", "Int32", "UInt32", "Int64", "UInt64"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"cannot convert {value!r} to {data_type_name}")
            if isinstance(value, float) and not value.is_integer():
                raise ValueError(f"cannot convert {value!r} to integer {data_type_name}")
            return int(value)
        if data_type_name in ("Float", "Double"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"cannot convert {value!r} to {data_type_name}")
            return float(value)
        if data_type_name in ("String", "Guid", "XmlElement", "ByteString", "NodeId", "QualifiedName"):
            if data_type_name == "ByteString" and isinstance(value, str):
                try:
                    return bytes.fromhex(value)
                except ValueError:
                    return value.encode("utf-8")
            return str(value)
        return value

    async def _write_one(self, item: WriteItem, options: WriteOptions) -> WriteResult:
        from asyncua import ua

        selector = validate_opcua_selector(item.selector)
        if item.type is not None:
            raise UnsupportedCapability("--type is not applicable to OPC UA write; the server node data type is used")
        assert self.client is not None
        node = _get_node(self.client, selector)
        data_type_name: str | None = None
        try:
            dtype_node_id = await node.read_data_type()
            data_type_id = getattr(dtype_node_id, "Identifier", None)
            data_type_name = _BUILTIN_IDS.get(data_type_id, ("Unknown", None))[0]
            try:
                converted = await self._convert_for_write(item.value, data_type_id, data_type_name)
            except ValueError as exc:
                raise OtagError("INVALID_ARGUMENT", f"cannot convert value for {item.selector}: {exc}", hint=f"Target node data type is {data_type_name}.", details={"target_type": data_type_name})
            vt_name = _BUILTIN_IDS.get(data_type_id, (data_type_name, None))[1] if data_type_id is not None else None
            vt = getattr(ua.VariantType, vt_name, None) if vt_name else None
            await node.write_value(converted, vt)
        except OtagError:
            raise
        except Exception as exc:
            name = type(exc).__name__
            if name.startswith("Bad"):
                code = _status_error_code(name)
                return WriteResult(selector=item.selector, type=data_type_name, value=item.value, accepted=False, verified=None, readback=None, error=PointError(code, f"OPC UA status: {name}", {"protocol": "opcua", "status": name}))
            mapped = _map_ua_exception(exc)
            raise mapped
        result = WriteResult(selector=item.selector, type=data_type_name, value=item.value, accepted=True, verified=None, readback=None)
        if options.verify:
            rb = await self._read_one(PointSpec(selector=item.selector), ReadOptions())
            if rb.quality == "bad":
                result.error = rb.error
            else:
                result.readback = rb.value
                result.verified = values_equal(item.value, rb.value)
        return result

    async def write(self, items: list[WriteItem], options: WriteOptions) -> list[WriteResult]:
        if options.dry_run:
            return [WriteResult(selector=it.selector, type=it.type, value=it.value, accepted=None, verified=None, readback=None, encoded=json.dumps(it.value, separators=(",", ":")).encode().hex()) for it in items]
        results: list[WriteResult] = []
        for idx, item in enumerate(items):
            try:
                results.append(await self._write_one(item, options))
            except ApiError as exc:
                if any(r.accepted is True for r in results):
                    for rest in items[idx:]:
                        results.append(WriteResult(selector=rest.selector, type=rest.type, value=rest.value, accepted=None, verified=None, readback=None, error=PointError(exc.code, exc.message, exc.details)))
                    return results
                raise
        return results

    # ---------- browse ----------

    async def browse(self, options: BrowseOptions) -> BrowsePage:
        assert self.client is not None
        start_node = options.node or "i=85"
        validate_opcua_selector(start_node)
        depth = options.depth if options.depth is not None else 1
        limit = options.limit if options.limit is not None else 100
        offset = options.offset if options.offset is not None else 0
        if depth < 1:
            raise OtagError("INVALID_ARGUMENT", "--depth must be >= 1")
        if limit < 1:
            raise OtagError("INVALID_ARGUMENT", "--limit must be >= 1")
        if offset < 0:
            raise OtagError("INVALID_ARGUMENT", "--offset must be >= 0")
        all_items: list[BrowseItem] = []
        seen: set[str] = {start_node}
        queue: list[tuple[Any, int]] = []
        root = _get_node(self.client, start_node)
        try:
            await root.read_node_class()
            children = await root.get_children()
        except Exception as exc:
            name = type(exc).__name__
            if name.startswith("Bad"):
                raise ApiError(_status_error_code(name), f"OPC UA status: {name}", details={"protocol": "opcua", "status": name}) from exc
            raise _map_ua_exception(exc) from exc
        for child in children:
            queue.append((child, 1))
        while queue:
            node, d = queue.pop(0)
            try:
                nid = node.nodeid.to_string()
            except Exception:
                nid = str(node)
            if nid in seen:
                continue
            seen.add(nid)
            try:
                disp = await node.read_display_name()
                name = getattr(disp, "Text", None) or ""
            except Exception:
                name = None
            browse_name = None
            try:
                bn = await node.read_browse_name()
                browse_name = getattr(bn, "Name", None)
            except Exception:
                pass
            try:
                nc = await node.read_node_class()
                kind = nc.name
            except Exception:
                kind = "Unknown"
            details: dict[str, Any] = {"browse_name": browse_name, "is_forward": True}
            if kind == "Variable":
                try:
                    dt = await node.read_data_type()
                    details["data_type"] = dt.to_string()
                except Exception:
                    pass
            all_items.append(BrowseItem(id=nid, name=name, kind=kind, depth=d, details=details))
            if d < depth:
                try:
                    grandchildren = await node.get_children()
                except Exception:
                    grandchildren = []
                for gc in grandchildren:
                    queue.append((gc, d + 1))
            if len(all_items) > 10000:
                break
        if options.filter:
            needle = options.filter.lower()
            all_items = [it for it in all_items if needle in (it.name or "").lower() or needle in it.id.lower()]
        total = len(all_items)
        page_items = all_items[offset : offset + limit]
        truncated = total > offset + limit
        next_offset = (offset + limit) if truncated else None
        return BrowsePage(items=page_items, truncated=truncated, next_offset=next_offset, limit=limit, offset=offset, node=start_node)

    # ---------- probe ----------

    async def probe(self) -> ProbeResult:
        assert self.client is not None
        start = time.perf_counter()
        identity = Identity(native={})

        async def _read_child(node: Any, browse_name: str) -> Any:
            try:
                for child in await node.get_children():
                    bn = await child.read_browse_name()
                    if getattr(bn, "Name", None) == browse_name:
                        return await child.read_value()
            except Exception:
                return None
            return None

        try:
            server_node = _get_node(self.client, "i=2253")
            product = await _read_child(server_node, "ProductName")
            manufacturer = await _read_child(server_node, "ManufacturerName")
            serial = await _read_child(server_node, "SerialNumber")
            build_info = None
            for child in await server_node.get_children():
                bn = await child.read_browse_name()
                if getattr(bn, "Name", None) == "BuildInfo":
                    build_info = child
                    break
            sw_version = None
            build_number = None
            if build_info is not None:
                sw_version = await _read_child(build_info, "SoftwareVersion")
                build_number = await _read_child(build_info, "BuildNumber")
            identity.vendor = str(manufacturer) if manufacturer is not None else None
            identity.model = str(product) if product is not None else None
            identity.serial = str(serial) if serial is not None else None
            fw = sw_version
            if fw is not None and build_number is not None:
                fw = f"{fw} (build {build_number})"
            identity.firmware = str(fw) if fw is not None else None
            identity.native = {"software_version": str(sw_version) if sw_version is not None else None}
        except Exception as exc:
            raise _map_connect_error(exc) from exc
        latency = int((time.perf_counter() - start) * 1000)
        return ProbeResult(reachable=True, latency_ms=latency, identity=identity)

    # ---------- discover ----------

    async def discover(self, target: Target, options: DiscoverOptions) -> DiscoverResult:
        from asyncua import Client

        endpoint = target.endpoint or ""
        client = Client(url=endpoint, timeout=max(0.1, target.timeout or 5.0))
        try:
            await client.connect()
            eps = await client.get_endpoints()
        except Exception as exc:
            raise _map_connect_error(exc) from exc
        finally:
            try:
                await client.disconnect()
            except Exception:
                pass
        endpoints = []
        for ep in eps:
            mode = getattr(ep, "SecurityMode", None)
            mode_name = getattr(mode, "name", str(mode))
            tokens = []
            for tok in getattr(ep, "UserIdentityTokens", []) or []:
                tt = getattr(tok, "TokenType", None)
                tokens.append(getattr(tt, "name", str(tt)))
            endpoints.append({
                "endpoint_url": getattr(ep, "EndpointUrl", None),
                "security_mode": mode_name,
                "security_policy_uri": getattr(ep, "SecurityPolicyUri", None),
                "user_token_types": tokens,
                "transport_profile": getattr(ep, "TransportProfileUri", None),
            })
        return DiscoverResult(data={"target": endpoint, "endpoints": endpoints})

    # ---------- call ----------

    async def call(self, object_id: str, method_id: str, options: CallOptions) -> list[CallOutput]:
        from asyncua import ua

        validate_opcua_selector(object_id)
        validate_opcua_selector(method_id)
        if options.dry_run:
            return []
        assert self.client is not None
        args = []
        for arg in options.args:
            if not isinstance(arg, dict) or "type" not in arg or "value" not in arg:
                raise OtagError("INVALID_ARGUMENT", "--arg must be a JSON object {\"type\": ..., \"value\": ...}")
            tname = arg["type"]
            vt = getattr(ua.VariantType, tname, None)
            if vt is None:
                raise OtagError("INVALID_ARGUMENT", f"unknown OPC UA argument type: {tname!r}", hint="Use an OPC UA built-in type name such as Int32, Float, String, Boolean.")
            args.append(ua.Variant(arg["value"], vt))
        try:
            obj_node = _get_node(self.client, object_id)
            method_nid = method_id if hasattr(method_id, "Identifier") else ua.NodeId.from_string(method_id)
            result = await obj_node.call_method_with_variants(method_nid, args)
        except Exception as exc:
            name = type(exc).__name__
            if name.startswith("Bad"):
                raise ApiError(_status_error_code(name), f"OPC UA status: {name}", details={"protocol": "opcua", "status": name}) from exc
            raise _map_ua_exception(exc) from exc
        outputs: list[CallOutput] = []
        for val in result or []:
            if isinstance(val, ua.Variant):
                t, v, _ = _variant_to_json(val)
            else:
                t, v = _to_json_value(val)
            outputs.append(CallOutput(type=t, value=v))
        return outputs

    # ---------- watch ----------

    async def _watch(self, points: list[PointSpec], options: WatchOptions) -> AsyncIterator[WatchSample]:
        assert self.client is not None
        selectors = [validate_opcua_selector(p.selector) for p in points]
        nodes = [_get_node(self.client, s) for s in selectors]
        queue: asyncio.Queue = asyncio.Queue()
        selector_by_id = {}
        for s, n in zip(selectors, nodes):
            selector_by_id[n.nodeid.to_string()] = s

        class _Handler:
            def datachange_notification(self, node, val, data):
                queue.put_nowait((node, val, data))

            def event_notification(self, event):
                pass

            def status_change_notification(self, status):
                pass

        subscription = None
        try:
            subscription = await self.client.create_subscription(max(50, int(options.interval * 1000)), _Handler())
            await subscription.subscribe_data_change_many(nodes, sampling_interval=max(50, int(options.interval * 1000)))
        except Exception as exc:
            raise _map_ua_exception(exc) from exc
        start = time.monotonic()
        seq = 0
        try:
            while True:
                if options.count is not None and seq >= options.count:
                    break
                wait_timeout = None
                if options.duration is not None:
                    remaining = options.duration - (time.monotonic() - start)
                    if remaining <= 0:
                        break
                    wait_timeout = remaining
                try:
                    if wait_timeout is None:
                        node, val, data = await queue.get()
                    else:
                        node, val, data = await asyncio.wait_for(queue.get(), timeout=wait_timeout)
                except asyncio.TimeoutError:
                    break
                seq += 1
                nid = node.nodeid.to_string()
                selector = selector_by_id.get(nid, nid)
                dv = getattr(data, "monitored_item", None)
                dv_value = getattr(dv, "Value", None) if dv is not None else None
                status = getattr(dv_value, "StatusCode", None) if dv_value is not None else None
                variant = getattr(dv_value, "Value", None) if dv_value is not None else None
                if variant is None:
                    from asyncua import ua
                    variant = ua.Variant.from_python(val) if val is not None else None
                q = _status_quality(status) if status is not None else "good"
                status_name = _status_name(status) if status is not None else "Good"
                if q != "good":
                    point = PointResult(selector=selector, quality="bad", error=PointError(_status_error_code(status_name), f"OPC UA status: {status_name}", {"protocol": "opcua", "status": status_name}))
                else:
                    type_name, jval, _ = _variant_to_json(variant) if variant is not None else ("Null", None, False)
                    if contains_nonfinite(jval):
                        point = PointResult(selector=selector, type=type_name, quality="bad", error=PointError("PROTOCOL_ERROR", "non-finite floating point value", {"protocol": "opcua"}))
                    else:
                        point = PointResult(selector=selector, type=type_name, value=jval, quality="good",
                                            source_timestamp=to_iso(getattr(dv_value, "SourceTimestamp", None) if dv_value is not None else None))
                yield WatchSample(points=[point])
                if options.count is not None and seq >= options.count:
                    break
        finally:
            if subscription is not None:
                try:
                    await subscription.delete()
                except Exception:
                    pass

    def watch(self, points: list[PointSpec], options: WatchOptions) -> AsyncIterator[WatchSample]:
        return self._watch(points, options)


class OpcUaAdapter(ProtocolAdapter):
    protocol = "opcua"
    verbs = frozenset({"read", "write", "browse", "probe", "discover", "watch", "call"})

    async def open(self, target: Target, timeout: float) -> OpcUaSession:
        session = OpcUaSession(target, timeout)
        await session._connect()
        return session

    async def dry_run_write(self, target: Target, items: list[WriteItem], options: WriteOptions) -> list[WriteResult]:
        out = []
        for it in items:
            validate_opcua_selector(it.selector)
            if it.type is not None:
                raise UnsupportedCapability("--type is not applicable to OPC UA write")
            out.append(WriteResult(selector=it.selector, type=None, value=it.value, accepted=None, verified=None, readback=None, encoded=json.dumps(it.value, separators=(",", ":")).encode().hex()))
        return out

    async def discover(self, target: Target, options: DiscoverOptions) -> DiscoverResult:
        return await OpcUaSession(target, target.timeout or 5.0).discover(target, options)
