"""Single source of truth for command metadata: schema, completion and MCP.

This module deliberately does not import any protocol library.
"""

from __future__ import annotations

from typing import Any

PROTOCOLS = ("modbus", "opcua", "bacnet", "s7")

VERB_MATRIX: dict[str, tuple[str, ...]] = {
    "modbus": ("read", "write", "probe", "discover", "watch"),
    "opcua": ("read", "write", "browse", "probe", "discover", "watch", "call"),
    "bacnet": ("read", "write", "browse", "probe", "discover", "watch"),
    "s7": ("read", "write", "browse", "probe", "watch"),
}

READ_VERBS = {"read", "browse", "probe", "discover"}
MUTATING_VERBS = {"write", "call"}

CONNECTION_PARAMS: dict[str, dict[str, dict[str, Any]]] = {
    "modbus": {
        "host": {"cli": "--host", "short": "-H", "type": "string", "required": True},
        "port": {"cli": "--port", "short": "-p", "type": "integer", "default": 502},
        "unit": {"cli": "--unit", "short": "-U", "type": "integer", "default": 1, "minimum": 0, "maximum": 247},
    },
    "opcua": {
        "endpoint": {"cli": "--endpoint", "short": "-u", "type": "string", "required": True},
        "security": {"cli": "--security", "type": "string", "default": "none"},
        "username": {"cli": "--username", "type": "string"},
        "password_file": {"cli": "--password-file", "type": "string"},
    },
    "bacnet": {
        "host": {"cli": "--host", "short": "-H", "type": "string", "required": True},
        "port": {"cli": "--port", "short": "-p", "type": "integer", "default": 47808},
        "device": {"cli": "--device", "short": "-D", "type": "integer", "required": True},
    },
    "s7": {
        "host": {"cli": "--host", "short": "-H", "type": "string", "required": True},
        "port": {"cli": "--port", "short": "-p", "type": "integer", "default": 102},
        "rack": {"cli": "--rack", "short": "-r", "type": "integer", "default": 0},
        "slot": {"cli": "--slot", "short": "-s", "type": "integer", "default": 1},
    },
}

GLOBAL_FLAGS = {
    "format": {"cli": "--format", "short": "-o", "type": "string", "enum": ["auto", "json", "ndjson", "text"], "default": "auto"},
    "pretty": {"cli": "--pretty", "type": "boolean"},
    "timeout": {"cli": "--timeout", "short": "-T", "type": "string", "default": "5s"},
    "retries": {"cli": "--retries", "type": "integer", "default": 0},
    "input": {"cli": "--input", "short": "-i", "type": "string"},
    "target": {"cli": "--target", "type": "string"},
    "debug": {"cli": "--debug", "short": "-d", "type": "boolean"},
}

TYPE_ENUM = ["bool", "u8", "i8", "u16", "i16", "u32", "i32", "u64", "i64", "f32", "f64", "string", "raw"]

SELECTOR_META: dict[str, dict[str, Any]] = {
    "modbus": {
        "pattern": "^(coil|di|hr|ir):(0|[1-9][0-9]*)$",
        "address_base": 0,
        "examples": ["hr:0", "coil:3"],
    },
    "opcua": {
        "pattern": "^(ns=[0-9]+;)?(i=[0-9]+|s=.*|g=[0-9a-fA-F-]+|b=.*)$",
        "address_base": None,
        "examples": ['ns=2;s=Temp', 'i=2258'],
    },
    "bacnet": {
        "pattern": "^[a-z][a-z0-9-]*:[0-9]+/[a-z][a-z0-9-]*$",
        "address_base": None,
        "examples": ["analog-input:1/present-value", "device:100/object-name"],
    },
    "s7": {
        "pattern": "^(DB[0-9]+\\.DB(X|B|W|D)[0-9]+(\\.[0-7])?|[MIQ][0-9]+\\.[0-7]|[MIQ](B|W|D)[0-9]+)$",
        "address_base": 0,
        "examples": ["DB1.DBD0", "DB1.DBW4", "M0.0"],
    },
}

