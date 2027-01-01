"""Modbus TCP protocol adapter built on pymodbus 3.0.0 (one-shot session)."""

from __future__ import annotations

import asyncio
import time
from typing import Any, AsyncIterator

from otagent.api.errors import ApiError
from otagent.api.interfaces import ProtocolAdapter, ProtocolSession
from otagent.api.models import (
    DiscoverOptions,
    DiscoverResult,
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
    Identity,
)
from otagent.core.codec import (
    CodecOptions,
    TYPE_WIDTH,
    contains_nonfinite,
    decode_value,
    element_count_for_type,
    encode_value,
    json_number,
    registers_to_bytes,
    bytes_to_registers,
    values_equal,
)
from otagent.core.errors import OtagError
from otagent.core.selector import ModbusSelector, parse_modbus_selector

_READ_REG_LIMIT = 125
_READ_BIT_LIMIT = 2000
_WRITE_COIL_LIMIT = 1968
_WRITE_REG_LIMIT = 123

EXCEPTION_NAMES = {
    1: "ILLEGAL_FUNCTION",
    2: "ILLEGAL_DATA_ADDRESS",
    3: "ILLEGAL_DATA_VALUE",
    4: "SLAVE_DEVICE_FAILURE",
    5: "ACKNOWLEDGE",
    6: "SLAVE_DEVICE_BUSY",
    8: "MEMORY_PARITY_ERROR",
    10: "GATEWAY_PATH_UNAVAILABLE",
    11: "GATEWAY_TARGET_FAILED_TO_RESPOND",
}


def _is_exception_response(resp: Any) -> bool:
    try:
        from pymodbus.pdu import ExceptionResponse

        if isinstance(resp, ExceptionResponse):
            return True
        is_err = getattr(resp, "isError", None)
        if callable(is_err) and is_err():
            return True
    except Exception:
        pass
    return False


def _raise_device_error(resp: Any, function: int, address: int, quantity: int) -> None:
    code = getattr(resp, "exception_code", None)
    try:
        code = int(code) if code is not None else None
    except Exception:
        code = None
    name = EXCEPTION_NAMES.get(code, "UNKNOWN_EXCEPTION")
    details = {
        "protocol": "modbus",
        "exception_code": code,
        "exception_name": name,
        "function": function,
        "address": address,
        "quantity": quantity,
    }
    hint = f"Check that address {address} (quantity {quantity}) is valid for this unit and function {function}."
    if code == 2:
        hint = f"Address {address} (quantity {quantity}) is outside the range supported by the device; try a smaller range."
    elif code == 3:
        hint = f"The device rejected the value/quantity for address {address}."
    raise ApiError("DEVICE_ERROR", f"Modbus exception {code}: {name.lower()}", hint=hint, retryable=False, details=details)


def _map_transport_error(exc: Exception) -> ApiError:
    text = str(exc)
    if "timeout" in text.lower() or "timed out" in text.lower():
        return ApiError("TIMEOUT", f"Modbus request timed out: {text}", retryable=True, details={"protocol": "modbus"})
    return ApiError("CONNECTION_FAILED", f"Modbus connection failed: {text}", retryable=True, details={"protocol": "modbus"})


