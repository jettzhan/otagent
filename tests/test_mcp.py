import json

from tests.conftest import run_cli


def _mcp(messages, args=(), env=None):
    payload = "\n".join(json.dumps(m) for m in messages) + "\n"
    proc = run_cli(["mcp", *args], env=env, input_text=payload, timeout=30)
    assert proc.returncode == 0, proc.stderr
    responses = {}
    for line in proc.stdout.strip().splitlines():
        msg = json.loads(line)
        responses[msg.get("id")] = msg
    return responses


INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}}


def _tool_names(resp):
    return [t["name"] for t in resp["result"]["tools"]]


def test_initialize_list_tools_default_read_only():
    resp = _mcp([
        INIT,
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "ping", "params": {}},
    ])
    init = resp[1]["result"]
    assert init["protocolVersion"] == "2025-06-18"
    assert init["serverInfo"]["name"] == "otagent" and init["serverInfo"]["version"] == "0.1.0"
    assert init["capabilities"]["tools"]["listChanged"] is False
    names = _tool_names(resp[2])
    assert "modbus_read" in names and "opcua_browse" in names and "s7_probe" in names and "bacnet_read" in names
    assert "modbus_write" not in names and "opcua_write" not in names and "opcua_call" not in names
    assert not any(n.endswith("_watch") for n in names)
    read_tool = next(t for t in resp[2]["result"]["tools"] if t["name"] == "modbus_read")
    assert read_tool["annotations"]["readOnlyHint"] is True
    schema = read_tool["inputSchema"]
    assert "selectors" in schema["properties"] and "selector" not in schema["properties"]
    assert "host" in schema["required"] and "selectors" in schema["required"]
    assert resp[3]["result"] == {}


def test_allow_write_and_protocol_filter():
    resp = _mcp([
        INIT,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    ], args=["--allow-write", "--protocols", "modbus,opcua"])
    names = _tool_names(resp[2])
    assert "modbus_write" in names and "opcua_write" in names and "opcua_call" in names
    assert "s7_read" not in names and "bacnet_read" not in names
    write_tool = next(t for t in resp[2]["result"]["tools"] if t["name"] == "modbus_write")
    assert write_tool["annotations"]["destructiveHint"] is True and write_tool["annotations"]["readOnlyHint"] is False

    # env opt-in enables write tools too
    resp = _mcp([INIT, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}],
                env={"OTAGENT_MCP_ALLOW_WRITE": "1"})
    assert "modbus_write" in _tool_names(resp[2])


def test_tool_call_read_and_write_gating(modbus_server):
    call_read = {
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "modbus_read", "arguments": {"host": modbus_server["host"], "port": modbus_server["port"], "selectors": ["hr:2"], "count": 2}},
    }
    call_write_disabled = {
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "modbus_write", "arguments": {"host": modbus_server["host"], "port": modbus_server["port"], "selectors": ["hr:10"], "value": [9], "type": "u16"}},
    }
    resp = _mcp([INIT, call_read, call_write_disabled])
    result = resp[2]["result"]
    env = json.loads(result["content"][0]["text"])
    assert env["ok"] is True and env["data"]["points"][0]["value"] == [230, 5]
    assert env["meta"]["command"] == "modbus.read"
    assert result["structuredContent"] == env
    assert result["isError"] is False
    assert resp[3]["result"]["isError"] is True
    disabled = json.loads(resp[3]["result"]["content"][0]["text"])
    assert disabled["ok"] is False and disabled["error"]["code"] == "INVALID_ARGUMENT"

    # with --allow-write the write tool exists and is gated only at registration time
    resp = _mcp([INIT, {**call_write_disabled, "id": 4}], args=["--allow-write"])
    result = resp[4]["result"]
    env = json.loads(result["content"][0]["text"])
    assert env["ok"] is True and env["data"]["writes"][0]["accepted"] is True
    assert result["isError"] is False


def test_tool_call_errors_and_protocol_errors(modbus_server):
    resp = _mcp([
        INIT,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "modbus_read", "arguments": {"host": modbus_server["host"], "port": modbus_server["port"], "selectors": ["hr:60000"]}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "bogus/method", "params": {}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
         "params": {"name": "modbus_read", "arguments": {"host": modbus_server["host"], "port": modbus_server["port"], "selectors": ["hr:2"], "target": "plc1"}}},
    ])
    env = json.loads(resp[2]["result"]["content"][0]["text"])
    assert env["ok"] is False and env["error"]["code"] == "PARTIAL_FAILURE"
    assert resp[2]["result"]["isError"] is True
    assert resp[3]["result"]["isError"] is True
    assert resp[4]["error"]["code"] == -32601
    # unknown target via MCP argument returns structured error envelope
    env = json.loads(resp[5]["result"]["content"][0]["text"])
    assert env["ok"] is False and env["error"]["code"] == "INPUT_ERROR"


def test_parse_error():
    proc = run_cli(["mcp"], input_text="{not json\n")
    assert proc.returncode == 0
    msg = json.loads(proc.stdout.strip())
    assert msg["error"]["code"] == -32700