VERB_PARAMS: dict[str, dict[str, Any]] = {
    "read": {
        "selector": {"type": "array", "required": True, "positional": True},
        "type": {"cli": "--type", "short": "-t", "enum": TYPE_ENUM},
        "count": {"cli": "--count", "short": "-n", "type": "integer", "minimum": 1, "default": 1},
        "include_raw": {"cli": "--include-raw", "type": "boolean"},
        "word_order": {"cli": "--word-order", "enum": ["big", "little"], "default": "big"},
        "byte_order": {"cli": "--byte-order", "enum": ["big", "little"], "default": "big"},
        "layout": {"cli": "--layout", "enum": ["abcd", "cdab", "badc", "dcba"]},
        "attribute": {"cli": "--attribute", "short": "-a", "type": "string", "default": "Value"},
    },
    "write": {
        "selector": {"type": "array", "required": True, "positional": True},
        "value": {"cli": "--value", "type": "array", "required": True},
        "type": {"cli": "--type", "short": "-t", "enum": TYPE_ENUM},
        "verify": {"cli": "--verify", "type": "boolean"},
        "dry_run": {"cli": "--dry-run", "type": "boolean"},
        "allow_write": {"cli": "--allow-write", "type": "boolean"},
        "priority": {"cli": "--priority", "type": "integer", "minimum": 1, "maximum": 16},
    },
    "browse": {
        "node": {"cli": "--node", "type": "string", "default": "i=85"},
        "depth": {"cli": "--depth", "type": "integer", "minimum": 1, "default": 1},
        "limit": {"cli": "--limit", "type": "integer", "minimum": 1, "default": 100},
        "offset": {"cli": "--offset", "type": "integer", "minimum": 0, "default": 0},
        "filter": {"cli": "--filter", "type": "string"},
        "kind": {"cli": "--kind", "enum": ["db", "fb", "fc", "all"], "default": "db"},
    },
    "probe": {},
    "discover": {
        "broadcast": {"cli": "--broadcast", "type": "string"},
        "local": {"cli": "--local", "type": "string"},
        "device_range": {"cli": "--device-range", "type": "string"},
        "units": {"cli": "--units", "type": "string"},
    },
    "watch": {
        "selector": {"type": "array", "required": True, "positional": True},
        "count": {"cli": "--count", "short": "-n", "type": "integer", "minimum": 1},
        "duration": {"cli": "--duration", "type": "string"},
        "interval": {"cli": "--interval", "type": "string", "default": "1s"},
        "type": {"cli": "--type", "short": "-t", "enum": TYPE_ENUM},
        "count_elems": {"cli": "--count", "short": "-n", "type": "integer", "minimum": 1, "default": 1},
        "include_raw": {"cli": "--include-raw", "type": "boolean"},
        "word_order": {"cli": "--word-order", "enum": ["big", "little"], "default": "big"},
        "byte_order": {"cli": "--byte-order", "enum": ["big", "little"], "default": "big"},
        "layout": {"cli": "--layout", "enum": ["abcd", "cdab", "badc", "dcba"]},
        "attribute": {"cli": "--attribute", "short": "-a", "type": "string", "default": "Value"},
    },
    "call": {
        "object": {"cli": "--object", "type": "string", "required": True},
        "method": {"cli": "--method", "type": "string", "required": True},
        "arg": {"cli": "--arg", "type": "array"},
        "allow_write": {"cli": "--allow-write", "type": "boolean"},
        "dry_run": {"cli": "--dry-run", "type": "boolean"},
    },
}

# Options that are not valid for a given protocol/verb.
UNSUPPORTED_BY_PROTOCOL: dict[str, set[str]] = {
    "opcua": {"type", "count", "count_elems", "word_order", "byte_order", "layout"},
    "bacnet": {"type", "count", "count_elems", "word_order", "byte_order", "layout", "attribute"},
    "s7": {"attribute"},
    "modbus": {"attribute"},
}
UNSUPPORTED_OPTIONS: dict[tuple[str, str], set[str]] = {
    ("bacnet", "browse"): {"depth", "node"},
    ("s7", "browse"): {"depth", "node"},
    ("modbus", "browse"): {"depth", "node", "kind"},
    ("opcua", "browse"): {"kind"},
    ("modbus", "watch"): {"attribute"},
    ("bacnet", "watch"): {"attribute"},
    ("s7", "watch"): {"attribute"},
    ("modbus", "write"): {"priority"},
    ("opcua", "write"): {"priority"},
    ("s7", "write"): {"priority"},
    ("bacnet", "read"): {"attribute"},
}

COMMAND_SUMMARIES: dict[str, str] = {
    "read": "Read one or more points.",
    "write": "Write one or more points (requires --allow-write).",
    "browse": "Browse the address space, objects or blocks.",
    "probe": "Check connectivity and read device identity.",
    "discover": "Discover devices or endpoints (explicit scope required).",
    "watch": "Stream bounded samples over time (requires --count or --duration).",
    "call": "Invoke an OPC UA method (requires --allow-write).",
}

