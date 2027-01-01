"""BACnet/IP protocol adapter built on bacpypes3 (one-shot session)."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncIterator

from otagent.api.errors import ApiError, UnsupportedCapability
from otagent.api.interfaces import ProtocolAdapter, ProtocolSession
from otagent.api.models import (
    BrowseItem,
    BrowseOptions,
    BrowsePage,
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
from otagent.core.codec import contains_nonfinite, values_equal
from otagent.core.errors import OtagError
from otagent.core.selector import BacnetSelector, kebab_to_camel, parse_bacnet_selector

BROADCAST_DEFAULT_PORT = 47808


def _camel_to_kebab(name: str) -> str:
    out = []
    for i, ch in enumerate(str(name)):
        if ch.isupper() and i > 0:
            out.append("-")
        out.append(ch.lower())
    return "".join(out)


def _bacnet_to_json(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex()
    if isinstance(value, (list, tuple)):
        return [_bacnet_to_json(v) for v in value]
    if hasattr(value, "isoformat"):
        from otagent.core.util import to_iso
        return to_iso(value)
    if hasattr(value, "value"):
        try:
            return _bacnet_to_json(value.value)
        except Exception:
            pass
    return str(value)


def _type_name(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "unsigned"
    if isinstance(value, float):
        return "real"
    if isinstance(value, str):
        return "characterString"
    if isinstance(value, (bytes, bytearray)):
        return "octetString"
    if isinstance(value, (list, tuple)):
        elem = _type_name(value[0]) if value else "any"
        return f"{elem}[]"
    if hasattr(value, "isoformat"):
        return "dateTime"
    return type(value).__name__


def _object_id(sel: BacnetSelector) -> str:
    return f"{kebab_to_camel(sel.object_type)},{sel.instance}"


def _map_bacnet_error(exc: Exception) -> ApiError:
    name = type(exc).__name__
    text = str(exc)
    low = text.lower()
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or "timeout" in low or "timed out" in low:
        return ApiError("TIMEOUT", f"BACnet request timed out: {text}", retryable=True, details={"protocol": "bacnet"})
    if "ErrorRejectAbortNack" in name or "ExecutionError" in name or "Error" in name or "Abort" in name or "Reject" in name:
        return ApiError("DEVICE_ERROR", f"BACnet device error: {text}", retryable=False, details={"protocol": "bacnet", "native": name})
    return ApiError("CONNECTION_FAILED", f"BACnet connection failed: {text}", retryable=True, details={"protocol": "bacnet", "native": name})


def _remote_address(target: Target) -> str:
    host = target.host or ""
    if ":" in host:
        return host
    return f"{host}:{int(target.port or 47808)}"


class BacnetSession(ProtocolSession):
    def __init__(self, target: Target, timeout: float) -> None:
        self.target = target
        self.timeout = timeout
        self.app = None

    async def _connect(self) -> None:
        from bacpypes3.app import Application
        from bacpypes3.argparse import SimpleArgumentParser

        local = self.target.extra.get("local") or "0.0.0.0:0"
        args = SimpleArgumentParser().parse_args([
            "--name", "otagent",
            "--instance", "599",
            "--address", local,
            "--vendoridentifier", "999",
        ])
        try:
            self.app = Application.from_args(args)
        except Exception as exc:
            raise ApiError("CONNECTION_FAILED", f"failed to start BACnet application on {local}: {exc}", retryable=False,
                           details={"protocol": "bacnet", "local": local}) from exc

    async def close(self) -> None:
        if self.app is not None:
            app, self.app = self.app, None
            try:
                app.close()
            except Exception:
                pass

    async def _call(self, coro) -> Any:
        try:
            return await asyncio.wait_for(coro, timeout=max(0.1, self.timeout))
        except ApiError:
            raise
        except (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
            raise
        except BaseException as exc:  # bacpypes3 error types may derive from BaseException
            raise _map_bacnet_error(exc) from exc

    def _validate_common(self, options: Any) -> None:
        for attr in ("type", "count", "count_elems", "word_order", "byte_order", "layout", "attribute"):
            if getattr(options, attr, None) not in (None, False, "Value", 1) and attr in ("type", "count", "count_elems", "word_order", "byte_order", "layout"):
                raise UnsupportedCapability(f"{attr} is not applicable to BACnet")
        if getattr(options, "attribute", "Value") != "Value":
            raise UnsupportedCapability("--attribute is not applicable to BACnet")

    async def _read_one(self, spec: PointSpec, options: ReadOptions) -> PointResult:
        from bacpypes3.pdu import Address

        sel = parse_bacnet_selector(spec.selector)
        if spec.type is not None:
            raise UnsupportedCapability("--type is not applicable to BACnet; property types are intrinsic")
        if spec.count != 1:
            raise UnsupportedCapability("--count is not applicable to BACnet")
        assert self.app is not None
        address = Address(_remote_address(self.target))
        try:
            value = await self._call(self.app.read_property(address, _object_id(sel), kebab_to_camel(sel.property)))
        except ApiError as exc:
            if exc.code in ("DEVICE_ERROR", "NOT_FOUND", "PROTOCOL_ERROR"):
                return PointResult(selector=spec.selector, quality="bad", error=PointError(exc.code, exc.message, exc.details))
            raise
        jval = _bacnet_to_json(value)
        tname = _type_name(value)
        if contains_nonfinite(jval):
            return PointResult(selector=spec.selector, type=tname, quality="bad",
                               error=PointError("PROTOCOL_ERROR", "non-finite floating point value", {"protocol": "bacnet"}))
        return PointResult(selector=spec.selector, type=tname, value=jval, quality="good")

    async def read(self, points: list[PointSpec], options: ReadOptions) -> list[PointResult]:
        if options.attribute and options.attribute != "Value":
            raise UnsupportedCapability("--attribute is not applicable to BACnet")
        return [await self._read_one(p, options) for p in points]

    def _convert_write_value(self, sel: BacnetSelector, value: Any, prop: str) -> Any:
        if prop == "presentValue":
            if sel.object_type.startswith("analog"):
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError(f"expected a number for {sel.object_type} presentValue")
                return float(value)
            if sel.object_type.startswith("binary"):
                if isinstance(value, bool):
                    return "active" if value else "inactive"
                if isinstance(value, (int, float)) and value in (0, 1):
                    return "active" if value else "inactive"
                if isinstance(value, str) and value.lower() in ("active", "inactive", "true", "false"):
                    low = value.lower()
                    return "active" if low in ("active", "true") else "inactive"
                raise ValueError("binary presentValue expects active/inactive or boolean")
            if sel.object_type.startswith("multi-state"):
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError("multi-state presentValue expects an integer")
                return int(value)
        if isinstance(value, str) and prop in ("objectName", "description", "location"):
            return value
        return value

    async def _write_one(self, item: WriteItem, options: WriteOptions) -> WriteResult:
        from bacpypes3.pdu import Address

        sel = parse_bacnet_selector(item.selector)
        if item.type is not None:
            raise UnsupportedCapability("--type is not applicable to BACnet")
        prop = kebab_to_camel(sel.property)
        try:
            converted = self._convert_write_value(sel, item.value, prop)
        except ValueError as exc:
            raise OtagError("INVALID_ARGUMENT", f"cannot convert value for {item.selector}: {exc}") from exc
        if options.dry_run:
            return WriteResult(selector=item.selector, type=_type_name(converted), value=item.value, accepted=None, verified=None, readback=None,
                               encoded=json.dumps(converted, separators=(",", ":")).encode().hex())
        assert self.app is not None
        address = Address(_remote_address(self.target))
        try:
            await self._call(self.app.write_property(address, _object_id(sel), prop, converted, priority=options.priority))
        except ApiError as exc:
            if exc.code in ("DEVICE_ERROR", "NOT_FOUND", "PROTOCOL_ERROR"):
                return WriteResult(selector=item.selector, type=_type_name(converted), value=item.value, accepted=False, verified=None, readback=None,
                                   error=PointError(exc.code, exc.message, exc.details))
            raise
        result = WriteResult(selector=item.selector, type=_type_name(converted), value=item.value, accepted=True, verified=None, readback=None)
        if options.verify:
            rb = await self._read_one(PointSpec(selector=item.selector), ReadOptions())
            if rb.quality == "bad":
                result.error = rb.error
            else:
                result.readback = rb.value
                result.verified = values_equal(_bacnet_to_json(converted), rb.value)
        return result

    async def write(self, items: list[WriteItem], options: WriteOptions) -> list[WriteResult]:
        if options.dry_run:
            out = []
            for it in items:
                sel = parse_bacnet_selector(it.selector)
                converted = self._convert_write_value(sel, it.value, kebab_to_camel(sel.property))
                out.append(WriteResult(selector=it.selector, type=_type_name(converted), value=it.value, accepted=None, verified=None, readback=None,
                                       encoded=json.dumps(converted, separators=(",", ":")).encode().hex()))
            return out
        results: list[WriteResult] = []
        for idx, item in enumerate(items):
            try:
                results.append(await self._write_one(item, options))
            except ApiError as exc:
                if any(r.accepted is True for r in results):
                    for rest in items[idx:]:
                        results.append(WriteResult(selector=rest.selector, type=rest.type, value=rest.value, accepted=None, verified=None, readback=None,
                                                   error=PointError(exc.code, exc.message, exc.details)))
                    return results
                raise
        return results

    async def browse(self, options: BrowseOptions) -> BrowsePage:
        from bacpypes3.pdu import Address

        if options.depth not in (None, 1):
            raise UnsupportedCapability("--depth is not applicable to BACnet browse")
        assert self.app is not None
        address = Address(_remote_address(self.target))
        dev_oid = f"device,{self.target.device}"
        try:
            obj_list = await self._call(self.app.read_property(address, dev_oid, "objectList"))
        except ApiError as exc:
            if exc.code in ("DEVICE_ERROR", "NOT_FOUND"):
                raise ApiError("UNSUPPORTED", f"cannot enumerate object-list: {exc.message}", details=exc.details) from exc
            raise
        raw_ids = list(obj_list or [])
        entries: list[tuple[int, str, str]] = []
        for oid in raw_ids:
            text = str(oid)
            try:
                obj_type, inst = text.split(",")
                inst = int(inst)
            except Exception:
                continue
            entries.append((inst, f"{_camel_to_kebab(obj_type)}:{inst}", obj_type))
        entries.sort(key=lambda t: (t[0], t[1]))
        items: list[BrowseItem] = []
        for inst, ident, obj_type in entries:
            name = None
            if options.filter or True:
                try:
                    name = _bacnet_to_json(await self._call(self.app.read_property(address, f"{obj_type},{inst}", "objectName")))
                except ApiError:
                    name = None
            items.append(BrowseItem(id=ident, name=name, kind=_camel_to_kebab(obj_type), depth=1, details={"instance": inst}))
        if options.filter:
            needle = options.filter.lower()
            items = [it for it in items if needle in (it.name or "").lower() or needle in it.id.lower()]
        offset = options.offset or 0
        limit = options.limit or 100
        total = len(items)
        page = items[offset : offset + limit]
        truncated = total > offset + limit
        return BrowsePage(items=page, truncated=truncated, next_offset=(offset + limit) if truncated else None, limit=limit, offset=offset)

    async def probe(self) -> ProbeResult:
        from bacpypes3.pdu import Address

        assert self.app is not None
        address = Address(_remote_address(self.target))
        start = time.perf_counter()
        native: dict[str, Any] = {}

        async def _rp(prop: str) -> Any:
            try:
                return await self._call(self.app.read_property(address, f"device,{self.target.device}", prop))
            except ApiError:
                return None

        object_name = await _rp("objectName")
        vendor_name = await _rp("vendorName")
        vendor_id = await _rp("vendorIdentifier")
        model_name = await _rp("modelName")
        firmware = await _rp("firmwareRevision")
        serial = await _rp("serialNumber")
        if object_name is None and vendor_name is None and model_name is None:
            raise ApiError("DEVICE_ERROR", f"BACnet device {self.target.device} did not respond", retryable=False,
                           details={"protocol": "bacnet", "device": self.target.device})
        native["object_name"] = _bacnet_to_json(object_name)
        native["vendor_identifier"] = _bacnet_to_json(vendor_id)
        latency = int((time.perf_counter() - start) * 1000)
        identity = Identity(
            vendor=_bacnet_to_json(vendor_name) if vendor_name is not None else None,
            model=_bacnet_to_json(model_name) if model_name is not None else None,
            firmware=_bacnet_to_json(firmware) if firmware is not None else None,
            serial=_bacnet_to_json(serial) if serial is not None else None,
            native=native,
        )
        return ProbeResult(reachable=True, latency_ms=latency, identity=identity)

    async def discover(self, target: Target, options: DiscoverOptions) -> DiscoverResult:
        from bacpypes3.app import Application
        from bacpypes3.argparse import SimpleArgumentParser
        from bacpypes3.pdu import Address

        broadcast = options.broadcast or options.local
        if not broadcast:
            raise OtagError("INVALID_ARGUMENT", "bacnet discover requires --broadcast or --local", hint="Example: otagent bacnet discover --broadcast 10.0.0.255 --timeout 3s")
        local = options.local or "0.0.0.0:0"
        timeout = options.timeout if options.timeout is not None else (target.timeout or 5.0)
        app = None
        try:
            args = SimpleArgumentParser().parse_args([
                "--name", "otagent-discover", "--instance", "600", "--address", local, "--vendoridentifier", "999",
            ])
            app = Application.from_args(args)
            dest = broadcast if ":" in broadcast else f"{broadcast}:{BROADCAST_DEFAULT_PORT}"
            low, high = options.device_range if options.device_range else (None, None)
            start = time.perf_counter()
            iams = await asyncio.wait_for(app.who_is(low, high, Address(dest), timeout=timeout), timeout=timeout + 1.0)
            elapsed_ms = int((time.perf_counter() - start) * 1000)
        except asyncio.TimeoutError:
            iams = []
            elapsed_ms = int(timeout * 1000)
        except (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
            raise
        except BaseException as exc:
            raise _map_bacnet_error(exc) from exc
        finally:
            if app is not None:
                try:
                    app.close()
                except Exception:
                    pass
        results = []
        for iam in iams or []:
            try:
                oid = iam.iAmDeviceIdentifier
                inst = int(oid[1]) if hasattr(oid, "__getitem__") else int(str(oid).split(",")[-1])
            except Exception:
                continue
            src = getattr(iam, "pduSource", None)
            host = str(src) if src else broadcast
            port = BROADCAST_DEFAULT_PORT
            if ":" in host:
                host, port_s = host.rsplit(":", 1)
                try:
                    port = int(port_s)
                except ValueError:
                    pass
            results.append({
                "target": f"bacnet://{host}:{port}?device={inst}",
                "reachable": True,
                "latency_ms": 0,
                "device_instance": inst,
                "identity": {
                    "vendor": None,
                    "model": None,
                    "firmware": None,
                    "serial": None,
                    "native": {
                        "vendor_identifier": getattr(iam, "vendorID", None),
                        "max_apdu_length_accepted": getattr(iam, "maxAPDULengthAccepted", None),
                        "segmentation_supported": str(getattr(iam, "segmentationSupported", None)),
                    },
                },
            })
        scope = {"broadcast": options.broadcast}
        if options.local:
            scope["local"] = options.local
        return DiscoverResult(data={"scope": scope, "results": results})

    async def _watch(self, points: list[PointSpec], options: WatchOptions) -> AsyncIterator[WatchSample]:
        start = time.monotonic()
        seq = 0
        while True:
            if options.count is not None and seq >= options.count:
                break
            if options.duration is not None and (time.monotonic() - start) >= options.duration and seq > 0:
                break
            sample = await self.read(points, ReadOptions())
            seq += 1
            yield WatchSample(points=sample)
            if options.count is not None and seq >= options.count:
                break
            if options.duration is not None:
                remaining = options.duration - (time.monotonic() - start)
                if remaining <= 0:
                    break
                await asyncio.sleep(min(options.interval, remaining))
            else:
                await asyncio.sleep(options.interval)

    def watch(self, points: list[PointSpec], options: WatchOptions) -> AsyncIterator[WatchSample]:
        return self._watch(points, options)


class BacnetAdapter(ProtocolAdapter):
    protocol = "bacnet"
    verbs = frozenset({"read", "write", "browse", "probe", "discover", "watch"})

    async def open(self, target: Target, timeout: float) -> BacnetSession:
        session = BacnetSession(target, timeout)
        await session._connect()
        return session

    async def dry_run_write(self, target: Target, items: list[WriteItem], options: WriteOptions) -> list[WriteResult]:
        session = BacnetSession(target, 0.0)
        out = []
        for it in items:
            sel = parse_bacnet_selector(it.selector)
            converted = session._convert_write_value(sel, it.value, kebab_to_camel(sel.property))
            out.append(WriteResult(selector=it.selector, type=_type_name(converted), value=it.value, accepted=None, verified=None, readback=None,
                                   encoded=json.dumps(converted, separators=(",", ":")).encode().hex()))
        return out

    async def discover(self, target: Target, options: DiscoverOptions) -> DiscoverResult:
        return await BacnetSession(target, target.timeout or 5.0).discover(target, options)
