import json

import pytest

from tests.conftest import parse_json, run_cli


def _args(server, *rest):
    return ["--host", server["host"], "--port", str(server["port"]), *rest]


def _read(server, *rest, env=None):
    return run_cli(["modbus", "read", *_args(server, *rest), "--format", "json"], env=env)


def test_read_basic_and_units(modbus_server):
    proc = _read(modbus_server, "hr:2")
    assert proc.returncode == 0
    env = parse_json(proc)
    assert env["ok"] is True and env["error"] is None
    p = env["data"]["points"][0]
    assert p["selector"] == "hr:2" and p["type"] == "u16" and p["value"] == 230 and p["quality"] == "good"
    assert env["data"]["target"] == f"modbus://{modbus_server['host']}:{modbus_server['port']}?unit=1"
    # unit 2 has a different offset
    proc = _read(modbus_server, "hr:2", "--unit", "2")
    assert parse_json(proc)["data"]["points"][0]["value"] == 930


def test_read_f32_layouts_and_count(modbus_server):
    p = parse_json(_read(modbus_server, "hr:0", "--type", "f32"))["data"]["points"][0]
    assert p["value"] == 25.5 and p["type"] == "f32"
    p = parse_json(_read(modbus_server, "hr:50", "--type", "f32", "--layout", "cdab"))["data"]["points"][0]
    assert p["value"] == pytest.approx(25.5)
    p = parse_json(_read(modbus_server, "hr:52", "--type", "f32", "--layout", "dcba"))["data"]["points"][0]
    assert p["value"] == pytest.approx(25.5)
    # little word order equals cdab for 32-bit
    p = parse_json(_read(modbus_server, "hr:50", "--type", "f32", "--word-order", "little"))["data"]["points"][0]
    assert p["value"] == pytest.approx(25.5)
    p = parse_json(_read(modbus_server, "hr:2", "-n", "2"))["data"]["points"][0]
    assert p["value"] == [230, 5]
    p = parse_json(_read(modbus_server, "ir:2"))["data"]["points"][0]
    assert p["value"] == 102


def test_read_bits_and_raw(modbus_server):
    p = parse_json(_read(modbus_server, "coil:0", "-n", "4"))["data"]["points"][0]
    assert p["type"] == "bool" and p["value"] == [True, False, True, True]
    p = parse_json(_read(modbus_server, "di:0", "-n", "4"))["data"]["points"][0]
    assert p["value"] == [False, True, True, False]
    p = parse_json(_read(modbus_server, "coil:0", "-n", "4", "--include-raw"))["data"]["points"][0]
    assert p["raw"] == "0d"
    p = parse_json(_read(modbus_server, "hr:0", "-t", "f32", "--include-raw"))["data"]["points"][0]
    assert p["raw"] == "41cc0000"
    p = parse_json(_read(modbus_server, "hr:2", "-t", "string", "-n", "2"))["data"]["points"][0]
    assert p["type"] == "string" and len(p["value"]) == 2


def test_read_split_over_pdu_limit(modbus_server):
    proc = _read(modbus_server, "hr:200", "-n", "130")
    assert proc.returncode == 0
    p = parse_json(proc)["data"]["points"][0]
    assert p["value"] == list(range(130))


def test_read_partial_failure(modbus_server):
    proc = _read(modbus_server, "hr:2", "hr:60000")
    assert proc.returncode == 4
    env = parse_json(proc)
    assert env["ok"] is False
    assert env["error"]["code"] == "PARTIAL_FAILURE"
    assert env["error"]["details"] == {"succeeded": 1, "failed": 1}
    good, bad = env["data"]["points"]
    assert good["quality"] == "good" and good["value"] == 230
    assert bad["quality"] == "bad" and bad["error"]["code"] == "DEVICE_ERROR"
    assert bad["error"]["details"]["exception_code"] == 2
    assert bad["error"]["details"]["exception_name"] == "ILLEGAL_DATA_ADDRESS"
    assert bad["error"]["details"]["function"] == 3


def test_input_batch_read(modbus_server, tmp_path):
    f = tmp_path / "points.json"
    f.write_text(json.dumps([
        {"selector": "hr:0", "type": "f32"},
        {"selector": "hr:2", "type": "u16", "count": 2},
        {"selector": "coil:0", "count": 3},
    ]), encoding="utf-8")
    proc = _read(modbus_server, "--input", str(f))
    assert proc.returncode == 0
    points = parse_json(proc)["data"]["points"]
    assert [p["value"] for p in points] == [25.5, [230, 5], [True, False, True]]
    # stdin input
    proc = run_cli(["modbus", "read", "--host", modbus_server["host"], "--port", str(modbus_server["port"]), "--input", "-", "--format", "json"],
                   input_text='[{"selector":"hr:2"}]')
    assert proc.returncode == 0 and parse_json(proc)["data"]["points"][0]["value"] == 230
    # input error
    bad = tmp_path / "bad.json"
    bad.write_text("[{\"selector\":\"hr:0\",\"nope\":1}]", encoding="utf-8")
    proc = _read(modbus_server, "--input", str(bad))
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INPUT_ERROR"
    # mutual exclusion
    proc = _read(modbus_server, "--input", str(f), "hr:0")
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"


