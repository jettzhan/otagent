"""S7 protocol adapter built on upstream python-snap7 (one-shot session)."""

from __future__ import annotations

import asyncio
import time
from typing import Any, AsyncIterator

from otagent.api.errors import ApiError, UnsupportedCapability
from otagent.api.interfaces import ProtocolAdapter, ProtocolSession
from otagent.api.models import (
    BrowseItem,
    BrowseOptions,
    BrowsePage,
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
from otagent.core.codec import (
    TYPES,
    TYPE_WIDTH,
    contains_nonfinite,
    decode_value,
    encode_value,
    json_number,
    values_equal,
)
from otagent.core.errors import OtagError
from otagent.core.selector import S7Selector, parse_s7_selector

_AREA_NAMES = {"DB": "DB", "MK": "MK", "PE": "PE", "PA": "PA"}


def _snap7_area(name: str):
    import snap7

    return {"DB": snap7.Area.DB, "MK": snap7.Area.MK, "PE": snap7.Area.PE, "PA": snap7.Area.PA}[name]


def _map_error(exc: Exception) -> ApiError:
    text = str(exc)
    low = text.lower()
    if "timeout" in low or "timed out" in low:
        return ApiError("TIMEOUT", f"S7 request timed out: {text}", retryable=True, details={"protocol": "s7"})
    code = type(exc).__name__
    if "Connection" in code or "connect" in low or "not connected" in low:
        return ApiError("CONNECTION_FAILED", f"S7 connection failed: {text}", retryable=True, details={"protocol": "s7"})
    return ApiError("DEVICE_ERROR", f"S7 device error: {text}", retryable=False, details={"protocol": "s7", "native": code})


def _bit_pack(bits: list[bool]) -> bytes:
    out = bytearray((len(bits) + 7) // 8)
    for i, b in enumerate(bits):
        if b:
            out[i // 8] |= 1 << (i % 8)
    return bytes(out)


class S7Session(ProtocolSession):
    def __init__(self, target: Target, timeout: float) -> None:
        self.target = target
        self.timeout = timeout
        self.client = None

    async def _connect(self) -> None:
        import snap7

        client = snap7.Client()
        try:
            await asyncio.to_thread(
                client.connect,
                self.target.host,
                int(self.target.rack if self.target.rack is not None else 0),
                int(self.target.slot if self.target.slot is not None else 1),
                int(self.target.port or 102),
            )
        except Exception as exc:
            try:
                client.destroy()
            except Exception:
                pass
            raise _map_error(exc) from exc
        self.client = client

    async def close(self) -> None:
        if self.client is not None:
            client, self.client = self.client, None
            try:
                await asyncio.to_thread(client.disconnect)
            except Exception:
                pass
            try:
                await asyncio.to_thread(client.destroy)
            except Exception:
                pass

    def _resolve_type(self, sel: S7Selector, type_name: str | None) -> str:
        t = type_name or sel.default_type
        if t not in TYPES:
            raise OtagError("INVALID_ARGUMENT", f"unknown type: {t!r}", hint="Types: " + " ".join(TYPES))
        if sel.kind == "bit":
            if t != "bool":
                raise OtagError("INVALID_ARGUMENT", f"type {t!r} does not match bit address", hint="Bit addresses only support --type bool.")
            return t
        if t == "bool":
            raise OtagError("INVALID_ARGUMENT", "type 'bool' requires a bit address (DBX / M0.0 / I0.0 / Q0.0)")
        if t in ("string", "raw"):
            return t
        width_bytes = TYPE_WIDTH[t] * 8
        if width_bytes != sel.width_bits:
            expect = {8: "u8/i8", 16: "u16/i16", 32: "u32/i32/f32"}.get(sel.width_bits, "?")
            raise OtagError(
                "INVALID_ARGUMENT",
                f"type {t!r} width does not match S7 address {sel.kind}",
                hint=f"Use {expect} for a {sel.kind} address.",
            )
        return t

    async def _read_bytes(self, area: str, db: int, start: int, size: int) -> bytes:
        assert self.client is not None
        try:
            data = await asyncio.to_thread(self.client.read_area, _snap7_area(area), db, start, size)
        except Exception as exc:
            raise _map_error(exc) from exc
        if len(data) < size:
            raise ApiError("PROTOCOL_ERROR", "short S7 read response", details={"protocol": "s7", "expected": size, "got": len(data)})
        return bytes(data[:size])

    async def _write_bytes(self, area: str, db: int, start: int, data: bytes) -> None:
        assert self.client is not None
        try:
            await asyncio.to_thread(self.client.write_area, _snap7_area(area), db, start, bytearray(data))
        except Exception as exc:
            raise _map_error(exc) from exc

    async def _read_one(self, spec: PointSpec, options: ReadOptions) -> PointResult:
        sel = parse_s7_selector(spec.selector)
        type_name = self._resolve_type(sel, spec.type)
        count = spec.count if spec.count is not None else 1
        if count < 1:
            raise OtagError("INVALID_ARGUMENT", "--count must be >= 1")
        try:
            if sel.kind == "bit":
                start_bit = sel.bit_offset or 0
                first_byte = sel.byte_offset + start_bit // 8
                bit_in_byte = start_bit % 8
                size = (bit_in_byte + count + 7) // 8
                data = await self._read_bytes(sel.area, sel.db_number, first_byte, size)
                bits = []
                for i in range(count):
                    pos = bit_in_byte + i
                    bits.append(bool((data[pos // 8] >> (pos % 8)) & 1))
                value: Any = bits[0] if count == 1 else bits
                raw = _bit_pack(bits)
                return PointResult(selector=spec.selector, type=type_name, value=value, quality="good",
                                   raw=(raw.hex() if options.include_raw else None))
            if type_name in ("string", "raw"):
                nbytes = count
                raw = await self._read_bytes(sel.area, sel.db_number, sel.byte_offset, nbytes)
            else:
                width = TYPE_WIDTH[type_name]
                raw = await self._read_bytes(sel.area, sel.db_number, sel.byte_offset, width * count)
            decoded, uncertain = decode_value(raw, type_name, count, options.codec)
            if contains_nonfinite(decoded):
                return PointResult(selector=spec.selector, type=type_name, value=None, quality="bad",
                                   raw=(raw.hex() if options.include_raw else None),
                                   error=PointError("PROTOCOL_ERROR", "non-finite floating point value", {"protocol": "s7", "raw": raw.hex()}))
            value = json_number(decoded)
            return PointResult(
                selector=spec.selector, type=type_name, value=value,
                quality="uncertain" if uncertain else "good",
                raw=(raw.hex() if options.include_raw else None),
            )
        except OtagError:
            raise
        except ApiError as exc:
            if exc.code in ("DEVICE_ERROR", "NOT_FOUND", "PROTOCOL_ERROR"):
                return PointResult(selector=spec.selector, type=type_name, quality="bad",
                                   error=PointError(exc.code, exc.message, exc.details))
            raise

    async def read(self, points: list[PointSpec], options: ReadOptions) -> list[PointResult]:
        return [await self._read_one(p, options) for p in points]

    def _encode_write(self, item: WriteItem, options: WriteOptions) -> tuple[str, Any]:
        sel = parse_s7_selector(item.selector)
        type_name = self._resolve_type(sel, item.type)
        if sel.kind == "bit":
            vals = item.value if isinstance(item.value, list) else [item.value]
            bits: list[bool] = []
            for v in vals:
                if isinstance(v, bool):
                    bits.append(v)
                elif isinstance(v, (int, float)) and v in (0, 1):
                    bits.append(bool(v))
                elif isinstance(v, str) and v.lower() in ("true", "false"):
                    bits.append(v.lower() == "true")
                else:
                    raise OtagError("INVALID_ARGUMENT", f"cannot write {v!r} to bit {item.selector}")
            return type_name, bits
        if type_name in ("string", "raw"):
            count = 0
        else:
            count = len(item.value) if isinstance(item.value, list) else 1
        try:
            data = encode_value(item.value, type_name, count, options.codec)
        except ValueError as exc:
            raise OtagError("INVALID_ARGUMENT", f"cannot encode value for {item.selector}: {exc}") from exc
        return type_name, data

    async def _write_one(self, item: WriteItem, options: WriteOptions) -> WriteResult:
        sel = parse_s7_selector(item.selector)
        type_name = self._resolve_type(sel, item.type)
        if sel.kind == "bit":
            vals = item.value if isinstance(item.value, list) else [item.value]
            bits = []
            for v in vals:
                if isinstance(v, bool):
                    bits.append(v)
                elif isinstance(v, (int, float)) and v in (0, 1):
                    bits.append(bool(v))
                elif isinstance(v, str) and v.lower() in ("true", "false"):
                    bits.append(v.lower() == "true")
                else:
                    raise OtagError("INVALID_ARGUMENT", f"cannot write {v!r} to bit {item.selector}")
            start_bit = sel.bit_offset or 0
            first_byte = sel.byte_offset + start_bit // 8
            bit_in_byte = start_bit % 8
            size = (bit_in_byte + len(bits) + 7) // 8
            try:
                existing = bytearray(await self._read_bytes(sel.area, sel.db_number, first_byte, size))
            except ApiError:
                existing = bytearray(size)
            for i, b in enumerate(bits):
                pos = bit_in_byte + i
                if b:
                    existing[pos // 8] |= 1 << (pos % 8)
                else:
                    existing[pos // 8] &= ~(1 << (pos % 8))
            encoded = bytes(existing).hex()
            if options.dry_run:
                return WriteResult(selector=item.selector, type=type_name, value=item.value, accepted=None, verified=None, readback=None, encoded=encoded)
            try:
                await self._write_bytes(sel.area, sel.db_number, first_byte, bytes(existing))
            except ApiError as exc:
                if exc.code in ("DEVICE_ERROR", "NOT_FOUND", "PROTOCOL_ERROR"):
                    return WriteResult(selector=item.selector, type=type_name, value=item.value, accepted=False, verified=None, readback=None,
                                       error=PointError(exc.code, exc.message, exc.details))
                raise
            result = WriteResult(selector=item.selector, type=type_name, value=item.value, accepted=True, verified=None, readback=None)
            if options.verify:
                rb = await self._read_one(PointSpec(selector=item.selector, type=type_name, count=len(bits)), ReadOptions(), )
                result.readback = rb.value
                result.verified = values_equal(bits[0] if len(bits) == 1 else bits, rb.value) if rb.quality != "bad" else None
                if rb.error:
                    result.error = rb.error
            return result
        if type_name in ("string", "raw"):
            count = 0
        else:
            count = len(item.value) if isinstance(item.value, list) else 1
        try:
            data = encode_value(item.value, type_name, count if type_name not in ("string", "raw") else 0, options.codec)
        except ValueError as exc:
            raise OtagError("INVALID_ARGUMENT", f"cannot encode value for {item.selector}: {exc}") from exc
        if options.dry_run:
            return WriteResult(selector=item.selector, type=type_name, value=item.value, accepted=None, verified=None, readback=None, encoded=data.hex())
        try:
            await self._write_bytes(sel.area, sel.db_number, sel.byte_offset, data)
        except ApiError as exc:
            if exc.code in ("DEVICE_ERROR", "NOT_FOUND", "PROTOCOL_ERROR"):
                return WriteResult(selector=item.selector, type=type_name, value=item.value, accepted=False, verified=None, readback=None,
                                   error=PointError(exc.code, exc.message, exc.details))
            raise
        result = WriteResult(selector=item.selector, type=type_name, value=item.value, accepted=True, verified=None, readback=None)
        if options.verify:
            verify_count = count if count else len(data)
            rb = await self._read_one(PointSpec(selector=item.selector, type=type_name, count=verify_count), ReadOptions())
            result.readback = rb.value
            result.verified = values_equal(item.value, rb.value) if rb.quality != "bad" else None
            if rb.error:
                result.error = rb.error
        return result

    async def write(self, items: list[WriteItem], options: WriteOptions) -> list[WriteResult]:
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

    async def probe(self) -> ProbeResult:
        assert self.client is not None
        start = time.perf_counter()
        native: dict[str, Any] = {}
        vendor = model = firmware = serial = None
        def _text(value: Any) -> str | None:
            if value is None:
                return None
            if isinstance(value, (bytes, bytearray)):
                text = bytes(value).decode("utf-8", errors="replace").strip("\x00").strip()
                return text or None
            text = str(value).strip()
            return text or None

        try:
            info = await asyncio.to_thread(self.client.get_cpu_info)
            vendor = "Siemens"
            model = _text(getattr(info, "ModuleTypeName", None)) or _text(getattr(info, "ModuleName", None))
            serial = _text(getattr(info, "SerialNumber", None))
            native["module_name"] = _text(getattr(info, "ModuleName", None))
            native["as_name"] = _text(getattr(info, "ASName", None))
            try:
                oc = await asyncio.to_thread(self.client.get_order_code)
                order_code = _text(getattr(oc, "OrderCode", None))
                native["order_code"] = order_code
                v = f"{getattr(oc, 'V1', 0)}.{getattr(oc, 'V2', 0)}.{getattr(oc, 'V3', 0)}"
                firmware = v
                if not model:
                    model = order_code
            except Exception:
                pass
        except Exception as exc:
            raise _map_error(exc) from exc
        latency = int((time.perf_counter() - start) * 1000)
        return ProbeResult(reachable=True, latency_ms=latency, identity=Identity(vendor=vendor, model=model, firmware=firmware, serial=serial, native=native))

    async def browse(self, options: BrowseOptions) -> BrowsePage:
        import snap7

        assert self.client is not None
        kind = options.kind or "db"
        if kind not in ("db", "fb", "fc", "all"):
            raise OtagError("INVALID_ARGUMENT", f"invalid --kind: {kind!r}", hint="Use db, fb, fc or all.")
        mapping = {"db": [("db", snap7.Block.DB)], "fb": [("fb", snap7.Block.FB)], "fc": [("fc", snap7.Block.FC)], "all": [("db", snap7.Block.DB), ("fb", snap7.Block.FB), ("fc", snap7.Block.FC)]}[kind]
        items: list[BrowseItem] = []
        try:
            for label, block_type in mapping:
                numbers = await asyncio.to_thread(self.client.list_blocks_of_type, block_type, 1000)
                for num in numbers:
                    items.append(BrowseItem(id=f"{label.upper()}{num}", name=None, kind=label, depth=1, details={"number": int(num)}))
        except Exception as exc:
            name = type(exc).__name__
            if "Protocol" in name or "UserData" in name or "NotImplemented" in name:
                raise ApiError("UNSUPPORTED", f"S7 block listing is not supported by this device: {exc}", details={"protocol": "s7"}) from exc
            raise _map_error(exc) from exc
        if options.filter:
            needle = options.filter.lower()
            items = [it for it in items if needle in it.id.lower() or needle in (it.name or "").lower()]
        offset = options.offset or 0
        limit = options.limit or 100
        total = len(items)
        page = items[offset : offset + limit]
        truncated = total > offset + limit
        return BrowsePage(items=page, truncated=truncated, next_offset=(offset + limit) if truncated else None, limit=limit, offset=offset)

    async def _watch(self, points: list[PointSpec], options: WatchOptions) -> AsyncIterator[WatchSample]:
        start = time.monotonic()
        seq = 0
        while True:
            if options.count is not None and seq >= options.count:
                break
            if options.duration is not None and (time.monotonic() - start) >= options.duration and seq > 0:
                break
            sample = await self.read(points, ReadOptions(codec=options.codec, include_raw=options.include_raw, attribute=options.attribute))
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


class S7Adapter(ProtocolAdapter):
    protocol = "s7"
    verbs = frozenset({"read", "write", "browse", "probe", "watch"})

    async def open(self, target: Target, timeout: float) -> S7Session:
        session = S7Session(target, timeout)
        await session._connect()
        return session

    async def dry_run_write(self, target: Target, items: list[WriteItem], options: WriteOptions) -> list[WriteResult]:
        session = S7Session(target, 0.0)
        out: list[WriteResult] = []
        for it in items:
            type_name = session._resolve_type(parse_s7_selector(it.selector), it.type)
            if parse_s7_selector(it.selector).kind == "bit":
                vals = it.value if isinstance(it.value, list) else [it.value]
                encoded = _bit_pack([bool(v) for v in vals]).hex()
                out.append(WriteResult(selector=it.selector, type=type_name, value=it.value, accepted=None, verified=None, readback=None, encoded=encoded))
            else:
                tname, data = session._encode_write(it, options)
                out.append(WriteResult(selector=it.selector, type=tname, value=it.value, accepted=None, verified=None, readback=None, encoded=data.hex()))
        return out