COMMAND_EXAMPLES: dict[str, list[list[str]]] = {
    "modbus.read": [["otagent", "modbus", "read", "--host", "10.0.0.5", "--unit", "1", "hr:0", "--count", "2", "--type", "u16"]],
    "modbus.write": [["otagent", "modbus", "write", "--host", "10.0.0.5", "--unit", "1", "--allow-write", "hr:10", "--value", "25.5", "--type", "f32"]],
    "modbus.probe": [["otagent", "modbus", "probe", "--host", "10.0.0.5", "--unit", "1"]],
    "modbus.discover": [["otagent", "modbus", "discover", "--host", "10.0.0.5", "--units", "1-16"]],
    "modbus.watch": [["otagent", "modbus", "watch", "--host", "10.0.0.5", "hr:0", "--count", "5", "--interval", "1s", "--format", "ndjson"]],
    "opcua.read": [["otagent", "opcua", "read", "--endpoint", "opc.tcp://10.0.0.5:4840", "ns=2;s=Temp"]],
    "opcua.write": [["otagent", "opcua", "write", "--endpoint", "opc.tcp://10.0.0.5:4840", "--allow-write", "ns=2;s=Setpoint", "--value", "42.5"]],
    "opcua.browse": [["otagent", "opcua", "browse", "--endpoint", "opc.tcp://10.0.0.5:4840", "--node", "ns=0;i=85", "--depth", "1"]],
    "opcua.probe": [["otagent", "opcua", "probe", "--endpoint", "opc.tcp://10.0.0.5:4840"]],
    "opcua.discover": [["otagent", "opcua", "discover", "--endpoint", "opc.tcp://10.0.0.5:4840"]],
    "opcua.watch": [["otagent", "opcua", "watch", "--endpoint", "opc.tcp://10.0.0.5:4840", "ns=2;s=Temp", "--duration", "10s", "--format", "ndjson"]],
    "opcua.call": [["otagent", "opcua", "call", "--endpoint", "opc.tcp://10.0.0.5:4840", "--allow-write", "--object", "ns=2;i=1001", "--method", "ns=2;i=1002", "--arg", '{"type":"Int32","value":5}']],
    "bacnet.read": [["otagent", "bacnet", "read", "--host", "10.0.0.20", "--device", "100", "analog-input:1/present-value"]],
    "bacnet.write": [["otagent", "bacnet", "write", "--host", "10.0.0.20", "--device", "100", "--allow-write", "analog-output:1/present-value", "--value", "42.5", "--priority", "8"]],
    "bacnet.browse": [["otagent", "bacnet", "browse", "--host", "10.0.0.20", "--device", "100", "--limit", "100"]],
    "bacnet.probe": [["otagent", "bacnet", "probe", "--host", "10.0.0.20", "--device", "100"]],
    "bacnet.discover": [["otagent", "bacnet", "discover", "--broadcast", "10.0.0.255", "--timeout", "3s"]],
    "bacnet.watch": [["otagent", "bacnet", "watch", "--host", "10.0.0.20", "--device", "100", "analog-input:1/present-value", "--count", "5", "--interval", "1s", "--format", "ndjson"]],
    "s7.read": [["otagent", "s7", "read", "--host", "10.0.0.5", "--rack", "0", "--slot", "1", "DB1.DBD0", "--type", "f32"]],
    "s7.write": [["otagent", "s7", "write", "--host", "10.0.0.5", "--rack", "0", "--slot", "1", "--allow-write", "DB1.DBD4", "--value", "42", "--type", "i32"]],
    "s7.browse": [["otagent", "s7", "browse", "--host", "10.0.0.5", "--rack", "0", "--slot", "1", "--kind", "db"]],
    "s7.probe": [["otagent", "s7", "probe", "--host", "10.0.0.5", "--rack", "0", "--slot", "1"]],
    "s7.watch": [["otagent", "s7", "watch", "--host", "10.0.0.5", "DB1.DBD0", "--type", "f32", "--count", "5", "--interval", "1s", "--format", "ndjson"]],
}

SHORT_FLAGS: dict[str, dict[str, str]] = {
    "common": {
        "--format": "-o", "--timeout": "-T", "--input": "-i", "--debug": "-d",
        "--type": "-t", "--count": "-n",
    },
    "modbus": {"--host": "-H", "--port": "-p", "--unit": "-U"},
    "opcua": {"--endpoint": "-u", "--attribute": "-a"},
    "bacnet": {"--host": "-H", "--port": "-p", "--device": "-D"},
    "s7": {"--host": "-H", "--port": "-p", "--rack": "-r", "--slot": "-s"},
}

