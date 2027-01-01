"""Target resolution: CLI options, @profiles/--target and canonical URIs."""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from otagent.api.models import Target
from otagent.core.errors import OtagError

DEFAULT_CONFIG = "~/.config/otagent/config.toml"
_PROFILE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")
_TARGET_KEYS = {
    "protocol", "host", "port", "unit", "endpoint", "device", "rack", "slot",
    "security", "username", "password_file", "timeout", "retries",
}


def config_path() -> Path:
    return Path(os.environ.get("OTAGENT_CONFIG", DEFAULT_CONFIG)).expanduser()


def load_config(path: Path | None = None, required: bool = False) -> dict[str, Any]:
    path = path or config_path()
    if not path.exists():
        if required:
            raise OtagError("INPUT_ERROR", f"config file not found: {path}", hint=f"Create {path} or set OTAGENT_CONFIG.")
        return {"targets": {}, "completion": {}}
    try:
        with path.open("rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise OtagError("INPUT_ERROR", f"failed to read config {path}: {exc}") from exc

    targets = raw.get("targets", {})
    if not isinstance(targets, dict):
        raise OtagError("INPUT_ERROR", f"invalid config {path}: [targets] must be a table")
    for name, cfg in targets.items():
        if not _PROFILE_NAME_RE.match(name):
            raise OtagError("INPUT_ERROR", f"invalid target name {name!r} in {path}", hint="Use [a-zA-Z0-9][a-zA-Z0-9_-]*.")
        if not isinstance(cfg, dict):
            raise OtagError("INPUT_ERROR", f"target {name!r} in {path} must be a table")
        if "password" in cfg:
            raise OtagError("INPUT_ERROR", f"plaintext password is not allowed in target {name!r}", hint="Use password_file, --password-stdin or OTAGENT_PASSWORD.")
        unknown = set(cfg) - _TARGET_KEYS
        if unknown:
            raise OtagError("INPUT_ERROR", f"unknown key(s) in target {name!r}: {', '.join(sorted(unknown))}")
        if "protocol" not in cfg:
            raise OtagError("INPUT_ERROR", f"target {name!r} is missing required field 'protocol'")
    completion = raw.get("completion", {})
    if not isinstance(completion, dict):
        completion = {}
    return {"targets": targets, "completion": completion, "path": str(path), "raw": raw}


def parse_target_uri(value: str) -> Target:
    parsed = urlparse(value)
    scheme = parsed.scheme
    query = {k: v[-1] for k, v in parse_qs(parsed.query).items()}

    def _int(name: str) -> int | None:
        if name not in query:
            return None
        try:
            return int(query[name])
        except ValueError as exc:
            raise OtagError("INVALID_ARGUMENT", f"invalid {name} in target URI: {value!r}") from exc

    if scheme == "modbus":
        if not parsed.hostname:
            raise OtagError("INVALID_ARGUMENT", f"invalid target URI: {value!r}", hint="Expected modbus://host:port?unit=1")
        return Target(protocol="modbus", host=parsed.hostname, port=parsed.port, unit=_int("unit"))
    if scheme in ("opc.tcp", "opcua"):
        if not parsed.hostname:
            raise OtagError("INVALID_ARGUMENT", f"invalid target URI: {value!r}", hint="Expected opc.tcp://host:4840")
        endpoint = value
        if scheme == "opcua":
            endpoint = "opc.tcp://" + value[len("opcua://"):]
        return Target(protocol="opcua", endpoint=endpoint)
    if scheme == "bacnet":
        if not parsed.hostname:
            raise OtagError("INVALID_ARGUMENT", f"invalid target URI: {value!r}", hint="Expected bacnet://host:port?device=100")
        return Target(protocol="bacnet", host=parsed.hostname, port=parsed.port, device=_int("device"))
    if scheme == "s7":
        if not parsed.hostname:
            raise OtagError("INVALID_ARGUMENT", f"invalid target URI: {value!r}", hint="Expected s7://host:port?rack=0&slot=1")
        return Target(protocol="s7", host=parsed.hostname, port=parsed.port, rack=_int("rack"), slot=_int("slot"))
    raise OtagError(
        "INVALID_ARGUMENT",
        f"unknown target URI scheme: {scheme!r}",
        hint="Supported URIs: modbus://, opc.tcp://, bacnet://, s7:// or a target name from config.toml",
    )


def _target_from_profile(name: str, cfg: dict[str, Any]) -> Target:
    proto = cfg["protocol"]
    uri_like = {k: v for k, v in cfg.items() if k != "protocol"}
    return Target(protocol=proto, **uri_like)


def resolve_target(
    protocol: str,
    *,
    target_args: tuple[str, ...] | list[str] = (),
    cli: dict[str, Any],
    timeout_cli: float | None = None,
    retries_cli: int | None = None,
    password_stdin: str | None = None,
    for_discover: bool = False,
) -> Target:
    """Resolve target from CLI explicit options, --target and config."""
    if len(target_args) > 1:
        raise OtagError("INVALID_ARGUMENT", "--target was given more than once", hint="Use a single --target <name|uri>.")

    base = Target(protocol=protocol)
    if target_args:
        ref = target_args[0]
        if "://" in ref:
            base = parse_target_uri(ref)
            if base.protocol != protocol:
                raise OtagError(
                    "INVALID_ARGUMENT",
                    f"target URI protocol {base.protocol!r} does not match command protocol {protocol!r}",
                )
        else:
            config = load_config(required=True)
            targets = config["targets"]
            if ref not in targets:
                available = ", ".join(sorted(targets)) or "(none)"
                raise OtagError(
                    "INPUT_ERROR",
                    f"unknown target: {ref!r}",
                    hint=f"Available targets: {available}. Check {config['path']}.",
                )
            profile = _target_from_profile(ref, targets[ref])
            if profile.protocol != protocol:
                raise OtagError(
                    "INVALID_ARGUMENT",
                    f"target {ref!r} uses protocol {profile.protocol!r}, but command is {protocol!r}",
                )
            base = profile

    # Explicit CLI connection options override the base triple.
    for key in ("host", "port", "unit", "endpoint", "device", "rack", "slot", "security", "username", "password_file"):
        value = cli.get(key)
        if value is not None:
            setattr(base, key, value)

    # Protocol defaults.
    if protocol == "modbus":
        if base.port is None:
            base.port = 502
        if base.unit is None:
            base.unit = 1
    elif protocol == "s7":
        if base.port is None:
            base.port = 102
        if base.rack is None:
            base.rack = 0
        if base.slot is None:
            base.slot = 1
    elif protocol == "bacnet":
        if base.port is None:
            base.port = 47808
    elif protocol == "opcua":
        if base.security is None:
            base.security = "none"

    # Required validation.
    if protocol == "modbus" and not for_discover and not base.host:
        raise OtagError("INVALID_ARGUMENT", "modbus requires --host", hint="Example: otagent modbus read --host 10.0.0.5 hr:0")
    if protocol == "opcua" and not base.endpoint:
        raise OtagError("INVALID_ARGUMENT", "opcua requires --endpoint", hint="Example: otagent opcua read --endpoint opc.tcp://10.0.0.5:4840 \"ns=2;s=Temp\"")
    if protocol == "bacnet" and not for_discover:
        if not base.host:
            raise OtagError("INVALID_ARGUMENT", "bacnet requires --host")
        if base.device is None:
            raise OtagError("INVALID_ARGUMENT", "bacnet read/write/browse/probe require --device")
    if protocol == "s7" and not base.host:
        raise OtagError("INVALID_ARGUMENT", "s7 requires --host")

    base.timeout = timeout_cli if timeout_cli is not None else (base.timeout if base.timeout is not None else 5.0)
    base.retries = retries_cli if retries_cli is not None else (base.retries if base.retries is not None else 0)
    if base.retries < 0:
        raise OtagError("INVALID_ARGUMENT", "--retries must be >= 0")

    # Credentials.
    if password_stdin is not None:
        base.password = password_stdin
    elif base.password_file:
        try:
            password = Path(base.password_file).expanduser().read_text(encoding="utf-8")
            base.password = password.rstrip("\r\n")
        except OSError as exc:
            raise OtagError("INPUT_ERROR", f"cannot read password file {base.password_file}: {exc}") from exc
    elif os.environ.get("OTAGENT_PASSWORD"):
        base.password = os.environ["OTAGENT_PASSWORD"]
    return base


def resolve_password_stdin(flag: bool, input_arg: str | None) -> str | None:
    if not flag:
        return None
    if input_arg == "-":
        raise OtagError("INVALID_ARGUMENT", "--password-stdin and --input - are mutually exclusive")
    import sys

    line = sys.stdin.readline()
    return line.rstrip("\r\n")
