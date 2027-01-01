import json

import pytest

from tests.conftest import parse_json, run_cli


def _args(server, *rest):
    return ["--host", server["host"], "--port", str(server["port"]), "--device", str(server["device"]), *rest]


def _read(server, *rest):
    return run_cli(["bacnet", "read", *_args(server, *rest), "--format", "json"])


def test_read_properties(bacnet_server):
    proc = _read(bacnet_server, "analog-input:1/present-value", "analog-input:2/present-value")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    env = parse_json(proc)
    points = env["data"]["points"]
    assert [p["value"] for p in points] == [21.5, 7.25]
    assert all(p["type"] == "real" and p["quality"] == "good" for p in points)
    assert env["data"]["target"] == f"bacnet://{bacnet_server['host']}:{bacnet_server['port']}?device=1234"
    proc = _read(bacnet_server, "analog-input:1/units")
    assert parse_json(proc)["data"]["points"][0]["type"] == "unsigned"
    proc = _read(bacnet_server, "device:1234/object-name")
    assert parse_json(proc)["data"]["points"][0]["value"] == "srv"


def test_read_partial_failure_and_validation(bacnet_server):
    proc = _read(bacnet_server, "analog-input:1/present-value", "analog-input:99/present-value")
    assert proc.returncode == 4, proc.stdout + proc.stderr
    env = parse_json(proc)
    assert env["error"]["code"] == "PARTIAL_FAILURE"
    good, bad = env["data"]["points"]
    assert good["value"] == 21.5 and good["quality"] == "good"
    assert bad["quality"] == "bad" and bad["error"]["code"] == "DEVICE_ERROR"
    # syntax validated before connecting
    proc = _read(bacnet_server, "analog-input:1")
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    proc = run_cli(["bacnet", "read", "--host", "127.0.0.1", "--format", "json", "analog-input:1/present-value"])
    assert proc.returncode == 2 and "device" in parse_json(proc)["error"]["message"]


def test_write_priority_verify_and_dry_run(bacnet_server):
    proc = run_cli(["bacnet", "write", *_args(bacnet_server, "--allow-write", "analog-output:1/present-value", "--value", "12.5", "--priority", "8", "--verify"), "--format", "json"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    w = parse_json(proc)["data"]["writes"][0]
    assert w["type"] == "real" and w["accepted"] is True and w["verified"] is True and w["readback"] == 12.5
    proc = _read(bacnet_server, "analog-output:1/present-value")
    assert parse_json(proc)["data"]["points"][0]["value"] == 12.5
    # invalid value for an analog property
    proc = run_cli(["bacnet", "write", *_args(bacnet_server, "--allow-write", "analog-output:1/present-value", "--value", "true"), "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    # invalid priority
    proc = run_cli(["bacnet", "write", *_args(bacnet_server, "--allow-write", "analog-output:1/present-value", "--value", "1", "--priority", "17"), "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    # priority only for bacnet write
    proc = run_cli(["modbus", "write", "--host", "127.0.0.1", "--dry-run", "hr:0", "--value", "1", "--type", "u16", "--priority", "8", "--format", "json"])
    assert proc.returncode == 2
    # dry run offline
    proc = run_cli(["bacnet", "write", "--host", "127.0.0.1", "--port", "1", "--device", "1234", "--dry-run", "analog-output:1/present-value", "--value", "12.5", "--format", "json"])
    assert proc.returncode == 0
    w = parse_json(proc)["data"]["writes"][0]
    assert w["accepted"] is None and w["encoded"] == "31322e35"
    # write gate
    proc = run_cli(["bacnet", "write", *_args(bacnet_server, "analog-output:1/present-value", "--value", "1"), "--format", "json"])
    assert proc.returncode == 3 and parse_json(proc)["error"]["code"] == "WRITE_NOT_ALLOWED"


def test_probe_browse_discover(bacnet_server):
    proc = run_cli(["bacnet", "probe", *_args(bacnet_server), "--format", "json"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = parse_json(proc)["data"]
    assert data["reachable"] is True
    ident = data["identity"]
    assert ident["vendor"] == "BACpypes" and ident["model"]
    assert ident["native"]["vendor_identifier"] == 999

    proc = run_cli(["bacnet", "browse", *_args(bacnet_server, "--filter", "analog"), "--format", "json"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = parse_json(proc)["data"]
    ids = [it["id"] for it in data["items"]]
    assert "analog-input:1" in ids and "analog-output:1" in ids
    item = next(it for it in data["items"] if it["id"] == "analog-input:1")
    assert item["name"] == "AI-1" and item["kind"] == "analog-input" and item["details"]["instance"] == 1

    proc = run_cli(["bacnet", "browse", *_args(bacnet_server, "--limit", "1", "--offset", "0"), "--format", "json"])
    data = parse_json(proc)["data"]
    assert len(data["items"]) == 1 and data["truncated"] is True and data["next_offset"] == 1

    proc = run_cli(["bacnet", "discover", "--broadcast", f"127.0.0.1:{bacnet_server['port']}", "--timeout", "1s", "--format", "json"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = parse_json(proc)["data"]
    assert data["scope"]["broadcast"] == f"127.0.0.1:{bacnet_server['port']}"
    assert any(r["device_instance"] == 1234 and r["reachable"] is True for r in data["results"])
    proc = run_cli(["bacnet", "discover", "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"


def test_watch(bacnet_server):
    proc = run_cli(["bacnet", "watch", *_args(bacnet_server, "analog-input:1/present-value", "--count", "2", "--interval", "50ms", "--format", "ndjson")])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = [json.loads(l) for l in proc.stdout.strip().splitlines()]
    assert len(lines) == 3 and lines[-1]["data"]["final"] is True
    assert lines[0]["data"]["points"][0]["value"] == 21.5
