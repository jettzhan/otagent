import os
import textwrap
from pathlib import Path

import pytest

from otagent.config import load_config, parse_target_uri, resolve_target
from otagent.core.errors import OtagError


def test_target_uris():
    t = parse_target_uri("modbus://10.0.0.5:502?unit=3")
    assert (t.protocol, t.host, t.port, t.unit) == ("modbus", "10.0.0.5", 502, 3)
    t = parse_target_uri("opc.tcp://10.0.0.5:4840")
    assert t.protocol == "opcua" and t.endpoint == "opc.tcp://10.0.0.5:4840"
    t = parse_target_uri("bacnet://10.0.0.5:47808?device=100")
    assert (t.protocol, t.device) == ("bacnet", 100)
    t = parse_target_uri("s7://10.0.0.5:102?rack=0&slot=1")
    assert (t.protocol, t.rack, t.slot) == ("s7", 0, 1)
    with pytest.raises(OtagError) as exc:
        parse_target_uri("http://example.com")
    assert exc.value.code == "INVALID_ARGUMENT"


def test_defaults_and_uri_resolution():
    t = resolve_target("modbus", cli={"host": "10.0.0.5"}, target_args=())
    assert (t.port, t.unit) == (502, 1)
    assert t.uri() == "modbus://10.0.0.5:502?unit=1"
    t = resolve_target("s7", cli={"host": "10.0.0.9"}, target_args=())
    assert (t.port, t.rack, t.slot) == (102, 0, 1)
    t = resolve_target("modbus", cli={}, target_args=("modbus://10.0.0.6:1502?unit=2",))
    assert (t.host, t.port, t.unit) == ("10.0.0.6", 1502, 2)
    with pytest.raises(OtagError) as exc:
        resolve_target("modbus", cli={}, target_args=())
    assert exc.value.code == "INVALID_ARGUMENT" and "--host" in (exc.value.hint or "")


def _write_config(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "config.toml"
    p.write_text(textwrap.dedent(text), encoding="utf-8")
    return p


def test_profile_precedence(tmp_path, monkeypatch):
    cfg = _write_config(tmp_path, """
        [targets.plc1]
        protocol = "modbus"
        host = "10.0.0.5"
        port = 1502
        unit = 1

        [targets.ua1]
        protocol = "opcua"
        endpoint = "opc.tcp://10.0.0.5:4840"
        username = "operator"
        password_file = "/nonexistent/secret"
    """)
    monkeypatch.setenv("OTAGENT_CONFIG", str(cfg))
    loaded = load_config()
    assert set(loaded["targets"]) == {"plc1", "ua1"}
    t = resolve_target("modbus", cli={}, target_args=("plc1",))
    assert (t.host, t.port, t.unit) == ("10.0.0.5", 1502, 1)
    # explicit CLI option overrides profile
    t = resolve_target("modbus", cli={"host": "10.0.0.6"}, target_args=("plc1",))
    assert t.host == "10.0.0.6" and t.port == 1502
    # protocol mismatch
    with pytest.raises(OtagError) as exc:
        resolve_target("opcua", cli={}, target_args=("plc1",))
    assert exc.value.code == "INVALID_ARGUMENT"
    # unknown target
    with pytest.raises(OtagError) as exc:
        resolve_target("modbus", cli={}, target_args=("nope",))
    assert exc.value.code == "INPUT_ERROR" and "plc1" in (exc.value.hint or "")
    # duplicate target
    with pytest.raises(OtagError) as exc:
        resolve_target("modbus", cli={}, target_args=("plc1", "plc1"))
    assert exc.value.code == "INVALID_ARGUMENT"


def test_config_validation(tmp_path, monkeypatch):
    cfg = _write_config(tmp_path, """
        [targets.bad]
        protocol = "modbus"
        host = "10.0.0.5"
        password = "secret"
    """)
    monkeypatch.setenv("OTAGENT_CONFIG", str(cfg))
    with pytest.raises(OtagError) as exc:
        load_config()
    assert exc.value.code == "INPUT_ERROR" and "password_file" in (exc.value.hint or "")

    cfg = _write_config(tmp_path, """
        [targets.bad]
        host = "10.0.0.5"
    """)
    with pytest.raises(OtagError):
        load_config()
    cfg = _write_config(tmp_path, "[targets\nbroken = ")
    with pytest.raises(OtagError) as exc:
        load_config()
    assert exc.value.code == "INPUT_ERROR"
    cfg = _write_config(tmp_path, """
        [targets.x]
        protocol = "modbus"
        host = "1.2.3.4"
        nonsense = 1
    """)
    with pytest.raises(OtagError):
        load_config()


def test_password_resolution(tmp_path, monkeypatch):
    secret = tmp_path / "pw.txt"
    secret.write_text("s3cret\n", encoding="utf-8")
    cfg = _write_config(tmp_path, f"""
        [targets.ua]
        protocol = "opcua"
        endpoint = "opc.tcp://h:4840"
        password_file = "{secret}"
    """)
    monkeypatch.setenv("OTAGENT_CONFIG", str(cfg))
    t = resolve_target("opcua", cli={}, target_args=("ua",))
    assert t.password == "s3cret"
    # stdin/call override beats file
    t = resolve_target("opcua", cli={}, target_args=("ua",), password_stdin="override")
    assert t.password == "override"
    # env is used when no file/stdin is given
    monkeypatch.setenv("OTAGENT_PASSWORD", "envpass")
    t = resolve_target("opcua", cli={"endpoint": "opc.tcp://h:4840"}, target_args=())
    assert t.password == "envpass"
    # missing password file is an input error
    with pytest.raises(OtagError) as exc:
        resolve_target("opcua", cli={"endpoint": "opc.tcp://h:4840", "password_file": "/no/such/file"}, target_args=())
    assert exc.value.code == "INPUT_ERROR"
