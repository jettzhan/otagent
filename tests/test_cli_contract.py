import json
import textwrap

import pytest

from otagent.cli.main import normalize_argv
from otagent.core.errors import OtagError
from tests.conftest import parse_json, run_cli


def test_version_contract():
    proc = run_cli(["version", "--format", "json"])
    assert proc.returncode == 0
    env = parse_json(proc)
    assert env["ok"] is True and env["error"] is None
    assert env["data"] == {"version": "0.1.0", "schema_version": 1}
    assert env["meta"]["command"] == "version" and env["meta"]["schema_version"] == 1
    proc = run_cli(["--version"])
    assert proc.returncode == 0 and proc.stdout.strip() == "otagent 0.1.0"


def test_bare_invocation_and_usage_errors_are_json():
    proc = run_cli([])
    assert proc.returncode == 2
    proc = run_cli(["modbus", "read", "--badflag", "--format", "json"])
    assert proc.returncode == 2
    env = parse_json(proc)
    assert env["ok"] is False and env["error"]["code"] == "INVALID_ARGUMENT"
    assert env["meta"]["schema_version"] == 1
    proc = run_cli(["modbus", "--format", "json"])
    assert proc.returncode == 2
    env = parse_json(proc)
    assert env["error"]["code"] == "INVALID_ARGUMENT" and "verb" in env["error"]["message"]


def test_unknown_protocol_and_invalid_selector():
    proc = run_cli(["bogus", "read", "--format", "json"])
    assert proc.returncode == 2
    assert parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    proc = run_cli(["modbus", "read", "--host", "127.0.0.1", "hr:-1", "--format", "json"])
    assert proc.returncode == 2
    env = parse_json(proc)
    assert env["error"]["code"] == "INVALID_ARGUMENT"
    assert "hr:0" in env["error"]["hint"]
    # missing selector
    proc = run_cli(["modbus", "read", "--host", "127.0.0.1", "--format", "json"])
    assert proc.returncode == 2
    assert parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"


def test_schema_contract():
    proc = run_cli(["schema", "--format", "json"])
    assert proc.returncode == 0
    env = parse_json(proc)
    data = env["data"]
    assert data["schema_version"] == 1 and data["otagent_version"] == "0.1.0"
    ids = {c["name"] for c in data["commands"]}
    assert "modbus.read" in ids and "opcua.call" in ids and "s7.browse" in ids
    assert "modbus.browse" not in ids and "s7.discover" not in ids and "bacnet.call" not in ids
    cmd = next(c for c in data["commands"] if c["name"] == "modbus.read")
    assert cmd["mutating"] is False and cmd["requires_allow_write"] is False
    assert cmd["selector"]["address_base"] == 0 and cmd["selector"]["positional"] is True
    assert "host" in cmd["parameters"]["required"] and "selector" in cmd["parameters"]["required"]
    assert cmd["parameters"]["properties"]["host"]["type"] == "string"
    assert cmd["parameters"]["required"] and "selectors" not in cmd["parameters"]["properties"]
    write = next(c for c in data["commands"] if c["name"] == "opcua.write")
    assert write["mutating"] is True and write["requires_allow_write"] is True
    assert write["mcp_tool"] == "opcua_write"
    assert any("--allow-write" in ex["argv"] for ex in write["examples"])

    proc = run_cli(["schema", "modbus.read", "--format", "json"])
    assert proc.returncode == 0
    assert len(parse_json(proc)["data"]["commands"]) == 1
    proc = run_cli(["schema", "nope.read", "--format", "json"])
    assert proc.returncode == 2
    env = parse_json(proc)
    assert env["error"]["code"] == "INVALID_ARGUMENT" and "modbus.read" in env["error"]["hint"]