def _pack_bits(bits: list[bool]) -> bytes:
    out = bytearray((len(bits) + 7) // 8)
    for i, bit in enumerate(bits):
        if bit:
            out[i // 8] |= 1 << (i % 8)
    return bytes(out)


def _default_type(sel: ModbusSelector) -> str:
    return "bool" if sel.is_bit else "u16"


def _validate_type(sel: ModbusSelector, type_name: str | None) -> str:
    t = type_name or _default_type(sel)
    if t not in (*TYPE_WIDTH.keys(), "string", "raw"):
        raise OtagError("INVALID_ARGUMENT", f"unknown type: {t!r}", hint="Types: " + " ".join(("bool", "u8", "i8", "u16", "i16", "u32", "i32", "u64", "i64", "f32", "f64", "string", "raw")))
    if sel.is_bit and t != "bool":
        raise OtagError("INVALID_ARGUMENT", f"type {t!r} is not valid for bit area {sel.area!r}", hint="Coils and discrete inputs only support --type bool.")
    if not sel.is_bit and t == "bool":
        raise OtagError("INVALID_ARGUMENT", f"type 'bool' is not valid for register area {sel.area!r}", hint="Use u16/i16/u32/i32/f32/... for registers.")
    return t


class ModbusSession(ProtocolSession):
    def __init__(self, target: Target, timeout: float) -> None:
        self.target = target
        self.timeout = timeout
        self.client = None

    async def _connect(self) -> None:
        from pymodbus.client import ModbusTcpClient

        client = ModbusTcpClient(host=self.target.host, port=int(self.target.port or 502), timeout=self.timeout)
        try:
            ok = await asyncio.to_thread(client.connect)
        except Exception as exc:
            raise _map_transport_error(exc) from exc
        if not ok:
            raise ApiError(
                "CONNECTION_FAILED",
                f"could not connect to {self.target.host}:{self.target.port}",
                retryable=True,
                details={"protocol": "modbus", "host": self.target.host, "port": self.target.port},
            )
        self.client = client

    async def close(self) -> None:
        if self.client is not None:
            client, self.client = self.client, None
            try:
                await asyncio.to_thread(client.close)
            except Exception:
                pass

    # ---------- read ----------

    async def _read_bits(self, sel: ModbusSelector, count: int) -> list[bool]:
        assert self.client is not None
        bits: list[bool] = []
        addr = sel.address
        remaining = count
        while remaining > 0:
            n = min(remaining, _READ_BIT_LIMIT)
            fn = self.client.read_coils if sel.area == "coil" else self.client.read_discrete_inputs
            try:
                resp = await asyncio.to_thread(fn, addr, count=n, slave=self.target.unit)
            except Exception as exc:
                raise _map_transport_error(exc) from exc
            if _is_exception_response(resp):
                _raise_device_error(resp, sel.function_code, addr, n)
            chunk = list(resp.bits)[:n]
            if len(chunk) < n:
                raise ApiError("PROTOCOL_ERROR", "short coil response", details={"protocol": "modbus", "expected": n, "got": len(chunk)})
            bits.extend(bool(b) for b in chunk)
            addr += n
            remaining -= n
        return bits

    async def _read_registers_raw(self, area: str, address: int, register_count: int) -> bytes:
        assert self.client is not None
        regs: list[int] = []
        addr = address
        remaining = register_count
        fn = self.client.read_holding_registers if area == "hr" else self.client.read_input_registers
        fc = 3 if area == "hr" else 4
        while remaining > 0:
            n = min(remaining, _READ_REG_LIMIT)
            try:
                resp = await asyncio.to_thread(fn, addr, count=n, slave=self.target.unit)
            except Exception as exc:
                raise _map_transport_error(exc) from exc
            if _is_exception_response(resp):
                _raise_device_error(resp, fc, addr, n)
            chunk = list(resp.registers)[:n]
            if len(chunk) < n:
                raise ApiError("PROTOCOL_ERROR", "short register response", details={"protocol": "modbus", "expected": n, "got": len(chunk)})
            regs.extend(chunk)
            addr += n
            remaining -= n
        return registers_to_bytes(regs)

    async def _read_one(self, spec: PointSpec, options: ReadOptions) -> PointResult:
        sel = parse_modbus_selector(spec.selector)
        type_name = _validate_type(sel, spec.type)
        count = spec.count if spec.count is not None else 1
        if count < 1:
            raise OtagError("INVALID_ARGUMENT", "--count must be >= 1")
        raw = None
        source_ts = None
        try:
            if sel.is_bit:
                bits = await self._read_bits(sel, count)
                value: Any = bits[0] if count == 1 else bits
                raw_bytes = _pack_bits(bits) if options.include_raw else None
            else:
                if type_name in ("string", "raw"):
                    nbytes = count
                    raw = await self._read_registers_raw(sel.area, sel.address, (nbytes + 1) // 2)
                    raw = raw[:nbytes]
                else:
                    regs_needed = element_count_for_type(type_name, count, options.codec)
                    if regs_needed > 0 and type_name not in ("string", "raw"):
                        # ensure chunks don't split elements: compute register chunks by element count
                        per_elem = element_count_for_type(type_name, 1, options.codec)
                        max_elems = max(1, _READ_REG_LIMIT // per_elem)
                        raw = bytearray()
                        addr = sel.address
                        left = count
                        while left > 0:
                            n = min(left, max_elems)
                            raw.extend(await self._read_registers_raw(sel.area, addr, per_elem * n))
                            addr += per_elem * n
                            left -= n
                        raw = bytes(raw)
                    else:
                        raw = await self._read_registers_raw(sel.area, sel.address, regs_needed)
                decoded, uncertain = decode_value(raw, type_name, count, options.codec)
                value = json_number(decoded)
                raw_bytes = raw if options.include_raw else None
                if contains_nonfinite(decoded):
                    return PointResult(
                        selector=spec.selector, type=type_name, value=None, quality="bad",
                        source_timestamp=source_ts, raw=(raw.hex() if options.include_raw else None),
                        error=PointError("PROTOCOL_ERROR", "non-finite floating point value", {"protocol": "modbus", "raw": raw.hex()}),
                    )
                if uncertain:
                    return PointResult(
                        selector=spec.selector, type=type_name, value=value, quality="uncertain",
                        source_timestamp=source_ts, raw=(raw.hex() if options.include_raw else None),
                    )
                return PointResult(
                    selector=spec.selector, type=type_name, value=value, quality="good",
                    source_timestamp=source_ts, raw=(raw_bytes.hex() if raw_bytes is not None else None),
                )
            return PointResult(
                selector=spec.selector, type=type_name, value=value, quality="good",
                source_timestamp=source_ts, raw=(raw_bytes.hex() if raw_bytes is not None else None),
            )
        except OtagError:
            raise
        except ApiError as exc:
            if exc.code in ("DEVICE_ERROR", "NOT_FOUND", "PROTOCOL_ERROR"):
                return PointResult(
                    selector=spec.selector, type=type_name, quality="bad",
                    error=PointError(exc.code, exc.message, exc.details),
                )
            raise

    async def read(self, points: list[PointSpec], options: ReadOptions) -> list[PointResult]:
        out: list[PointResult] = []
        for spec in points:
            out.append(await self._read_one(spec, options))
        return out

    # ---------- write ----------

    def _encode_write_item(self, item: WriteItem, options: WriteOptions) -> tuple[list[int] | list[bool], str, str]:
        sel = parse_modbus_selector(item.selector)
        if sel.area in ("di", "ir"):
            raise OtagError(
                "INVALID_ARGUMENT",
                f"{sel.area} area is read-only",
                hint="Use coil: for coils or hr: for holding registers.",
            )
        if sel.area == "coil":
            type_name = _validate_type(sel, item.type)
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
                    raise OtagError("INVALID_ARGUMENT", f"cannot write {v!r} to coil {item.selector}", hint="Coil values must be booleans (true/false).")
            if len(bits) > _WRITE_COIL_LIMIT:
                raise OtagError("INVALID_ARGUMENT", f"write of {len(bits)} coils exceeds Modbus limit {_WRITE_COIL_LIMIT}", hint="Split the write into multiple commands.", details={"limit": _WRITE_COIL_LIMIT})
            encoded = _pack_bits(bits).hex()
            return bits, type_name, encoded

        # holding register
        if item.type is None:
            raise OtagError("INVALID_ARGUMENT", f"writing {item.selector} requires --type", hint="Specify the data type, e.g. --type u16 or --type f32.")
        type_name = _validate_type(sel, item.type)
        count = len(item.value) if isinstance(item.value, list) else 1
        try:
            raw = encode_value(item.value, type_name, count, options.codec)
        except ValueError as exc:
            raise OtagError("INVALID_ARGUMENT", f"cannot encode value for {item.selector}: {exc}", hint="Check the value against --type and --count/array length.") from exc
        regs = bytes_to_registers(raw)
        if len(regs) > _WRITE_REG_LIMIT:
            raise OtagError("INVALID_ARGUMENT", f"write of {len(regs)} registers exceeds Modbus limit {_WRITE_REG_LIMIT}", hint="Split the write into multiple commands.", details={"limit": _WRITE_REG_LIMIT})
        return regs, type_name, raw.hex()

    async def _write_one(self, item: WriteItem, options: WriteOptions) -> WriteResult:
        sel = parse_modbus_selector(item.selector)
        payload, type_name, encoded = self._encode_write_item(item, options)
        if options.dry_run:
            return WriteResult(selector=item.selector, type=type_name, value=item.value, accepted=None, verified=None, readback=None, encoded=encoded)
        assert self.client is not None
        try:
            if sel.area == "coil":
                fn_name = "write_coil" if len(payload) == 1 else "write_coils"
                fn = getattr(self.client, fn_name)
                kwargs = {"slave": self.target.unit}
                if fn_name == "write_coil":
                    resp = await asyncio.to_thread(fn, sel.address, payload[0], **kwargs)
                else:
                    resp = await asyncio.to_thread(fn, sel.address, payload, **kwargs)
            else:
                if len(payload) == 1:
                    resp = await asyncio.to_thread(self.client.write_register, sel.address, payload[0], slave=self.target.unit)
                else:
                    resp = await asyncio.to_thread(self.client.write_registers, sel.address, payload, slave=self.target.unit)
        except Exception as exc:
            raise _map_transport_error(exc) from exc
        if _is_exception_response(resp):
            fc = 5 if sel.area == "coil" and len(payload) == 1 else 15 if sel.area == "coil" else 6 if len(payload) == 1 else 16
            try:
                _raise_device_error(resp, fc, sel.address, len(payload))
            except ApiError as exc:
                return WriteResult(selector=item.selector, type=type_name, value=item.value, accepted=False, verified=None, readback=None, encoded=None, error=PointError(exc.code, exc.message, exc.details))
        result = WriteResult(selector=item.selector, type=type_name, value=item.value, accepted=True, verified=None, readback=None)
        if options.verify:
            try:
                if sel.area == "coil":
                    elem_count = len(payload)
                elif type_name in ("string", "raw"):
                    elem_count = len(bytes.fromhex(encoded)) if encoded else 0
                else:
                    elem_count = len(item.value) if isinstance(item.value, list) else 1
                read_spec = PointSpec(selector=item.selector, type=type_name, count=elem_count)
                read_opts = ReadOptions(codec=options.codec)
                rb = await self._read_one(read_spec, read_opts)
                if rb.quality == "bad":
                    result.verified = None
                    result.readback = None
                    result.error = rb.error
                else:
                    result.readback = rb.value
                    expected = item.value
                    if type_name in ("string", "raw"):
                        expected = item.value
                    result.verified = values_equal(expected, rb.value)
            except ApiError as exc:
                result.verified = None
                result.readback = None
                result.error = PointError(exc.code, exc.message, exc.details)
        return result

    async def write(self, items: list[WriteItem], options: WriteOptions) -> list[WriteResult]:
        if options.dry_run:
            return [WriteResult(selector=it.selector, type=_validate_type(parse_modbus_selector(it.selector), it.type), value=it.value, accepted=None, verified=None, readback=None, encoded=self._encode_write_item(it, options)[2]) for it in items]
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

    # ---------- probe ----------

    async def probe(self) -> ProbeResult:
        assert self.client is not None
        start = time.perf_counter()
        try:
            resp = await asyncio.to_thread(self.client.read_holding_registers, 0, count=1, slave=self.target.unit)
            reachable = True  # any response, including an exception, proves reachability
            latency_ms = int((time.perf_counter() - start) * 1000)
            _ = resp
        except Exception as exc:
            raise _map_transport_error(exc) from exc
        return ProbeResult(reachable=reachable, latency_ms=latency_ms, identity=Identity())

    # ---------- watch ----------

    async def _watch(self, points: list[PointSpec], options: WatchOptions) -> AsyncIterator[WatchSample]:
        import math

        start = time.monotonic()
        seq = 0
        while True:
            if options.count is not None and seq >= options.count:
                break
            if options.duration is not None and (time.monotonic() - start) >= options.duration and seq > 0:
                break
            read_opts = ReadOptions(codec=options.codec, include_raw=options.include_raw, attribute=options.attribute)
            sample = await self.read(points, read_opts)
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


class ModbusAdapter(ProtocolAdapter):
    protocol = "modbus"
    verbs = frozenset({"read", "write", "probe", "discover", "watch"})

    async def open(self, target: Target, timeout: float) -> ModbusSession:
        session = ModbusSession(target, timeout)
        await session._connect()
        return session

    async def dry_run_write(self, target: Target, items: list[WriteItem], options: WriteOptions) -> list[WriteResult]:
        session = ModbusSession(target, 0.0)
        out = []
        for it in items:
            payload, type_name, encoded = session._encode_write_item(it, options)
            out.append(WriteResult(selector=it.selector, type=type_name, value=it.value, accepted=None, verified=None, readback=None, encoded=encoded))
        return out

    async def discover(self, target: Target, options: DiscoverOptions) -> DiscoverResult:
        units = options.units or []
        results = []
        for unit in units:
            t0 = time.perf_counter()
            reachable = False
            identity = Identity()
            unit_target = Target(protocol="modbus", host=target.host, port=target.port, unit=unit)
            try:
                session = await asyncio.wait_for(self.open(unit_target, target.timeout or 5.0), timeout=target.timeout or 5.0)
                try:
                    await session.probe()
                    reachable = True
                finally:
                    await session.close()
            except ApiError as exc:
                if exc.code not in ("CONNECTION_FAILED", "TIMEOUT"):
                    reachable = True
            except asyncio.TimeoutError:
                reachable = False
            latency = int((time.perf_counter() - t0) * 1000)
            entry: dict[str, Any] = {
                "target": unit_target.uri(),
                "reachable": reachable,
                "latency_ms": latency if reachable else None,
                "unit": unit,
            }
            if reachable:
                entry["identity"] = identity.to_dict()
            results.append(entry)
        return DiscoverResult(data={"scope": {"host": target.host, "units": units}, "results": results})
