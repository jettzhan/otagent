"""Minimal MCP server over stdio (newline-delimited JSON-RPC 2.0).

Tools are generated from `core.spec` (single source of truth). Each tool call
opens and closes its own one-shot protocol session.
"""

from __future__ import annotations

import copy
import json
import sys
from typing import Any

from otagent import __version__
from otagent.core.errors import OtagError
from otagent.core.spec import PROTOCOLS, VERB_MATRIX, build_command
from otagent.executor import GlobalOptions, execute_once_async

_MUTATING = {"write", "call"}


def _build_tool(protocol: str, verb: str) -> dict[str, Any]:
    cmd = build_command(protocol, verb)
    params = copy.deepcopy(cmd["parameters"])
    props = params.get("properties", {})
    if "selector" in props:
        props["selectors"] = props.pop("selector")
        required = [r if r != "selector" else "selectors" for r in params.get("required", [])]
        params["required"] = required
    # MCP tools accept target/timeout/retries as optional arguments too
    props.setdefault("target", {"type": "string", "description": "Named target or canonical URI"})
    props.setdefault("input", {"type": "string", "description": "Batch JSON input (not supported for watch)"})
    props.setdefault("timeout", {"type": "string", "description": "Total timeout, e.g. 5s"})
    props.setdefault("retries", {"type": "integer", "description": "Retries for read-only verbs"})
    annotations: dict[str, Any] = {"title": cmd["name"]}
    if cmd["mutating"]:
        annotations.update({"readOnlyHint": False, "destructiveHint": True})
    else:
        annotations.update({"readOnlyHint": True, "destructiveHint": False})
    return {
        "name": cmd["mcp_tool"],
        "description": cmd["summary"],
        "inputSchema": params,
        "annotations": annotations,
    }


def _arguments_to_params(arguments: dict[str, Any], protocol: str, verb: str, allow_write: bool) -> tuple[dict[str, Any], GlobalOptions]:
    args = dict(arguments or {})
    gopts = GlobalOptions(format="json")
    target = args.pop("target", None)
    if target is not None:
        gopts.targets = (str(target),)
    if args.get("timeout") is not None:
        from otagent.core.util import parse_duration

        gopts.timeout = parse_duration(str(args.pop("timeout")))
    else:
        args.pop("timeout", None)
    if args.get("retries") is not None:
        gopts.retries = int(args.pop("retries"))
    else:
        args.pop("retries", None)
    if args.get("input") is not None:
        gopts.input_file = str(args.pop("input"))
    else:
        args.pop("input", None)

    params: dict[str, Any] = {}
    for key in (
        "host", "port", "unit", "endpoint", "device", "rack", "slot", "security", "username", "password_file",
        "type", "count", "include_raw", "word_order", "byte_order", "layout", "attribute", "verify", "dry_run",
        "priority", "node", "depth", "limit", "offset", "filter", "kind", "broadcast", "local", "device_range",
        "units", "object", "method",
    ):
        if key in args:
            params[key] = args[key]
    params["selectors"] = args.get("selectors") or []
    if verb == "write":
        val = args.get("value")
        if val is None:
            params["value"] = []
        elif isinstance(val, list):
            params["value"] = val
        else:
            params["value"] = [val]
        if verb == "write" and allow_write:
            params["allow_write"] = True
    elif verb == "call":
        a = args.get("arg")
        params["arg"] = a if isinstance(a, list) else ([] if a is None else [a])
        if allow_write:
            params["allow_write"] = True
    elif verb == "watch":
        params["count"] = args.get("count")
        params["duration"] = args.get("duration")
        params["interval"] = args.get("interval")
    return params, gopts


def build_tools(allow_write: bool = False, protocols: str | None = None) -> list[dict[str, Any]]:
    selected = list(PROTOCOLS)
    if protocols:
        selected = [p.strip() for p in protocols.split(",") if p.strip() in VERB_MATRIX]
    tools = []
    for p in selected:
        for v in VERB_MATRIX[p]:
            if v == "watch":
                continue  # streaming watch is not exposed as a blocking tool
            if v in _MUTATING and not allow_write:
                continue
            tools.append(_build_tool(p, v))
    return tools


def handle_message(message: dict[str, Any], tools: list[dict[str, Any]], allow_write: bool) -> dict[str, Any] | None:
    method = message.get("method")
    msg_id = message.get("id")
    is_notification = "id" not in message
    params = message.get("params") or {}
    if method == "initialize":
        version = params.get("protocolVersion") or "2025-06-18"
        result = {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "otagent", "version": __version__},
        }
        return None if is_notification else {"jsonrpc": "2.0", "id": msg_id, "result": result}
    if method in ("notifications/initialized", "notifications/cancelled", "initialized"):
        return None
    if method == "ping":
        return None if is_notification else {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return None if is_notification else {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": tools}}
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        tool = next((t for t in tools if t["name"] == name), None)
        if tool is None:
            result = {
                "content": [{"type": "text", "text": json.dumps({"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": f"unknown or disabled tool: {name}"}}, ensure_ascii=False)}],
                "isError": True,
            }
            return {"jsonrpc": "2.0", "id": msg_id, "result": result}
        protocol, verb = name.split("_", 1)
        try:
            cmd_params, gopts = _arguments_to_params(arguments, protocol, verb, allow_write)
            import asyncio

            env, _code = asyncio.run(execute_once_async(protocol, verb, cmd_params, gopts))
        except Exception as exc:
            env = {
                "ok": False, "data": None,
                "error": {"code": "INVALID_ARGUMENT", "message": str(exc), "hint": None, "retryable": False, "details": {}},
                "meta": {"schema_version": 1, "command": f"{protocol}.{verb}", "version": __version__, "duration_ms": 0},
            }
        text = json.dumps(env, ensure_ascii=False, allow_nan=False)
        result = {"content": [{"type": "text", "text": text}], "structuredContent": env, "isError": not env.get("ok", False)}
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}
    if is_notification:
        return None
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"method not found: {method}"}}


def run_mcp_server(allow_write: bool = False, protocols: str | None = None) -> None:
    if not allow_write and "OTAGENT_MCP_ALLOW_WRITE" in __import__("os").environ:
        allow_write = __import__("os").environ.get("OTAGENT_MCP_ALLOW_WRITE", "").lower() in ("1", "true", "yes")
    tools = build_tools(allow_write=allow_write, protocols=protocols)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}) + "\n")
            sys.stdout.flush()
            continue
        if not isinstance(message, dict):
            continue
        response = handle_message(message, tools, allow_write)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False, allow_nan=False) + "\n")
            sys.stdout.flush()
