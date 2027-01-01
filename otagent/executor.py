"""Command execution core shared by the CLI and the MCP server.

Turns validated parameters into one-shot protocol sessions through the
Protocol API layer, and returns JSON envelopes + exit codes.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any

from otagent.api.errors import ApiError
from otagent.api.factory import get_adapter
from otagent.api.models import (
    BrowseOptions,
    CallOptions,
    DiscoverOptions,
    PointSpec,
    ReadOptions,
    Target,
    WatchOptions,
    WriteItem,
    WriteOptions,
)
from otagent.config import resolve_target
from otagent.core.codec import CodecOptions, TYPES, resolve_orders
from otagent.core.envelope import failure, success
from otagent.core.errors import OtagError
from otagent.core.selector import parse_bacnet_selector, parse_modbus_selector, parse_s7_selector, validate_opcua_selector
from otagent.core.spec import READ_VERBS
from otagent.core.util import parse_duration

MUTATING_VERBS = {"write", "call"}


@dataclass
class GlobalOptions:
    format: str = "auto"
    pretty: bool = False
    timeout: float = 5.0
    retries: int | None = None
    input_file: str | None = None
    targets: tuple[str, ...] = ()
    debug: bool = False
    password_stdin: str | None = None


def _api_to_otag(exc: ApiError) -> OtagError:
    return OtagError(exc.code, exc.message, hint=exc.hint, retryable=exc.retryable, details=exc.details)


def _timeout_error() -> OtagError:
    return OtagError("TIMEOUT", "operation timed out", retryable=True)


def parse_duration_arg(text: str, name: str) -> float:
    try:
        return parse_duration(text)
    except ValueError as exc:
        raise OtagError("INVALID_ARGUMENT", f"invalid {name}: {text!r}", hint="Use a duration like 500ms, 5s or 2m.") from exc


def parse_cli_value(raw: Any) -> Any:
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return raw


def parse_units(text: str) -> list[int]:
    if not text:
        raise OtagError("INVALID_ARGUMENT", "modbus discover requires --units", hint="Example: --units 1-16 or --units 1,2,5")
    units: list[int] = []
    for part in str(text).split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            try:
                a, b = part.split("-", 1)
                start, end = int(a), int(b)
            except ValueError as exc:
                raise OtagError("INVALID_ARGUMENT", f"invalid --units range: {part!r}", hint="Use e.g. --units 1-16 or 1,2,5") from exc
            if start > end:
                raise OtagError("INVALID_ARGUMENT", f"invalid --units range: {part!r}")
            units.extend(range(start, end + 1))
        else:
            try:
                units.append(int(part))
            except ValueError as exc:
                raise OtagError("INVALID_ARGUMENT", f"invalid unit: {part!r}", hint="Use e.g. --units 1-16 or 1,2,5") from exc
    for u in units:
        if u < 0 or u > 247:
            raise OtagError("INVALID_ARGUMENT", f"modbus unit out of range: {u}", hint="Unit ids are 0..247.")
    if not units:
        raise OtagError("INVALID_ARGUMENT", "modbus discover requires --units", hint="Example: --units 1-16")
    # preserve order, dedupe
    return list(dict.fromkeys(units))


def _parse_device_range(text: str) -> tuple[int, int]:
    try:
        a, b = str(text).split("-", 1)
        low, high = int(a), int(b)
    except Exception as exc:
        raise OtagError("INVALID_ARGUMENT", f"invalid --device-range: {text!r}", hint="Use a-b, e.g. --device-range 1-100") from exc
    if low > high or low < 0 or high > 4194303:
        raise OtagError("INVALID_ARGUMENT", f"invalid --device-range: {text!r}")
    return low, high


def _load_input_json(input_file: str, allowed_fields: set[str]) -> list[dict[str, Any]]:
    import sys

    if input_file == "-":
        raw = sys.stdin.read()
    else:
        try:
            with open(input_file, "r", encoding="utf-8") as fh:
                raw = fh.read()
        except OSError as exc:
            raise OtagError("INPUT_ERROR", f"cannot read --input file {input_file!r}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise OtagError("INPUT_ERROR", f"invalid JSON in --input: {exc}") from exc
    if not isinstance(data, list):
        raise OtagError("INPUT_ERROR", "--input must contain a JSON array")
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            raise OtagError("INPUT_ERROR", f"--input item {i} must be an object")
        unknown = set(item) - allowed_fields
        if unknown:
            raise OtagError("INPUT_ERROR", f"unknown field(s) in --input item {i}: {', '.join(sorted(unknown))}")
        if "selector" not in item or not isinstance(item["selector"], str):
            raise OtagError("INPUT_ERROR", f"--input item {i} is missing string field 'selector'")
    return data


def _build_codec(params: dict[str, Any]) -> CodecOptions:
    word_order = params.get("word_order")
    byte_order = params.get("byte_order")
    layout = params.get("layout")
    try:
        resolve_orders(byte_order, word_order, layout)
    except ValueError as exc:
        raise OtagError("INVALID_ARGUMENT", str(exc), hint="Use --layout alone, or --byte-order/--word-order big|little.") from exc
    return CodecOptions(byte_order=byte_order, word_order=word_order, layout=layout)


def _check_not_applicable(protocol: str, verb: str, params: dict[str, Any]) -> None:
    read_like = verb in ("read", "write", "watch")
    if read_like and protocol in ("opcua", "bacnet"):
        keys = [("type", "--type"), ("word_order", "--word-order"), ("byte_order", "--byte-order"), ("layout", "--layout")]
        if verb != "watch":
            keys.insert(1, ("count", "--count"))
        for key, flag in keys:
            if params.get(key) is not None:
                raise OtagError("UNSUPPORTED", f"{flag} is not applicable to {protocol} {verb}", hint=f"{protocol} determines types on the server/object side.")
    if params.get("attribute") is not None and protocol != "opcua":
        raise OtagError("UNSUPPORTED", "--attribute is not applicable to " + protocol)


def _validate_common(protocol: str, verb: str, params: dict[str, Any], gopts: GlobalOptions) -> None:
    if params.get("allow_write") and verb not in MUTATING_VERBS:
        raise OtagError("INVALID_ARGUMENT", "--allow-write is only valid for write and call")
    if gopts.retries is not None and verb not in READ_VERBS:
        raise OtagError("INVALID_ARGUMENT", f"--retries is not valid for {verb}", hint="--retries is only accepted by read/browse/probe/discover.")
    if params.get("verify") and verb != "write":
        raise OtagError("INVALID_ARGUMENT", "--verify is only valid for write")
    if params.get("dry_run") and verb not in MUTATING_VERBS:
        raise OtagError("INVALID_ARGUMENT", "--dry-run is only valid for write and call")
    if params.get("priority") is not None:
        if not (protocol == "bacnet" and verb == "write"):
            raise OtagError("UNSUPPORTED", "--priority is only valid for bacnet write")
        p = params["priority"]
        if not isinstance(p, int) or p < 1 or p > 16:
            raise OtagError("INVALID_ARGUMENT", f"invalid --priority: {p!r}", hint="BACnet priority must be an integer 1..16.")
    if verb == "watch":
        if params.get("count") is not None and params["count"] < 1:
            raise OtagError("INVALID_ARGUMENT", "--count must be >= 1")
        if params.get("count") is None and params.get("duration") is None:
            raise OtagError("INVALID_ARGUMENT", "watch requires --count or --duration", hint="Example: --count 5 or --duration 10s.")
        if gopts.input_file is not None:
            raise OtagError("INVALID_ARGUMENT", "--input is not supported by watch")
    if verb == "browse":
        for key, flag, unsupported in (("depth", "--depth", protocol in ("bacnet", "s7")), ("node", "--node", protocol != "opcua"), ("kind", "--kind", protocol != "s7")):
            if params.get(key) is not None and unsupported:
                raise OtagError("UNSUPPORTED", f"{flag} is not applicable to {protocol} browse")
        if params.get("limit") is not None and params["limit"] < 1:
            raise OtagError("INVALID_ARGUMENT", "--limit must be >= 1")
        if params.get("offset") is not None and params["offset"] < 0:
            raise OtagError("INVALID_ARGUMENT", "--offset must be >= 0")
        if params.get("depth") is not None and params["depth"] < 1:
            raise OtagError("INVALID_ARGUMENT", "--depth must be >= 1")


def _connection_cli(params: dict[str, Any]) -> dict[str, Any]:
    return {
        "host": params.get("host"),
        "port": params.get("port"),
        "unit": params.get("unit"),
        "endpoint": params.get("endpoint"),
        "device": params.get("device"),
        "rack": params.get("rack"),
        "slot": params.get("slot"),
        "security": params.get("security"),
        "username": params.get("username"),
        "password_file": params.get("password_file"),
    }


def _read_specs(protocol: str, verb: str, params: dict[str, Any], gopts: GlobalOptions) -> list[PointSpec]:
    selectors = list(params.get("selectors") or [])
    type_name = params.get("type")
    count = params.get("count")
    if type_name is not None and type_name not in TYPES:
        raise OtagError("INVALID_ARGUMENT", f"unknown type: {type_name!r}", hint="Types: " + " ".join(TYPES))
    if count is not None and count < 1:
        raise OtagError("INVALID_ARGUMENT", "--count must be >= 1")
    if gopts.input_file is not None:
        if selectors or type_name is not None or count is not None or any(params.get(k) is not None for k in ("word_order", "byte_order", "layout")):
            raise OtagError("INVALID_ARGUMENT", "--input is mutually exclusive with positional selectors, --type, --count and byte-order options")
        items = _load_input_json(gopts.input_file, {"selector", "type", "count"})
        specs = []
        for it in items:
            if it.get("type") is not None and it["type"] not in TYPES:
                raise OtagError("INPUT_ERROR", f"unknown type in --input: {it['type']!r}")
            specs.append(PointSpec(selector=it["selector"], type=it.get("type"), count=int(it.get("count", 1))))
        return specs
    if not selectors:
        raise OtagError("INVALID_ARGUMENT", f"{verb} requires at least one selector", hint="Example: hr:0, \"ns=2;s=Temp\", analog-input:1/present-value, DB1.DBD0")
    return [PointSpec(selector=s, type=type_name, count=int(count) if count is not None else 1) for s in selectors]


def _write_items(protocol: str, params: dict[str, Any], gopts: GlobalOptions) -> list[WriteItem]:
    selectors = list(params.get("selectors") or [])
    values = list(params.get("value") or [])
    type_name = params.get("type")
    if type_name is not None and type_name not in TYPES:
        raise OtagError("INVALID_ARGUMENT", f"unknown type: {type_name!r}", hint="Types: " + " ".join(TYPES))
    if gopts.input_file is not None:
        if selectors or values or type_name is not None or any(params.get(k) is not None for k in ("word_order", "byte_order", "layout")):
            raise OtagError("INVALID_ARGUMENT", "--input is mutually exclusive with positional selectors, --value, --type and byte-order options")
        items = _load_input_json(gopts.input_file, {"selector", "type", "value"})
        out = []
        for it in items:
            if "value" not in it:
                raise OtagError("INPUT_ERROR", f"--input write item for {it['selector']!r} is missing 'value'")
            if it.get("type") is not None and it["type"] not in TYPES:
                raise OtagError("INPUT_ERROR", f"unknown type in --input: {it['type']!r}")
            out.append(WriteItem(selector=it["selector"], value=it["value"], type=it.get("type")))
        return out
    if not selectors:
        raise OtagError("INVALID_ARGUMENT", "write requires at least one selector")
    if len(values) != len(selectors):
        raise OtagError("INVALID_ARGUMENT", f"selector/--value count mismatch: {len(selectors)} selector(s), {len(values)} --value(s)", hint="Pair each selector with one --value in order.")
    return [WriteItem(selector=s, value=parse_cli_value(v), type=type_name) for s, v in zip(selectors, values)]



def validate_selectors(protocol: str, selectors: list[str]) -> None:
    """Validate selector syntax before any network I/O."""
    for text in selectors:
        if protocol == "modbus":
            parse_modbus_selector(text)
        elif protocol == "s7":
            parse_s7_selector(text)
        elif protocol == "bacnet":
            parse_bacnet_selector(text)
        elif protocol == "opcua":
            validate_opcua_selector(text)


def _with_retries_count(gopts: GlobalOptions) -> int:
    return max(0, gopts.retries or 0)


async def _run_session_op(adapter, target: Target, timeout: float, retries: int, operation):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    attempts = retries + 1
    last: OtagError | None = None
    for attempt in range(attempts):
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise _timeout_error()
        try:
            async def _attempt():
                async with adapter.session(target, max(0.05, remaining)) as session:
                    return await operation(session)

            return await asyncio.wait_for(_attempt(), timeout=remaining)
        except asyncio.TimeoutError:
            last = _timeout_error()
            if attempt >= attempts - 1:
                raise last
        except ApiError as exc:
            err = _api_to_otag(exc)
            if attempt < attempts - 1 and err.retryable:
                last = err
                continue
            raise err
        except OtagError as exc:
            if attempt < attempts - 1 and exc.retryable:
                last = exc
                continue
            raise
    raise last or _timeout_error()


async def _run_discover_retry(adapter, target: Target, options: DiscoverOptions, timeout: float, retries: int):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    attempts = retries + 1
    last: OtagError | None = None
    for attempt in range(attempts):
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise _timeout_error()
        try:
            return await asyncio.wait_for(adapter.discover(target, options), timeout=remaining)
        except asyncio.TimeoutError:
            last = _timeout_error()
            if attempt >= attempts - 1:
                raise last
        except ApiError as exc:
            err = _api_to_otag(exc)
            if attempt < attempts - 1 and err.retryable:
                last = err
                continue
            raise err
    raise last or _timeout_error()


def partial_error_for(verb: str, data: Any) -> OtagError | None:
    if not isinstance(data, dict):
        return None
    if verb == "read":
        points = data.get("points", [])
        bad = [p for p in points if p.get("quality") == "bad"]
        if bad:
            return OtagError(
                "PARTIAL_FAILURE", f"{len(bad)} of {len(points)} points failed",
                hint="Inspect data.points[].quality and data.points[].error for per-point details.",
                details={"succeeded": len(points) - len(bad), "failed": len(bad)},
            )
    if verb == "write" and not data.get("dry_run"):
        writes = data.get("writes", [])
        failed = [w for w in writes if w.get("accepted") is not True]
        if failed:
            uncertain = sum(1 for w in failed if w.get("accepted") is None)
            return OtagError(
                "PARTIAL_FAILURE", f"{len(failed)} of {len(writes)} writes not accepted",
                hint="Inspect data.writes[] for accepted/verified/error details; uncertain entries were not confirmed.",
                details={"accepted": len(writes) - len(failed), "rejected": len(failed) - uncertain, "uncertain": uncertain},
            )
    return None


def _hint_for_write(raw_argv: list[str] | None, protocol: str, verb: str) -> str:
    if raw_argv:
        import shlex
        base = " ".join(shlex.quote(a) for a in raw_argv)
        return f"re-run with --allow-write: otagent {base} --allow-write"
    return f"Re-run `otagent {protocol} {verb}` with --allow-write."


async def execute_once_async(
    protocol: str,
    verb: str,
    params: dict[str, Any],
    gopts: GlobalOptions,
    raw_argv: list[str] | None = None,
) -> tuple[dict[str, Any], int]:
    """Execute a one-shot command and return (envelope, exit_code)."""
    start = time.perf_counter()
    cmd = f"{protocol}.{verb}"

    def _finish_ok(data: Any) -> tuple[dict[str, Any], int]:
        duration = int((time.perf_counter() - start) * 1000)
        partial = partial_error_for(verb, data)
        if partial is not None:
            return failure(partial, cmd, duration, data=data), partial.exit_code
        return success(data, cmd, duration), 0

    try:
        _validate_common(protocol, verb, params, gopts)
        timeout = gopts.timeout
        if "duration" in params and params.get("duration") is not None:
            parse_duration_arg(params["duration"], "--duration")  # validate early even if duration bound handled by adapter

        # write gate precedes any adapter import / network I/O
        if verb in MUTATING_VERBS and not params.get("dry_run") and not params.get("allow_write"):
            raise OtagError(
                "WRITE_NOT_ALLOWED", f"{verb} requires --allow-write",
                hint=_hint_for_write(raw_argv, protocol, verb),
                retryable=False,
            )

        target = resolve_target(
            protocol,
            target_args=gopts.targets,
            cli=_connection_cli(params),
            timeout_cli=timeout,
            retries_cli=gopts.retries,
            password_stdin=gopts.password_stdin,
            for_discover=(verb == "discover"),
        )
        timeout = target.timeout or timeout
        retries = _with_retries_count(gopts)

        if verb == "read":
            _check_not_applicable(protocol, verb, params)
            codec = _build_codec(params) if protocol in ("modbus", "s7") else CodecOptions()
            specs = _read_specs(protocol, verb, params, gopts)
            validate_selectors(protocol, [p.selector for p in specs])
            opts = ReadOptions(codec=codec, include_raw=bool(params.get("include_raw")), attribute=params.get("attribute") or "Value")
            adapter = get_adapter(protocol)

            async def op(session):
                return await session.read(specs, opts)

            results = await _run_session_op(adapter, target, timeout, retries, op)
            return _finish_ok({"target": target.uri(), "points": [p.to_dict() for p in results]})

        if verb == "write":
            _check_not_applicable(protocol, verb, params)
            if protocol in ("opcua", "bacnet") and params.get("type") is not None:
                raise OtagError("UNSUPPORTED", f"--type is not applicable to {protocol} write", hint="The server/object data type determines the encoding.")
            codec = _build_codec(params) if protocol in ("modbus", "s7") else CodecOptions()
            items = _write_items(protocol, params, gopts)
            validate_selectors(protocol, [i.selector for i in items])
            opts = WriteOptions(codec=codec, priority=params.get("priority"), verify=bool(params.get("verify")), dry_run=bool(params.get("dry_run")))
            adapter = get_adapter(protocol)
            if opts.dry_run:
                results = await adapter.dry_run_write(target, items, opts)
            else:
                results = await _run_session_op(adapter, target, timeout, retries, lambda s: s.write(items, opts))
            return _finish_ok({"target": target.uri(), "dry_run": opts.dry_run, "writes": [r.to_dict() for r in results]})

        if verb == "browse":
            opts = BrowseOptions(
                node=params.get("node"),
                depth=params.get("depth") if params.get("depth") is not None else 1,
                limit=params.get("limit") if params.get("limit") is not None else 100,
                offset=params.get("offset") if params.get("offset") is not None else 0,
                filter=params.get("filter"),
                kind=params.get("kind") if params.get("kind") is not None else "db",
            )
            adapter = get_adapter(protocol)
            page = await _run_session_op(adapter, target, timeout, retries, lambda s: s.browse(opts))
            return _finish_ok(page.to_dict(target.uri()))

        if verb == "probe":
            adapter = get_adapter(protocol)

            async def pop(session):
                return await session.probe()

            result = await _run_session_op(adapter, target, timeout, retries, pop)
            return _finish_ok(result.to_dict(target.uri()))

        if verb == "discover":
            timeout = target.timeout or timeout
            if protocol == "modbus":
                if not target.host:
                    raise OtagError("INVALID_ARGUMENT", "modbus discover requires --host")
                units = parse_units(params.get("units") or "")
                d_opts = DiscoverOptions(units=units, timeout=timeout)
            elif protocol == "opcua":
                d_opts = DiscoverOptions(timeout=timeout)
            else:
                broadcast = params.get("broadcast")
                local = params.get("local")
                if not broadcast and not local:
                    raise OtagError("INVALID_ARGUMENT", "bacnet discover requires --broadcast or --local", hint="Example: otagent bacnet discover --broadcast 10.0.0.255 --timeout 3s")
                device_range = _parse_device_range(params["device_range"]) if params.get("device_range") else None
                d_opts = DiscoverOptions(broadcast=broadcast, local=local, device_range=device_range, timeout=timeout)
            adapter = get_adapter(protocol)
            result = await _run_discover_retry(adapter, target, d_opts, timeout, retries)
            return _finish_ok(result.data)

        if verb == "call":
            if params.get("verify"):
                raise OtagError("INVALID_ARGUMENT", "--verify is not valid for call")
            object_id = params.get("object")
            method_id = params.get("method")
            if not object_id or not method_id:
                raise OtagError("INVALID_ARGUMENT", "call requires --object and --method")
            validate_opcua_selector(object_id)
            validate_opcua_selector(method_id)
            args: list[dict[str, Any]] = []
            for raw_arg in params.get("arg") or []:
                try:
                    parsed = json.loads(raw_arg) if isinstance(raw_arg, str) else raw_arg
                except json.JSONDecodeError as exc:
                    raise OtagError("INVALID_ARGUMENT", f"--arg is not valid JSON: {exc}")
                if not isinstance(parsed, dict) or "type" not in parsed or "value" not in parsed:
                    raise OtagError("INVALID_ARGUMENT", "--arg must be a JSON object {\"type\": ..., \"value\": ...}")
                args.append(parsed)
            if params.get("dry_run"):
                return _finish_ok({"target": target.uri(), "outputs": [], "dry_run": True})
            adapter = get_adapter(protocol)
            c_opts = CallOptions(dry_run=False, args=args)
            outputs = await _run_session_op(adapter, target, timeout, retries, lambda s: s.call(object_id, method_id, c_opts))
            return _finish_ok({"target": target.uri(), "outputs": [o.to_dict() for o in outputs]})

        raise OtagError("UNSUPPORTED", f"unknown verb: {verb}")
    except OtagError as exc:
        duration = int((time.perf_counter() - start) * 1000)
        return failure(exc, cmd, duration), exc.exit_code
    except ApiError as exc:
        err = _api_to_otag(exc)
        duration = int((time.perf_counter() - start) * 1000)
        return failure(err, cmd, duration), err.exit_code
    except asyncio.TimeoutError:
        err = _timeout_error()
        duration = int((time.perf_counter() - start) * 1000)
        return failure(err, cmd, duration), err.exit_code
    except Exception as exc:  # pragma: no cover - defensive
        err = OtagError("INTERNAL", f"internal error: {type(exc).__name__}: {exc}")
        duration = int((time.perf_counter() - start) * 1000)
        return failure(err, cmd, duration), err.exit_code


def execute_once(protocol: str, verb: str, params: dict[str, Any], gopts: GlobalOptions, raw_argv: list[str] | None = None) -> tuple[dict[str, Any], int]:
    return asyncio.run(execute_once_async(protocol, verb, params, gopts, raw_argv))