def test_write_verify_dry_run_and_partial(modbus_server):
    proc = run_cli(["modbus", "write", *_args(modbus_server, "--allow-write", "hr:10", "--value", "7", "--type", "u16", "--verify"), "--format", "json"])
    assert proc.returncode == 0
    w = parse_json(proc)["data"]["writes"][0]
    assert w["accepted"] is True and w["verified"] is True and w["readback"] == 7
    assert parse_json(_read(modbus_server, "hr:10"))["data"]["points"][0]["value"] == 7

    proc = run_cli(["modbus", "write", *_args(modbus_server, "--allow-write", "hr:12", "--value", "[1,2,3]", "--type", "u16", "--verify"), "--format", "json"])
    assert proc.returncode == 0
    w = parse_json(proc)["data"]["writes"][0]
    assert w["accepted"] is True and w["verified"] is True and w["readback"] == [1, 2, 3]

    proc = run_cli(["modbus", "write", *_args(modbus_server, "--allow-write", "coil:5", "--value", "true", "--verify"), "--format", "json"])
    assert proc.returncode == 0
    w = parse_json(proc)["data"]["writes"][0]
    assert w["type"] == "bool" and w["accepted"] is True and w["verified"] is True
    assert parse_json(_read(modbus_server, "coil:5"))["data"]["points"][0]["value"] is True

    proc = run_cli(["modbus", "write", *_args(modbus_server, "--dry-run", "hr:10", "--value", "25.5", "--type", "f32"), "--format", "json"])
    assert proc.returncode == 0
    w = parse_json(proc)["data"]["writes"][0]
    assert w["accepted"] is None and w["encoded"] == "41cc0000"

    # validation errors
    proc = run_cli(["modbus", "write", *_args(modbus_server, "--allow-write", "hr:10", "--value", "7"), "--format", "json"])
    assert proc.returncode == 2 and "--type" in parse_json(proc)["error"]["hint"]
    proc = run_cli(["modbus", "write", *_args(modbus_server, "--allow-write", "ir:0", "--value", "7", "--type", "u16"), "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    proc = run_cli(["modbus", "write", *_args(modbus_server, "--allow-write", "hr:10", "hr:11", "--value", "1"), "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    many = list(range(130))
    proc = run_cli(["modbus", "write", *_args(modbus_server, "--dry-run", "hr:20", "--value", json.dumps(many), "--type", "u16"), "--format", "json"])
    assert proc.returncode == 2
    env = parse_json(proc)
    assert env["error"]["code"] == "INVALID_ARGUMENT" and env["error"]["details"]["limit"] == 123

    # device rejection on a write batch: second point out of range -> PARTIAL_FAILURE with accepted false
    proc = run_cli(["modbus", "write", *_args(modbus_server, "--allow-write", "hr:10", "hr:60000", "--value", "3", "--value", "4", "--type", "u16"), "--format", "json"])
    assert proc.returncode == 4
    env = parse_json(proc)
    assert env["error"]["code"] == "PARTIAL_FAILURE"
    writes = env["data"]["writes"]
    assert writes[0]["accepted"] is True and writes[1]["accepted"] is False


def test_write_input_file(modbus_server, tmp_path):
    f = tmp_path / "w.json"
    f.write_text(json.dumps([
        {"selector": "hr:30", "type": "u16", "value": 11},
        {"selector": "coil:6", "value": True},
    ]), encoding="utf-8")
    proc = run_cli(["modbus", "write", *_args(modbus_server, "--allow-write", "--input", str(f), "--verify"), "--format", "json"])
    assert proc.returncode == 0
    writes = parse_json(proc)["data"]["writes"]
    assert all(w["accepted"] and w["verified"] for w in writes)


def test_probe_discover_watch(modbus_server):
    proc = run_cli(["modbus", "probe", *_args(modbus_server), "--format", "json"])
    assert proc.returncode == 0
    data = parse_json(proc)["data"]
    assert data["reachable"] is True and isinstance(data["latency_ms"], int)
    assert data["identity"]["vendor"] is None

    proc = run_cli(["modbus", "discover", "--host", modbus_server["host"], "--port", str(modbus_server["port"]), "--units", "1,2", "--timeout", "2s", "--format", "json"])
    assert proc.returncode == 0
    results = parse_json(proc)["data"]["results"]
    assert [r["unit"] for r in results] == [1, 2]
    assert all(r["reachable"] for r in results)
    proc = run_cli(["modbus", "discover", "--host", modbus_server["host"], "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"

    # watch ndjson
    proc = run_cli(["modbus", "watch", *_args(modbus_server, "hr:2", "--count", "2", "--interval", "50ms", "--format", "ndjson")])
    assert proc.returncode == 0
    lines = [json.loads(l) for l in proc.stdout.strip().splitlines()]
    assert len(lines) == 3
    assert lines[0]["data"]["seq"] == 1 and lines[1]["data"]["seq"] == 2
    assert lines[0]["data"]["points"][0]["value"] == 230
    assert lines[-1]["data"]["final"] is True and lines[-1]["data"]["summary"]["samples"] == 2
    assert lines[-1]["meta"]["final"] is True
    # text watch
    proc = run_cli(["modbus", "watch", *_args(modbus_server, "hr:2", "--duration", "120ms", "--interval", "50ms", "--format", "text")])
    assert proc.returncode == 0 and "done samples=" in proc.stdout
    # missing bound
    proc = run_cli(["modbus", "watch", *_args(modbus_server, "hr:2"), "--format", "ndjson"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"


def test_text_output(modbus_server):
    proc = run_cli(["modbus", "read", *_args(modbus_server, "hr:2"), "--format", "text"])
    assert proc.returncode == 0
    assert "target" in proc.stdout and "SELECTOR" in proc.stdout and "230" in proc.stdout
    proc = run_cli(["modbus", "read", *_args(modbus_server, "hr:60000"), "--format", "text"])
    assert proc.returncode == 4
    assert "PARTIAL_FAILURE" in proc.stderr
    assert "ERROR" in proc.stdout
    # text write denied -> stderr only
    proc = run_cli(["modbus", "write", *_args(modbus_server, "hr:10", "--value", "1", "--type", "u16"), "--format", "text"])
    assert proc.returncode == 3 and "WRITE_NOT_ALLOWED" in proc.stderr and proc.stdout == ""
