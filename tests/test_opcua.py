import json

import pytest

from tests.conftest import parse_json, run_cli


def _args(server, *rest):
    return ["--endpoint", server["endpoint"], *rest]


def _read(server, *selectors, extra=()):
    return run_cli(["opcua", "read", *_args(server, *extra, *selectors), "--format", "json"])


def test_read_multiple_nodes(opcua_server):
    s = opcua_server
    proc = _read(s, s["temp"], s["enabled"], s["label"], s["count"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    env = parse_json(proc)
    points = env["data"]["points"]
    assert [p["value"] for p in points] == [21.5, True, "abc", 5]
    assert [p["type"] for p in points] == ["Float", "Boolean", "String", "Int32"]
    assert all(p["quality"] == "good" and p["timestamp"].endswith("Z") for p in points)
    assert points[0]["source_timestamp"] is not None
    assert env["data"]["target"] == s["endpoint"]


def test_read_raw_and_partial_failure(opcua_server):
    s = opcua_server
    proc = _read(s, s["label"], extra=("--include-raw",))
    assert proc.returncode == 0
    assert parse_json(proc)["data"]["points"][0]["raw"] == "616263"

    proc = _read(s, s["temp"], "ns=2;s=Missing")
    assert proc.returncode == 4
    env = parse_json(proc)
    assert env["error"]["code"] == "PARTIAL_FAILURE"
    good, bad = env["data"]["points"]
    assert good["value"] == 21.5 and good["quality"] == "good"
    assert bad["quality"] == "bad" and bad["error"]["code"] == "NOT_FOUND"
    assert bad["error"]["details"]["status"] == "BadNodeIdUnknown"


def test_write_and_verify(opcua_server):
    s = opcua_server
    proc = run_cli(["opcua", "write", *_args(s, "--allow-write", s["temp"], "--value", "42.5", "--verify"), "--format", "json"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    w = parse_json(proc)["data"]["writes"][0]
    assert w["type"] == "Float" and w["accepted"] is True and w["verified"] is True and w["readback"] == 42.5
    assert parse_json(_read(s, s["temp"]))["data"]["points"][0]["value"] == 42.5

    proc = run_cli(["opcua", "write", *_args(s, "--allow-write", s["enabled"], s["label"], "--value", "false", "--value", "hello", "--verify"), "--format", "json"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    writes = parse_json(proc)["data"]["writes"]
    assert writes[0]["verified"] is True and writes[0]["readback"] is False
    assert writes[1]["verified"] is True and writes[1]["readback"] == "hello"

    # type mismatch
    proc = run_cli(["opcua", "write", *_args(s, "--allow-write", s["count"], "--value", "not-a-number"), "--format", "json"])
    assert proc.returncode == 2
    env = parse_json(proc)
    assert env["error"]["code"] == "INVALID_ARGUMENT" and env["error"]["details"]["target_type"] == "Int32"

    # --type is not applicable
    proc = run_cli(["opcua", "write", *_args(s, "--allow-write", s["temp"], "--value", "1", "--type", "f32"), "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "UNSUPPORTED"


def test_write_dry_run_offline():
    proc = run_cli(["opcua", "write", "--endpoint", "opc.tcp://127.0.0.1:1/none", "--dry-run", "ns=2;s=Temp", "--value", "42.5", "--format", "json"])
    assert proc.returncode == 0
    data = parse_json(proc)["data"]
    assert data["dry_run"] is True and data["writes"][0]["accepted"] is None


def test_browse(opcua_server):
    s = opcua_server
    proc = run_cli(["opcua", "browse", *_args(s, "--node", s["dev"]), "--format", "json"])
    assert proc.returncode == 0
    data = parse_json(proc)["data"]
    ids = [it["id"] for it in data["items"]]
    assert s["temp"] in ids and s["add"] in ids and s["sub"] in ids
    add_item = next(it for it in data["items"] if it["id"] == s["add"])
    assert add_item["kind"] == "Method"
    var_item = next(it for it in data["items"] if it["id"] == s["temp"])
    assert var_item["kind"] == "Variable" and var_item["details"]["data_type"] == "i=10"
    assert var_item["depth"] == 1 and data["node"] == s["dev"] and data["truncated"] is False

    proc = run_cli(["opcua", "browse", *_args(s, "--node", s["dev"], "--depth", "2"), "--format", "json"])
    items = parse_json(proc)["data"]["items"]
    nested = next(it for it in items if it["id"] == s["nested"])
    assert nested["depth"] == 2

    proc = run_cli(["opcua", "browse", *_args(s, "--node", s["dev"], "--filter", "temp"), "--format", "json"])
    items = parse_json(proc)["data"]["items"]
    assert [it["id"] for it in items] == [s["temp"]]

    proc = run_cli(["opcua", "browse", *_args(s, "--node", s["dev"], "--limit", "2", "--offset", "0"), "--format", "json"])
    data = parse_json(proc)["data"]
    assert len(data["items"]) == 2 and data["truncated"] is True and data["next_offset"] == 2
    proc = run_cli(["opcua", "browse", *_args(s, "--node", s["dev"], "--limit", "2", "--offset", "2"), "--format", "json"])
    data = parse_json(proc)["data"]
    assert len(data["items"]) == 2 and data["offset"] == 2

    proc = run_cli(["opcua", "browse", *_args(s, "--node", "ns=2;s=Nope"), "--format", "json"])
    assert proc.returncode == 1 and parse_json(proc)["error"]["code"] == "NOT_FOUND"
    proc = run_cli(["opcua", "browse", *_args(s, "--depth", "1", "--kind", "db"), "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "UNSUPPORTED"


def test_probe_and_discover(opcua_server):
    s = opcua_server
    proc = run_cli(["opcua", "probe", *_args(s), "--format", "json"])
    assert proc.returncode == 0
    data = parse_json(proc)["data"]
    assert data["reachable"] is True and isinstance(data["latency_ms"], int)
    assert set(data["identity"]) == {"vendor", "model", "firmware", "serial", "native"}

    proc = run_cli(["opcua", "discover", *_args(s), "--format", "json"])
    assert proc.returncode == 0
    data = parse_json(proc)["data"]
    assert data["target"] == s["endpoint"]
    assert data["endpoints"] and data["endpoints"][0]["endpoint_url"] == s["endpoint"]
    assert "Anonymous" in data["endpoints"][0]["user_token_types"]
    assert data["endpoints"][0]["security_policy_uri"].endswith("#None")


def test_call(opcua_server):
    s = opcua_server
    proc = run_cli([
        "opcua", "call", *_args(s, "--allow-write", "--object", s["dev"], "--method", s["add"],
                               "--arg", '{"type":"Int32","value":2}', "--arg", '{"type":"Int32","value":3}'),
        "--format", "json",
    ])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    outputs = parse_json(proc)["data"]["outputs"]
    assert outputs == [{"type": "Int32", "value": 5}]
    # gate
    proc = run_cli(["opcua", "call", *_args(s, "--object", s["dev"], "--method", s["add"]), "--format", "json"])
    assert proc.returncode == 3 and parse_json(proc)["error"]["code"] == "WRITE_NOT_ALLOWED"
    # invalid arg JSON
    proc = run_cli(["opcua", "call", *_args(s, "--allow-write", "--object", s["dev"], "--method", s["add"], "--arg", "nope"), "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    # verify not valid for call
    proc = run_cli(["opcua", "call", *_args(s, "--allow-write", "--verify", "--object", s["dev"], "--method", s["add"]), "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"


def test_watch_ndjson_and_text(opcua_server):
    s = opcua_server
    proc = run_cli(["opcua", "watch", *_args(s, s["temp"], "--count", "1", "--format", "ndjson")], timeout=20)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = [json.loads(l) for l in proc.stdout.strip().splitlines()]
    assert len(lines) == 2
    assert lines[0]["data"]["seq"] == 1 and lines[0]["data"]["points"][0]["selector"] == s["temp"]
    assert lines[-1]["data"]["final"] is True
    assert lines[-1]["data"]["summary"]["samples"] == 1
