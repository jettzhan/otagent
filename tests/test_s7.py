import json

import pytest

from tests.conftest import parse_json, run_cli


def _args(server, *rest):
    return ["--host", server["host"], "--port", str(server["port"]), *rest]


def _read(server, *rest):
    return run_cli(["s7", "read", *_args(server, *rest), "--format", "json"])


def test_read_types(s7_server):
    cases = [
        (["DB1.DBD0", "-t", "i32"], 12345, "i32"),
        (["DB1.DBD4", "-t", "f32"], 25.5, "f32"),
        (["DB1.DBD16", "-t", "f32"], 25.5, "f32"),
        (["DB1.DBW8", "-t", "i16"], -1234, "i16"),
        (["DB1.DBW10"], 60000, "u16"),
        (["DB1.DBD12"], 1000000, "u32"),
        (["DB1.DBB20"], 65, "u8"),
        (["DB1.DBB20", "-t", "i8"], 65, "i8"),
        (["MD4", "-t", "f32"], 25.5, "f32"),
        (["MW10", "-t", "u16"], 60000, "u16"),
        (["MB2"], 48, "u8"),
    ]
    for args, expected, tname in cases:
        proc = _read(s7_server, *args)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        p = parse_json(proc)["data"]["points"][0]
        assert p["value"] == expected, args
        assert p["type"] == tname, args
        assert p["quality"] == "good"


def test_read_bits_and_string_and_raw(s7_server):
    p = parse_json(_read(s7_server, "DB1.DBX24.0"))["data"]["points"][0]
    assert p["type"] == "bool" and p["value"] is True
    p = parse_json(_read(s7_server, "I0.0"))["data"]["points"][0]
    assert p["value"] is True
    p = parse_json(_read(s7_server, "I0.1"))["data"]["points"][0]
    assert p["value"] is False
    p = parse_json(_read(s7_server, "Q0.2"))["data"]["points"][0]
    assert p["value"] is True
    p = parse_json(_read(s7_server, "M0.0"))["data"]["points"][0]
    assert p["value"] is False
    p = parse_json(_read(s7_server, "M2.0", "-n", "6"))["data"]["points"][0]
    assert p["value"] == [False, False, False, False, True, True]
    p = parse_json(_read(s7_server, "DB1.DBB27", "-t", "string", "-n", "3"))["data"]["points"][0]
    assert p["value"] == "S7!"
    p = parse_json(_read(s7_server, "DB1.DBD4", "-t", "f32", "--include-raw"))["data"]["points"][0]
    assert p["raw"] == "41cc0000"


def test_read_validation(s7_server):
    proc = _read(s7_server, "DB1.DBD0", "-t", "i16")
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    proc = _read(s7_server, "DB1.DBX0.0", "-t", "i32")
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    proc = _read(s7_server, "M4", "--attribute", "Value")
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "UNSUPPORTED"
    proc = _read(s7_server, "DB9.DBD0")
    assert proc.returncode == 4  # unallocated DB -> bad point
    assert parse_json(proc)["error"]["code"] == "PARTIAL_FAILURE"


def test_write_verify_and_dry_run(s7_server):
    proc = run_cli(["s7", "write", *_args(s7_server, "--allow-write", "DB1.DBD4", "--value", "42.5", "-t", "f32", "--verify"), "--format", "json"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    w = parse_json(proc)["data"]["writes"][0]
    assert w["accepted"] is True and w["verified"] is True and w["readback"] == pytest.approx(42.5)
    assert parse_json(_read(s7_server, "DB1.DBD4", "-t", "f32"))["data"]["points"][0]["value"] == pytest.approx(42.5)

    proc = run_cli(["s7", "write", *_args(s7_server, "--allow-write", "DB1.DBX24.0", "--value", "false", "--verify"), "--format", "json"])
    assert proc.returncode == 0
    w = parse_json(proc)["data"]["writes"][0]
    assert w["accepted"] is True and w["verified"] is True and w["readback"] is False
    assert parse_json(_read(s7_server, "DB1.DBX24.0"))["data"]["points"][0]["value"] is False

    proc = run_cli(["s7", "write", *_args(s7_server, "--dry-run", "DB1.DBD12", "--value", "1000000", "-t", "u32"), "--format", "json"])
    assert proc.returncode == 0
    w = parse_json(proc)["data"]["writes"][0]
    assert w["accepted"] is None and w["encoded"] == "000f4240"

    proc = run_cli(["s7", "write", *_args(s7_server, "--allow-write", "DB1.DBD4", "--value", "42.5"), "--format", "json"])
    assert proc.returncode == 2 and parse_json(proc)["error"]["code"] == "INVALID_ARGUMENT"
    proc = run_cli(["s7", "write", *_args(s7_server, "DB1.DBD4", "--value", "1", "-t", "f32"), "--format", "json"])
    assert proc.returncode == 3 and parse_json(proc)["error"]["code"] == "WRITE_NOT_ALLOWED"


def test_probe_browse_watch(s7_server):
    proc = run_cli(["s7", "probe", *_args(s7_server), "--format", "json"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = parse_json(proc)["data"]
    assert data["reachable"] is True
    ident = data["identity"]
    assert ident["vendor"] == "Siemens" and ident["model"] and ident["serial"]
    assert ident["native"]["order_code"]

    proc = run_cli(["s7", "browse", *_args(s7_server, "--kind", "db"), "--format", "json"])
    assert proc.returncode == 0
    data = parse_json(proc)["data"]
    assert any(it["id"] == "DB1" and it["kind"] == "db" for it in data["items"])
    assert data["limit"] == 100 and data["offset"] == 0 and data["truncated"] is False
    proc = run_cli(["s7", "browse", *_args(s7_server, "--kind", "db", "--filter", "nope"), "--format", "json"])
    assert parse_json(proc)["data"]["items"] == []

    proc = run_cli(["s7", "watch", *_args(s7_server, "DB1.DBD4", "-t", "f32", "--count", "2", "--interval", "50ms", "--format", "ndjson")])
    assert proc.returncode == 0
    lines = [json.loads(l) for l in proc.stdout.strip().splitlines()]
    assert len(lines) == 3 and lines[-1]["data"]["final"] is True
    assert lines[-1]["data"]["summary"]["samples"] == 2