def test_format_rules():
    proc = run_cli(["modbus", "read", "--host", "127.0.0.1", "hr:0", "--format", "ndjson"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    proc = run_cli(["modbus", "watch", "--host", "127.0.0.1", "hr:0", "--count", "1", "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"


def _closed_port():
    import socket

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_write_gate_precedes_network_and_dry_run_offline():
    port = _closed_port()
    # write without permission fails with WRITE_NOT_ALLOWED (not CONNECTION_FAILED)
    proc = run_cli(["modbus", "write", "--host", "127.0.0.1", "--port", str(port), "hr:10", "--value", "25.5", "--type", "f32", "--format", "json"])
    assert proc.returncode == 3
    env = parse_json(proc)
    assert env["error"]["code"] == "WRITE_NOT_ALLOWED" and env["error"]["retryable"] is False
    assert "--allow-write" in env["error"]["hint"]
    assert env["meta"]["command"] == "modbus.write"
    # dry-run never connects and never needs --allow-write
    proc = run_cli(["modbus", "write", "--host", "127.0.0.1", "--port", str(port), "--dry-run", "hr:10", "--value", "25.5", "--type", "f32", "--format", "json"])
    assert proc.returncode == 0
    env = parse_json(proc)
    w = env["data"]["writes"][0]
    assert env["data"]["dry_run"] is True
    assert w == {"selector": "hr:10", "type": "f32", "value": 25.5, "accepted": None, "verified": None, "readback": None, "encoded": "41cc0000"}
    # opcua call dry-run offline too
    proc = run_cli(["opcua", "call", "--endpoint", "opc.tcp://127.0.0.1:1/x", "--dry-run", "--object", "ns=2;i=1", "--method", "ns=2;i=2", "--format", "json"])
    assert proc.returncode == 0 and parse_json(proc)["data"]["dry_run"] is True


def test_option_validation():
    proc = run_cli(["modbus", "read", "--host", "127.0.0.1", "hr:0", "--allow-write", "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    proc = run_cli(["modbus", "write", "--host", "127.0.0.1", "hr:0", "--value", "1", "--type", "u16", "--retries", "2", "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    # --type is not applicable to OPC UA / BACnet
    proc = run_cli(["opcua", "read", "--endpoint", "opc.tcp://127.0.0.1:1/x", "--type", "f32", "ns=2;s=Temp", "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "UNSUPPORTED"
    proc = run_cli(["bacnet", "read", "--host", "127.0.0.1", "--device", "1", "--type", "f32", "analog-input:1/present-value", "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "UNSUPPORTED"
    proc = run_cli(["bacnet", "browse", "--host", "127.0.0.1", "--device", "1", "--depth", "2", "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "UNSUPPORTED"
    proc = run_cli(["modbus", "read", "--host", "127.0.0.1", "hr:0", "--layout", "abcd", "--byte-order", "big", "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    proc = run_cli(["modbus", "read", "--host", "127.0.0.1", "hr:0", "--type", "nope", "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"


def test_password_stdin_input_conflict():
    proc = run_cli(["opcua", "read", "--endpoint", "opc.tcp://127.0.0.1:1/x", "--password-stdin", "--input", "-", "--format", "json"], input_text="[]\n")
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"


def test_no_write_inference_in_shorthand():
    proc = run_cli(["modbus", "--host", "127.0.0.1", "hr:0", "--value", "1", "--format", "json"])
    assert proc.returncode == 2
    env = parse_json(proc)
    assert env["error"]["code"] == "INVALID_ARGUMENT"
    assert env["meta"]["command"] == "otagent"


def test_normalize_argv(tmp_path, monkeypatch):
    cfg = tmp_path / "config.toml"
    cfg.write_text(textwrap.dedent("""
        [targets.plc1]
        protocol = "modbus"
        host = "10.0.0.5"
        unit = 1
        [targets.ua1]
        protocol = "opcua"
        endpoint = "opc.tcp://10.0.0.5:4840"
    """), encoding="utf-8")
    monkeypatch.setenv("OTAGENT_CONFIG", str(cfg))
    assert normalize_argv(["modbus", "-H", "10.0.0.5", "hr:0"]) == ["modbus", "read", "-H", "10.0.0.5", "hr:0"]
    assert normalize_argv(["modbus", "write", "hr:0", "--value", "1"]) == ["modbus", "write", "hr:0", "--value", "1"]
    assert normalize_argv(["modbus", "probe", "-H", "10.0.0.5"]) == ["modbus", "probe", "-H", "10.0.0.5"]
    assert normalize_argv(["modbus", "-H", "10.0.0.5", "@plc1", "hr:0"]) == ["--target", "plc1", "modbus", "read", "-H", "10.0.0.5", "hr:0"]
    assert normalize_argv(["@plc1", "hr:0"]) == ["--target", "plc1", "modbus", "read", "hr:0"]
    assert normalize_argv(["@plc1", "write", "hr:0", "--value", "1"]) == ["--target", "plc1", "modbus", "write", "hr:0", "--value", "1"]
    assert normalize_argv(["@ua1", "ns=2;s=Temp"]) == ["--target", "ua1", "opcua", "read", "ns=2;s=Temp"]
    assert normalize_argv(["--format", "json", "modbus", "hr:0"]) == ["--format", "json", "modbus", "read", "hr:0"]
    assert normalize_argv(["modbus", "hr:0", "--format", "json", "--timeout", "2s"]) == ["--format", "json", "--timeout", "2s", "modbus", "read", "hr:0"]
    assert normalize_argv(["schema", "modbus.read"]) == ["schema", "modbus.read"]
    with pytest.raises(OtagError):
        normalize_argv(["-u", "opc.tcp://h:4840", "ns=2;s=Temp"])
    with pytest.raises(OtagError):
        normalize_argv(["@missing", "hr:0"])


def test_shorthand_json_result_matches_canonical(modbus_server):
    base = ["--host", modbus_server["host"], "--port", str(modbus_server["port"]), "hr:0", "--type", "f32"]
    short = run_cli(["modbus", *base, "--format", "json"])
    canonical = run_cli(["modbus", "read", *base, "--format", "json"])
    assert short.returncode == canonical.returncode == 0
    a, b = parse_json(short), parse_json(canonical)
    a["meta"].pop("duration_ms")
    b["meta"].pop("duration_ms")
    a["data"]["points"][0].pop("timestamp")
    b["data"]["points"][0].pop("timestamp")
    assert a == b


def test_profile_and_at_shorthand(tmp_path, modbus_server):
    cfg = tmp_path / "config.toml"
    cfg.write_text(textwrap.dedent(f"""
        [targets.plc1]
        protocol = "modbus"
        host = "{modbus_server['host']}"
        port = {modbus_server['port']}
        unit = 1
    """), encoding="utf-8")
    env = {"OTAGENT_CONFIG": str(cfg)}
    proc = run_cli(["@plc1", "hr:2", "--format", "json"], env=env)
    assert proc.returncode == 0
    data = parse_json(proc)["data"]
    assert data["points"][0]["value"] == 230
    assert data["target"] == f"modbus://{modbus_server['host']}:{modbus_server['port']}?unit=1"
    proc = run_cli(["modbus", "read", "--target", "plc1", "hr:2", "--format", "json"], env=env)
    assert proc.returncode == 0
    # explicit option overrides profile
    proc = run_cli(["@plc1", "hr:2", "--type", "u16", "--format", "json"], env=env)
    assert proc.returncode == 0
    # protocol mismatch
    proc = run_cli(["opcua", "read", "@plc1", "ns=2;s=Temp", "--format", "json"], env=env)
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    # unknown target
    proc = run_cli(["@nope", "hr:0", "--format", "json"], env=env)
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INPUT_ERROR"
