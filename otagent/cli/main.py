"""otagent CLI entry point (click)."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import sys
import time
from pathlib import Path
from typing import Any

import click

from otagent import SCHEMA_VERSION, __version__
from otagent.cli.render import render_data, render_error, render_watch_line
from otagent.completion import completion_script, install_completion, record_selectors, render_complete
from otagent.config import load_config
from otagent.core.envelope import dumps, failure, meta, sanitize_json, success
from otagent.core.errors import OtagError
from otagent.core.spec import GLOBAL_FLAGS, PROTOCOLS, TYPE_ENUM, VERB_MATRIX
from otagent.core.util import parse_duration
from otagent.executor import (
    GlobalOptions,
    execute_once,
    parse_duration_arg,
    partial_error_for,
    validate_selectors,
)
from otagent.schema import build_schema

_CURRENT_RAW_ARGV: list[str] = []

GLOBAL_VALUE_LONG = {"--format", "--timeout", "--input", "--target", "--retries"}
GLOBAL_VALUE_SHORT = {"-o", "-T", "-i"}
GLOBAL_BOOL = {"--pretty", "--debug", "-d", "--version"}

ALL_VALUE_FLAGS = {
    "--format", "-o", "--timeout", "-T", "--input", "-i", "--target", "--retries",
    "--host", "-H", "--port", "-p", "--unit", "-U", "--endpoint", "-u", "--security",
    "--username", "--password-file", "--device", "-D", "--rack", "-r", "--slot", "-s",
    "--type", "-t", "--count", "-n", "--word-order", "--byte-order", "--layout",
    "--attribute", "-a", "--value", "--priority", "--node", "--depth", "--limit",
    "--offset", "--filter", "--kind", "--broadcast", "--local", "--device-range",
    "--units", "--duration", "--interval", "--object", "--method", "--arg",
}
ALL_BOOL_FLAGS = {
    "--pretty", "--debug", "-d", "--version", "--include-raw", "--verify", "--dry-run",
    "--allow-write", "--password-stdin", "--help", "-h",
}


def _consume_flag(tokens: list[str], i: int) -> int:
    """Return new index after consuming an option token at i."""
    tok = tokens[i]
    if tok == "--":
        return i + 1
    if tok.startswith("-") and tok not in ("-",):
        if "=" in tok:
            return i + 1
        base = tok
        if len(tok) > 2 and tok[:2] in ALL_VALUE_FLAGS:
            return i + 1  # attached short value, e.g. -H10.0.0.5
        if base in ALL_VALUE_FLAGS and base not in ALL_BOOL_FLAGS:
            return i + 2
        return i + 1
    return i + 1


def _first_non_option(tokens: list[str], start: int = 0) -> int | None:
    i = start
    after = False
    while i < len(tokens):
        tok = tokens[i]
        if not after and tok == "--":
            after = True
            i += 1
            continue
        if after:
            return i
        if tok.startswith("-") and tok != "-":
            i = _consume_flag(tokens, i)
            continue
        return i
    return None


def _hoist_globals(argv: list[str]) -> tuple[list[str], list[str]]:
    globals_tokens: list[str] = []
    rest: list[str] = []
    i = 0
    after = False
    while i < len(argv):
        tok = argv[i]
        if after:
            rest.append(tok)
            i += 1
            continue
        if tok == "--":
            after = True
            rest.append(tok)
            i += 1
            continue
        if tok.startswith("-") and tok != "-":
            base = tok.split("=", 1)[0]
            if base in GLOBAL_VALUE_LONG:
                if "=" in tok:
                    globals_tokens.append(tok)
                    i += 1
                else:
                    globals_tokens.append(tok)
                    if i + 1 < len(argv):
                        globals_tokens.append(argv[i + 1])
                        i += 2
                    else:
                        i += 1
                continue
            if base in GLOBAL_BOOL:
                globals_tokens.append(tok)
                i += 1
                continue
            if len(tok) > 2 and tok[:2] in GLOBAL_VALUE_SHORT:
                globals_tokens.append(tok)
                i += 1
                continue
            if tok in GLOBAL_VALUE_SHORT:
                globals_tokens.append(tok)
                if i + 1 < len(argv):
                    globals_tokens.append(argv[i + 1])
                    i += 2
                else:
                    i += 1
                continue
        rest.append(tok)
        i += 1
    return globals_tokens, rest


_SPECIAL_COMMANDS = {"schema", "mcp", "completion", "version", "__complete"}


def _profile_protocol(name: str) -> str:
    config = load_config(required=True)
    targets = config["targets"]
    if name not in targets:
        available = ", ".join(sorted(targets)) or "(none)"
        raise OtagError("INPUT_ERROR", f"unknown target: {name!r}", hint=f"Available targets: {available}. Check {config['path']}.")
    return targets[name]["protocol"]


def normalize_argv(argv: list[str]) -> list[str]:
    """Apply shorthand syntax and return canonical argv for click."""
    if argv and argv[0] == "__complete":
        return list(argv)
    globals_tokens, rest = _hoist_globals(argv)

    first_idx = _first_non_option(rest)
    first = rest[first_idx] if first_idx is not None else None

    if first is None:
        return globals_tokens + rest
    if first in _SPECIAL_COMMANDS:
        return globals_tokens + rest

    inferred_protocol: str | None = None
    if first.startswith("@") and len(first) > 1:
        inferred_protocol = _profile_protocol(first[1:])

    if first not in PROTOCOLS and inferred_protocol is None:
        raise OtagError(
            "INVALID_ARGUMENT",
            f"unknown protocol or command: {first!r}",
            hint="Protocol must be explicit: modbus|opcua|bacnet|s7, or use @<profile>. Run `otagent schema` for the command catalog.",
        )

    # @profile -> --target <name> anywhere before --
    cleaned: list[str] = []
    after = False
    for tok in rest:
        if not after and tok == "--":
            after = True
            cleaned.append(tok)
            continue
        if not after and tok.startswith("@") and len(tok) > 1:
            globals_tokens.extend(["--target", tok[1:]])
            continue
        cleaned.append(tok)
    rest = cleaned
    first_idx = _first_non_option(rest)
    first = rest[first_idx] if first_idx is not None else None

    if first in PROTOCOLS:
        protocol = first
        head = first_idx
        verb_idx = _first_non_option(rest, start=head + 1)
        if verb_idx is None:
            # Only global/protocol options, or help: let the protocol group answer.
            return globals_tokens + rest
        if rest[verb_idx] not in VERB_MATRIX[protocol]:
            rest.insert(head + 1, "read")
        return globals_tokens + rest

    # inferred via @profile: protocol omitted
    assert inferred_protocol is not None
    verb_idx = _first_non_option(rest)
    if verb_idx is not None and rest[verb_idx] in VERB_MATRIX[inferred_protocol]:
        return globals_tokens + [inferred_protocol] + rest
    return globals_tokens + [inferred_protocol, "read"] + rest


# ---------------- output helpers ----------------

def _detect_format(argv: list[str]) -> str:
    fmt = None
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in ("--format", "-o") and i + 1 < len(argv):
            fmt = argv[i + 1]
            i += 2
            continue
        if tok.startswith("--format="):
            fmt = tok.split("=", 1)[1]
        elif tok.startswith("-o") and len(tok) > 2:
            fmt = tok[2:]
        i += 1
    if fmt in ("json", "text", "ndjson"):
        return fmt
    return "text" if sys.stdout.isatty() else "json"


def _resolve_format(fmt: str, verb: str) -> str:
    if fmt == "auto":
        if sys.stdout.isatty():
            return "text"
        return "ndjson" if verb == "watch" else "json"
    if verb == "watch":
        if fmt == "json":
            raise OtagError("INVALID_ARGUMENT", "--format json is not supported by watch", hint="Use --format ndjson or --format text.")
        return fmt
    if fmt == "ndjson":
        raise OtagError("INVALID_ARGUMENT", "--format ndjson is only supported by watch", hint="Use --format json or --format text.")
    return fmt


def _emit_envelope(envelope: dict[str, Any], fmt: str, pretty: bool) -> None:
    command = envelope.get("meta", {}).get("command", "otagent")
    verb = command.split(".", 1)[1] if "." in command else command
    if fmt == "json":
        sys.stdout.write(dumps(sanitize_json(envelope), pretty=pretty) + "\n")
        sys.stdout.flush()
        return
    # text
    if envelope.get("data") is not None:
        sys.stdout.write(render_data(command, envelope["data"]) + "\n")
        sys.stdout.flush()
    if not envelope.get("ok"):
        err = envelope.get("error") or {}
        text = f"error: {err.get('code')} — {err.get('message')}"
        if err.get("hint"):
            text += f"\nhint: {err['hint']}"
        sys.stderr.write(text + "\n")
        sys.stderr.flush()


def _emit_early_error(err: OtagError, raw_argv: list[str]) -> int:
    fmt = _detect_format(raw_argv)
    command = "otagent"
    env = failure(err, command, 0)
    if fmt == "text":
        sys.stderr.write(render_error(err) + "\n")
    else:
        sys.stdout.write(dumps(sanitize_json(env), pretty="--pretty" in raw_argv) + "\n")
    return err.exit_code


# ---------------- click setup ----------------

def _conn_params(protocol: str) -> list[click.Parameter]:
    p: list[click.Parameter] = []
    if protocol in ("modbus", "bacnet", "s7"):
        p.append(click.Option(["--host", "-H"], default=None, type=str, help="Device host"))
        p.append(click.Option(["--port", "-p"], default=None, type=int, help="Port"))
    if protocol == "modbus":
        p.append(click.Option(["--unit", "-U"], default=None, type=int, help="Modbus unit id (default 1)"))
    elif protocol == "opcua":
        p.append(click.Option(["--endpoint", "-u"], default=None, type=str, help="OPC UA endpoint URL"))
        p.append(click.Option(["--security"], default=None, type=str, help="Security policy (default none)"))
        p.append(click.Option(["--username"], default=None, type=str, help="Username"))
        p.append(click.Option(["--password-file"], "password_file", default=None, type=str, help="Password file"))
        p.append(click.Option(["--password-stdin"], "password_stdin", is_flag=True, default=False, help="Read password from stdin"))
    elif protocol == "bacnet":
        p.append(click.Option(["--device", "-D"], default=None, type=int, help="BACnet device instance"))
    elif protocol == "s7":
        p.append(click.Option(["--rack", "-r"], default=None, type=int, help="Rack (default 0)"))
        p.append(click.Option(["--slot", "-s"], default=None, type=int, help="Slot (default 1)"))
    return p


def _verb_params(protocol: str, verb: str) -> list[click.Parameter]:
    p: list[click.Parameter] = []
    type_opt = click.Option(["--type", "-t"], "type", default=None, type=str, help="Data type")
    count_opt = click.Option(["--count", "-n"], "count", default=None, type=int, help="Count")
    include_raw = click.Option(["--include-raw"], "include_raw", is_flag=True, default=False, help="Include raw hex bytes")
    word_order = click.Option(["--word-order"], "word_order", default=None, type=str, help="big|little")
    byte_order = click.Option(["--byte-order"], "byte_order", default=None, type=str, help="big|little")
    layout = click.Option(["--layout"], "layout", default=None, type=str, help="abcd|cdab|badc|dcba")
    attribute = click.Option(["--attribute", "-a"], "attribute", default=None, type=str, help="OPC UA attribute (default Value)")
    selector_arg = click.Argument(["selectors"], nargs=-1, required=False)
    if verb == "read":
        p.extend([type_opt, count_opt, include_raw, word_order, byte_order, layout, attribute])
    elif verb == "write":
        p.extend([
            click.Option(["--value"], "value", multiple=True, type=str, help="Value to write (repeatable)"),
            type_opt,
            click.Option(["--verify"], "verify", is_flag=True, default=False, help="Read back after writing"),
            click.Option(["--dry-run"], "dry_run", is_flag=True, default=False, help="Validate and encode without connecting"),
            click.Option(["--allow-write"], "allow_write", is_flag=True, default=False, help="Explicit write permission"),
            click.Option(["--priority"], "priority", default=None, type=int, help="BACnet write priority 1-16"),
            word_order, byte_order, layout,
        ])
    elif verb == "browse":
        p.extend([
            click.Option(["--node"], "node", default=None, type=str, help="OPC UA starting NodeId"),
            click.Option(["--depth"], "depth", default=None, type=int, help="Browse depth"),
            click.Option(["--limit"], "limit", default=None, type=int, help="Max items"),
            click.Option(["--offset"], "offset", default=None, type=int, help="Skip first N items"),
            click.Option(["--filter"], "filter", default=None, type=str, help="Substring filter"),
            click.Option(["--kind"], "kind", default=None, type=str, help="db|fb|fc|all"),
        ])
    elif verb == "probe":
        pass
    elif verb == "discover":
        p.extend([
            click.Option(["--broadcast"], "broadcast", default=None, type=str, help="BACnet broadcast address"),
            click.Option(["--local"], "local", default=None, type=str, help="Local/broadcast address"),
            click.Option(["--device-range"], "device_range", default=None, type=str, help="BACnet device range a-b"),
            click.Option(["--units"], "units", default=None, type=str, help="Modbus units, e.g. 1-16 or 1,2,5"),
        ])
    elif verb == "watch":
        p.extend([
            click.Option(["--count", "-n"], "count", default=None, type=int, help="Maximum samples"),
            click.Option(["--duration"], "duration", default=None, type=str, help="Maximum duration"),
            click.Option(["--interval"], "interval", default=None, type=str, help="Interval (default 1s)"),
            type_opt, include_raw, word_order, byte_order, layout, attribute,
        ])
    elif verb == "call":
        p.extend([
            click.Option(["--object"], "object", default=None, type=str, help="OPC UA object NodeId"),
            click.Option(["--method"], "method", default=None, type=str, help="OPC UA method NodeId"),
            click.Option(["--arg"], "arg", multiple=True, type=str, help="Argument JSON {\"type\":...,\"value\":...}"),
            click.Option(["--allow-write"], "allow_write", is_flag=True, default=False, help="Explicit write permission"),
            click.Option(["--dry-run"], "dry_run", is_flag=True, default=False, help="Validate without connecting"),
        ])
    if verb in ("read", "write", "watch"):
        p.append(selector_arg)
    return p


def _gopts_from_ctx(ctx: click.Context) -> GlobalOptions:
    obj = ctx.obj or {}
    return GlobalOptions(
        format=obj.get("fmt", "auto"),
        pretty=bool(obj.get("pretty")),
        timeout=obj.get("timeout", 5.0),
        retries=obj.get("retries"),
        input_file=obj.get("input"),
        targets=tuple(obj.get("targets") or ()),
        debug=bool(obj.get("debug")),
    )


def _run_watch(protocol: str, params: dict[str, Any], gopts: GlobalOptions, ctx: click.Context) -> int:
    cmd = f"{protocol}.watch"
    start = time.perf_counter()
    try:
        fmt = _resolve_format(gopts.format, "watch")
        gopts.input_file = None
        from otagent.executor import _check_not_applicable, _connection_cli, _build_codec, _validate_common, _read_specs
        from otagent.api.factory import get_adapter
        from otagent.api.models import WatchOptions
        from otagent.api.errors import ApiError

        _validate_common(protocol, "watch", params, gopts)
        _check_not_applicable(protocol, "watch", params)
        target = __import__("otagent.config", fromlist=["resolve_target"]).resolve_target(
            protocol, target_args=gopts.targets, cli=_connection_cli(params),
            timeout_cli=gopts.timeout, retries_cli=None, for_discover=False,
        )
        codec = _build_codec(params) if protocol in ("modbus", "s7") else __import__("otagent.core.codec", fromlist=["CodecOptions"]).CodecOptions()
        spec_params = dict(params)
        spec_params["count"] = None
        specs = _read_specs(protocol, "watch", spec_params, gopts)
        validate_selectors(protocol, [s.selector for s in specs])
        count = params.get("count")
        duration = parse_duration_arg(params["duration"], "--duration") if params.get("duration") is not None else None
        interval = parse_duration_arg(params["interval"], "--interval") if params.get("interval") is not None else 1.0
        if interval <= 0:
            raise OtagError("INVALID_ARGUMENT", "--interval must be > 0")
        wopts = WatchOptions(codec=codec, include_raw=bool(params.get("include_raw")), attribute=params.get("attribute") or "Value",
                             interval=interval, count=count, duration=duration)
        adapter = get_adapter(protocol)
        timeout = target.timeout or gopts.timeout

        async def _stream() -> int:
            session = None
            seq = 0
            samples = 0
            changes = 0
            prev_snapshot = None
            loop = asyncio.get_running_loop()
            t0 = loop.time()
            try:
                session = await asyncio.wait_for(adapter.open(target, timeout), timeout=timeout)
                async for sample in session.watch(specs, wopts):
                    seq += 1
                    samples += 1
                    pts = [p.to_dict() for p in sample.points]
                    data = {"seq": seq, "elapsed_ms": int((loop.time() - t0) * 1000), "points": pts}
                    partial = partial_error_for("read", {"points": pts})
                    duration_ms = int((time.perf_counter() - start) * 1000)
                    if partial:
                        env = failure(partial, cmd, duration_ms, data=data)
                    else:
                        env = success(data, cmd, duration_ms)
                    _emit_watch_line(env, fmt, gopts.pretty)
                    if protocol == "opcua":
                        snap = tuple(json.dumps(p.get("value"), sort_keys=True, default=str) for p in pts)
                        if prev_snapshot is not None and snap != prev_snapshot:
                            changes += 1
                        prev_snapshot = snap
                duration_ms = int((time.perf_counter() - start) * 1000)
                summary = {"samples": samples, "changes": changes if protocol == "opcua" else None, "duration_ms": int((loop.time() - t0) * 1000)}
                final_data = {"final": True, "summary": summary}
                env = success(final_data, cmd, duration_ms, meta_extra={"final": True})
                _emit_watch_line(env, fmt, gopts.pretty)
                return 0
            except (OtagError, ApiError, asyncio.TimeoutError) as exc:
                if isinstance(exc, ApiError):
                    exc = OtagError(exc.code, exc.message, hint=exc.hint, retryable=exc.retryable, details=exc.details)
                elif isinstance(exc, asyncio.TimeoutError):
                    exc = OtagError("TIMEOUT", "operation timed out", retryable=True)
                duration_ms = int((time.perf_counter() - start) * 1000)
                env = failure(exc, cmd, duration_ms, data=None)
                _emit_watch_line(env, fmt, gopts.pretty)
                return exc.exit_code
            finally:
                if session is not None:
                    try:
                        await session.close()
                    except Exception:
                        pass

        return asyncio.run(_stream())
    except OtagError as exc:
        env = failure(exc, cmd, int((time.perf_counter() - start) * 1000))
        if gopts.format == "json":
            sys.stdout.write(dumps(sanitize_json(env), pretty=gopts.pretty) + "\n")
            sys.stdout.flush()
            return exc.exit_code
        try:
            fmt = _resolve_format(gopts.format, "watch")
        except OtagError:
            fmt = "text"
        _emit_watch_line(env, fmt, gopts.pretty)
        return exc.exit_code


def _emit_watch_line(env: dict[str, Any], fmt: str, pretty: bool) -> None:
    if fmt == "ndjson":
        sys.stdout.write(json.dumps(sanitize_json(env), ensure_ascii=False, separators=(",", ":")) + "\n")
    else:
        data = env.get("data")
        if data:
            sys.stdout.write(render_watch_line(data) + "\n")
        if not env.get("ok"):
            err = env.get("error") or {}
            sys.stderr.write(f"error: {err.get('code')} — {err.get('message')}\n")
            if err.get("hint"):
                sys.stderr.write(f"hint: {err['hint']}\n")
    sys.stdout.flush()


def _run_click_command(ctx: click.Context, protocol: str, verb: str, params: dict[str, Any]) -> int:
    gopts = _gopts_from_ctx(ctx)
    params = dict(params)
    # password via stdin
    if params.get("password_stdin"):
        if gopts.input_file == "-":
            err = OtagError("INVALID_ARGUMENT", "--password-stdin and --input - are mutually exclusive")
            return _emit_early_error(err, _CURRENT_RAW_ARGV)
        line = sys.stdin.readline()
        gopts.password_stdin = line.rstrip("\r\n")
    if verb == "watch":
        return _run_watch(protocol, params, gopts, ctx)
    try:
        _resolve_format(gopts.format, verb)
    except OtagError as exc:
        return _emit_early_error(exc, _CURRENT_RAW_ARGV)
    env, code = execute_once(protocol, verb, params, gopts, raw_argv=_CURRENT_RAW_ARGV)
    try:
        fmt = _resolve_format(gopts.format, verb)
    except OtagError as exc:
        return _emit_early_error(exc, _CURRENT_RAW_ARGV)
    _emit_envelope(env, fmt, gopts.pretty)
    if env.get("ok") and verb in ("read", "write"):
        selectors = [s for s in (params.get("selectors") or [])]
        target_key = gopts.targets[0] if len(gopts.targets) == 1 else (env.get("data", {}).get("target") or "")
        record_selectors(protocol, target_key, selectors)
    return code


def _make_command(protocol: str, verb: str) -> click.Command:
    params = _conn_params(protocol) + _verb_params(protocol, verb)

    def callback(**kwargs):
        ctx = click.get_current_context()
        return _run_click_command(ctx, protocol, verb, kwargs)

    help_text = f"{verb} over {protocol}."
    return click.Command(name=verb, callback=callback, params=params, help=help_text, context_settings={"help_option_names": ["-h", "--help"]})


# ---------------- top level group ----------------

@click.group(context_settings={"help_option_names": ["-h", "--help"]}, invoke_without_command=True)
@click.option("--format", "-o", "fmt", type=click.Choice(["auto", "json", "ndjson", "text"]), default="auto", help="Output format")
@click.option("--pretty", is_flag=True, default=False, help="Pretty-print JSON")
@click.option("--timeout", "-T", "timeout", default="5s", help="Total command timeout")
@click.option("--retries", "retries", default=None, type=int, help="Retries for read-only verbs")
@click.option("--input", "-i", "input_file", default=None, help="Batch JSON input file or -")
@click.option("--target", "targets", multiple=True, help="Named target or canonical URI")
@click.option("--debug", "-d", is_flag=True, default=False, help="Diagnostics on stderr")
@click.option("--version", "show_version", is_flag=True, default=False, help="Show version")
@click.pass_context
def cli(ctx: click.Context, fmt: str, pretty: bool, timeout: str, retries: int | None, input_file: str | None, targets: tuple[str, ...], debug: bool, show_version: bool) -> None:
    if show_version:
        click.echo(f"otagent {__version__}")
        ctx.exit(0)
    try:
        timeout_s = parse_duration(timeout)
    except ValueError as exc:
        raise OtagError("INVALID_ARGUMENT", f"invalid --timeout: {timeout!r}", hint="Use a duration like 500ms, 5s or 2m.") from exc
    if retries is not None and retries < 0:
        raise OtagError("INVALID_ARGUMENT", "--retries must be >= 0")
    ctx.obj = {
        "fmt": fmt, "pretty": pretty, "timeout": timeout_s, "retries": retries,
        "input": input_file, "targets": targets, "debug": debug,
    }
    if ctx.invoked_subcommand is None:
        sys.stderr.write(ctx.get_help() + "\n")
        ctx.exit(2)


def _make_protocol_group(protocol: str) -> click.Group:
    @click.pass_context
    def group_cb(ctx: click.Context) -> None:
        if ctx.invoked_subcommand is None:
            verbs = ", ".join(VERB_MATRIX[protocol])
            raise OtagError("INVALID_ARGUMENT", f"{protocol} requires a verb", hint=f"Available verbs: {verbs}. Example: otagent {protocol} read ...")

    group = click.Group(name=protocol, callback=group_cb, help=f"{protocol} protocol commands", invoke_without_command=True, no_args_is_help=False)
    for verb in VERB_MATRIX[protocol]:
        group.add_command(_make_command(protocol, verb))
    return group


for _p in PROTOCOLS:
    cli.add_command(_make_protocol_group(_p))


# ---------------- meta commands ----------------

@cli.command("schema")
@click.argument("command_ids", nargs=-1)
@click.pass_context
def schema_cmd(ctx: click.Context, command_ids: tuple[str, ...]) -> int:
    gopts = _gopts_from_ctx(ctx)
    start = time.perf_counter()
    try:
        data = build_schema(list(command_ids))
    except OtagError as exc:
        env = failure(exc, "schema", int((time.perf_counter() - start) * 1000))
        code = exc.exit_code
    else:
        env = success(data, "schema", int((time.perf_counter() - start) * 1000))
        code = 0
    fmt = _resolve_format(gopts.format, "version")
    if fmt == "text":
        click.echo(json.dumps(sanitize_json(env.get("data")), ensure_ascii=False, indent=2) if env.get("ok") else render_error(OtagError(env["error"]["code"], env["error"]["message"], hint=env["error"].get("hint"))))
    else:
        sys.stdout.write(dumps(sanitize_json(env), pretty=gopts.pretty) + "\n")
    return code


@cli.command("version")
@click.pass_context
def version_cmd(ctx: click.Context) -> int:
    gopts = _gopts_from_ctx(ctx)
    env = success({"version": __version__, "schema_version": SCHEMA_VERSION}, "version", 0)
    fmt = _resolve_format(gopts.format, "version")
    if fmt == "text":
        click.echo(f"otagent {__version__} (schema_version {SCHEMA_VERSION})")
    else:
        sys.stdout.write(dumps(sanitize_json(env), pretty=gopts.pretty) + "\n")
    return 0


@cli.group("completion", invoke_without_command=True)
@click.pass_context
def completion_group(ctx: click.Context) -> None:
    if ctx.invoked_subcommand is None:
        sys.stderr.write("Usage: otagent completion [bash|zsh|fish|install ...]\n")
        ctx.exit(2)


@completion_group.command("bash")
def completion_bash() -> None:
    sys.stdout.write(completion_script("bash"))
    sys.stdout.flush()


@completion_group.command("zsh")
def completion_zsh() -> None:
    sys.stdout.write(completion_script("zsh"))
    sys.stdout.flush()


@completion_group.command("fish")
def completion_fish() -> None:
    sys.stdout.write(completion_script("fish"))
    sys.stdout.flush()


@completion_group.command("install")
@click.option("--shell", "shell", default="auto", type=click.Choice(["auto", "bash", "zsh", "fish"]))
def completion_install_cmd(shell: str) -> None:
    if shell == "auto":
        detected = Path(os.environ.get("SHELL", "bash")).name
        shell = detected if detected in ("bash", "zsh", "fish") else "bash"
    paths = install_completion(shell)
    for p in paths:
        click.echo(f"installed {shell} completion: {p}")


@cli.command("__complete", hidden=True, context_settings={"ignore_unknown_options": True, "allow_extra_args": True})
@click.argument("args", nargs=-1, type=click.UNPROCESSED)
def complete_cmd(args: tuple[str, ...]) -> None:
    sys.stdout.write(render_complete(list(args)) + "\n")
    sys.stdout.flush()


@cli.command("mcp")
@click.option("--allow-write", "allow_write", is_flag=True, default=False, help="Expose write tools")
@click.option("--protocols", "protocols", default=None, help="Comma-separated protocol filter")
def mcp_cmd(allow_write: bool, protocols: str | None) -> None:
    from otagent.mcp_server import run_mcp_server

    run_mcp_server(allow_write=allow_write, protocols=protocols)


def _configure_library_logging(raw: list[str]) -> None:
    import logging

    debug = any(t in ("--debug", "-d") for t in raw)
    level = logging.DEBUG if debug else logging.CRITICAL + 1
    for name in ("pymodbus", "asyncua", "snap7", "bacpypes3", "bacpypes", "otagent"):
        logger = logging.getLogger(name)
        logger.setLevel(level)
        logger.propagate = False
    logging.getLogger().setLevel(level)


def main(argv: list[str] | None = None) -> None:
    global _CURRENT_RAW_ARGV
    raw = list(sys.argv[1:] if argv is None else argv)
    _CURRENT_RAW_ARGV = raw
    _configure_library_logging(raw)
    try:
        if raw and raw[0] == "__complete":
            sys.stdout.write(render_complete(raw[1:]) + "\n")
            sys.stdout.flush()
            sys.exit(0)
        norm = normalize_argv(raw)
    except OtagError as exc:
        sys.exit(_emit_early_error(exc, raw))
    try:
        result = cli.main(args=norm, prog_name="otagent", standalone_mode=False)
        sys.exit(result if isinstance(result, int) else 0)
    except click.exceptions.Exit as exc:
        sys.exit(exc.exit_code)
    except click.ClickException as exc:
        err = OtagError("INVALID_ARGUMENT", exc.format_message(), hint="Run `otagent --help` or `otagent schema` for valid commands and options.")
        sys.exit(_emit_early_error(err, raw))
    except OtagError as exc:
        sys.exit(_emit_early_error(exc, raw))
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