ERRORS_BY_VERB: dict[str, list[str]] = {
    "read": ["INVALID_ARGUMENT", "UNSUPPORTED", "CONNECTION_FAILED", "TIMEOUT", "PROTOCOL_ERROR", "DEVICE_ERROR", "NOT_FOUND", "PARTIAL_FAILURE"],
    "write": ["INVALID_ARGUMENT", "UNSUPPORTED", "WRITE_NOT_ALLOWED", "CONNECTION_FAILED", "TIMEOUT", "PROTOCOL_ERROR", "DEVICE_ERROR", "PARTIAL_FAILURE"],
    "browse": ["INVALID_ARGUMENT", "UNSUPPORTED", "CONNECTION_FAILED", "TIMEOUT", "PROTOCOL_ERROR", "DEVICE_ERROR", "NOT_FOUND"],
    "probe": ["INVALID_ARGUMENT", "CONNECTION_FAILED", "TIMEOUT", "AUTH_FAILED", "PROTOCOL_ERROR"],
    "discover": ["INVALID_ARGUMENT", "UNSUPPORTED", "CONNECTION_FAILED", "TIMEOUT"],
    "watch": ["INVALID_ARGUMENT", "UNSUPPORTED", "CONNECTION_FAILED", "TIMEOUT", "PROTOCOL_ERROR", "DEVICE_ERROR", "PARTIAL_FAILURE"],
    "call": ["INVALID_ARGUMENT", "UNSUPPORTED", "WRITE_NOT_ALLOWED", "CONNECTION_FAILED", "TIMEOUT", "PROTOCOL_ERROR", "DEVICE_ERROR"],
}


def command_ids() -> list[str]:
    return [f"{p}.{v}" for p in PROTOCOLS for v in VERB_MATRIX[p]]


def get_command(command_id: str) -> dict[str, Any]:
    if "." not in command_id:
        raise KeyError(command_id)
    protocol, verb = command_id.split(".", 1)
    if protocol not in VERB_MATRIX or verb not in VERB_MATRIX[protocol]:
        raise KeyError(command_id)
    return build_command(protocol, verb)


def _build_params(protocol: str, verb: str) -> dict[str, Any]:
    props: dict[str, Any] = {}
    required: list[str] = []
    for name, meta in CONNECTION_PARAMS[protocol].items():
        prop: dict[str, Any] = {"type": meta["type"], "description": f"{meta['cli']}"}
        for key in ("enum", "default", "minimum", "maximum"):
            if key in meta:
                prop[key] = meta[key]
        props[name] = prop
        if meta.get("required"):
            if protocol == "bacnet" and verb == "discover":
                continue
            if protocol == "modbus" and verb == "discover":
                continue
            if protocol == "opcua" and verb == "discover":
                # endpoint still required for opcua discover
                required.append("endpoint")
                continue
            required.append(name)
    props["target"] = {"type": "string", "description": "Named target or canonical URI (--target)"}
    verb_meta = VERB_PARAMS.get(verb, {})
    for name, meta in verb_meta.items():
        if name == "selector":
            continue
        unsupported = UNSUPPORTED_BY_PROTOCOL.get(protocol, set()) | UNSUPPORTED_OPTIONS.get((protocol, verb), set())
        if name in unsupported:
            continue
        prop = {"type": meta.get("type", "string"), "description": f"{meta.get('cli', name)}"}
        for key in ("enum", "default", "minimum", "maximum"):
            if key in meta:
                prop[key] = meta[key]
        props[name] = prop
        if meta.get("required"):
            required.append(name)
    if verb == "read" or verb == "write" or verb == "watch":
        props["selector"] = {
            "type": "array",
            "description": "Positional protocol selector(s)",
            "items": {"type": "string", "pattern": SELECTOR_META[protocol]["pattern"]},
        }
        if verb != "watch":
            required.append("selector")
        else:
            required.append("selector")
    return {"type": "object", "properties": props, "required": sorted(set(required)), "additionalProperties": False}


def build_command(protocol: str, verb: str) -> dict[str, Any]:
    cid = f"{protocol}.{verb}"
    entry: dict[str, Any] = {
        "name": cid,
        "mcp_tool": f"{protocol}_{verb}",
        "protocol": protocol,
        "verb": verb,
        "mutating": verb in MUTATING_VERBS,
        "requires_allow_write": verb in MUTATING_VERBS,
        "summary": f"{COMMAND_SUMMARIES[verb]} ({protocol})",
        "parameters": _build_params(protocol, verb),
        "result_schema": {"type": "object", "description": f"data payload for {cid}; see docs/cli-spec.md"},
        "errors": ERRORS_BY_VERB[verb],
        "shorthands": {
            "omit_verb_read": verb == "read",
            "short_flags": {**SHORT_FLAGS["common"], **SHORT_FLAGS[protocol]},
        },
        "examples": [{"argv": argv} for argv in COMMAND_EXAMPLES.get(cid, [])],
    }
    if verb in ("read", "write", "watch"):
        sel = dict(SELECTOR_META[protocol])
        sel["positional"] = True
        if protocol in ("modbus", "s7"):
            sel["accepted_types"] = TYPE_ENUM
        entry["selector"] = sel
    return entry


def all_commands() -> list[dict[str, Any]]:
    return [build_command(p, v) for p in PROTOCOLS for v in VERB_MATRIX[p]]
