# otagent

**English** | [简体中文](README.md)

**An industrial-protocol CLI for AI agents.** One unified command model for Modbus, OPC UA, BACnet, and S7: stable JSON output, read-only by default, and a built-in MCP Server — designed for AI agents, and pleasant to use directly in a terminal for engineers.

> **Name**: `otagent` = **OT** (Operational Technology) + **agent** — the proxy layer between industrial field protocols and AI agents.

![protocols](https://img.shields.io/badge/protocols-Modbus%20%C2%B7%20OPC%20UA%20%C2%B7%20BACnet%20%C2%B7%20S7-blue)
![output](https://img.shields.io/badge/output-versioned%20JSON%20contract-informational)
![safety](https://img.shields.io/badge/safety-read--only%20by%20default-success)
![mcp](https://img.shields.io/badge/MCP-stdio-blueviolet)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
![license](https://img.shields.io/badge/license-Apache--2.0-blue)

[User Guide](docs/guide.md) · [CLI Specification](docs/cli-spec.md) · [Demos](docs/demo/)

```bash
otagent modbus -H 10.0.0.5 -U 1 hr:0 -n 2
otagent opcua   -u opc.tcp://10.0.0.5:4840 "ns=2;s=Temp"
otagent bacnet  -H 10.0.0.20 -D 100 analog-input:1/present-value
otagent s7      -H 10.0.0.30 DB1.DBD0 -t f32
```

### Demo

**CLI: read/write across four protocols (short commands against local simulated devices)**

![otagent demo](docs/demo/otagent-demo.gif)

Modbus, OPC UA, S7, and BACnet share the same short options `-H` / `-u` / `-D` / `-t`; writes are denied by default and require `--allow-write`, with `--dry-run` and `--verify` supported.

**Claude Code × otagent MCP: natural language → tool selection → cross-protocol read/write → independent verification**

![Claude Code MCP demo](docs/demo/claude-code-mcp.gif)

---

## Table of Contents

- [Motivation and Design Principles](#motivation-and-design-principles)
- [Installation](#installation)
- [Quick Start](#quick-start)
- [Capability Matrix](#capability-matrix)
- [Reading (`read`)](#reading-read)
- [Writing (`write`): Explicit Authorization](#writing-write-explicit-authorization)
- [probe / browse / discover / watch](#probe--browse--discover--watch)
- [Agent Integration](#agent-integration)
- [Profiles: Named Targets](#profiles-named-targets)
- [Shell Completion (Tab Completion)](#shell-completion-tab-completion)
- [Shorthand Syntax](#shorthand-syntax)
- [Connection Parameters and Defaults](#connection-parameters-and-defaults)
- [Documentation](#documentation)
- [Development](#development)
- [Contributing](#contributing)
- [Security and Disclaimer](#security-and-disclaimer)
- [License](#license)

---

## Motivation and Design Principles

Industrial protocol tooling is fragmented, tedious to debug, and hostile to automation. otagent is built around the following principles:

| Goal | Approach |
|---|---|
| **Unified protocol model** | Modbus, OPC UA, BACnet, and S7 share one set of verbs, selectors, and output contract |
| **Fast debugging** | Sensible defaults, explicit addressing, readable text output, short options, and Tab completion |
| **Agent integration** | Versioned JSON output contract (`schema_version`), `otagent schema` self-introspection, built-in MCP Server (stdio), stable error and exit codes |
| **Read-only by default** | Writes require `--allow-write` and are rejected before any network connection otherwise; supports `--dry-run` and `--verify` |
| **Cross-platform** | Pure Python, no GUI dependencies; works on servers, containers, and CI |

---

## Installation

### Option 1: System Packages (Recommended, No Python Required)

Download the latest package for your platform from the [GitHub Releases](https://github.com/jettzhan/otagent/releases) page. Packages bundle the Python runtime and all dependencies, so the `otagent` command works out of the box.

**Debian / Ubuntu (`.deb`)**

```bash
# Replace VERSION with the release version; arch: amd64 / arm64
VERSION=0.1.0
wget "https://github.com/jettzhan/otagent/releases/download/v${VERSION}/otagent_${VERSION}_amd64.deb"
sudo apt install "./otagent_${VERSION}_amd64.deb"
```

**RHEL / Fedora / openSUSE (`.rpm`)**

```bash
# arch: x86_64 / aarch64
VERSION=0.1.0
wget "https://github.com/jettzhan/otagent/releases/download/v${VERSION}/otagent-${VERSION}-1.x86_64.rpm"
sudo dnf install "./otagent-${VERSION}-1.x86_64.rpm"
# On yum-based systems: sudo yum install ./otagent-${VERSION}-1.x86_64.rpm
```

**Windows (`.exe` installer / `.zip` portable)**

Download `otagent-<version>-setup-x64.exe` from [Releases](https://github.com/jettzhan/otagent/releases) and run it, or unzip `otagent-<version>-windows-x64.zip` and run directly.

Package layout and uninstall:

- Linux packages install to `/opt/otagent/`, with `/usr/bin/otagent` as a symlink and docs in `/usr/share/doc/otagent/`
- Uninstall: `sudo apt remove otagent` (Debian/Ubuntu) or `sudo dnf remove otagent` (RHEL/Fedora)
- glibc requirements: amd64 needs glibc ≥ 2.35 (Ubuntu 22.04+ / Debian 12+ / RHEL 9+); arm64 needs glibc ≥ 2.39 (Ubuntu 24.04+)

### Option 2: pip Installation

Requirements: Python 3.11+.

```bash
pip install otagent
```

Install from source (for development, run from the repository root):

```bash
pip install -e ".[dev]"
```

### Verify the Installation

```bash
otagent version
```

---

## Quick Start

```bash
# Canonical form (scripts / agents)
otagent modbus read --host 10.0.0.5 --unit 1 hr:0 --count 2 --type u16

# Shorthand form (omit `read`, for engineers)
otagent modbus -H 10.0.0.5 -U 1 hr:0 -n 2 -t u16
```

Text output in a TTY:

```text
target   modbus://10.0.0.5:502?unit=1
hr:0     u16  [230, 5]
```

Output when piped or with explicit `--format json`:

```json
{"ok":true,"data":{"target":"modbus://10.0.0.5:502?unit=1","points":[{"selector":"hr:0","type":"u16","value":[230,5],"quality":"good","timestamp":"2026-12-31T11:27:00.123Z","source_timestamp":null}]},"error":null,"meta":{"schema_version":1,"command":"modbus.read","version":"0.1.0","duration_ms":12}}
```

---

## Capability Matrix

| Verb | Modbus | OPC UA | BACnet | S7 | Notes |
|---|:---:|:---:|:---:|:---:|---|
| `read` | ✓ | ✓ | ✓ | ✓ | Read points |
| `write` | ✓ | ✓ | ✓ | ✓ | Write points; requires `--allow-write` |
| `browse` | – | ✓ | ✓ | ✓ | Browse nodes / objects / blocks |
| `probe` | ✓ | ✓ | ✓ | ✓ | Connectivity probe and device identification |
| `discover` | ✓ | ✓ | ✓ | – | Discover slaves / endpoints / devices |
| `watch` | ✓ | ✓ | ✓ | ✓ | Bounded streaming samples |
| `call` | – | ✓ | – | – | Invoke a method (OPC UA); requires `--allow-write` |

---

## Reading (`read`)

Selectors are positional arguments and are returned in input order. Selector syntax per protocol:

| Protocol | Selector syntax | Examples |
|---|---|---|
| Modbus | `(coil\|di\|hr\|ir):<address>`, **0-based PDU address** | `hr:0`, `coil:3` |
| OPC UA | NodeId | `"ns=2;s=Temp"`, `i=2258` |
| BACnet | `<object-type>:<instance>/<property>` | `analog-input:1/present-value` |
| S7 | S7 absolute address | `DB1.DBD0`, `DB1.DBW4`, `DB1.DBX0.0`, `M0.0` |

```bash
# Modbus: read one f32 (2 registers), CDAB word order
otagent modbus -H 10.0.0.5 hr:0 -t f32 --layout cdab

# Multiple points
otagent modbus -H 10.0.0.5 hr:0 ir:2 coil:0

# OPC UA multiple nodes
otagent opcua -u opc.tcp://10.0.0.5:4840 "ns=2;s=Temp" "ns=2;s=Humidity"

# BACnet multiple properties on the same object
otagent bacnet -H 10.0.0.20 -D 100 analog-input:1/present-value analog-input:1/units

# S7
otagent s7 -H 10.0.0.30 --rack 0 --slot 1 DB1.DBD0 -t f32
```

- **Type** (`-t`): `bool u8 i8 u16 i16 u32 i32 u64 i64 f32 f64 string raw`
- **Count** (`-n`): read N elements per selector
- **Byte order**: `--word-order`, `--byte-order`, or `--layout abcd|cdab|badc|dcba` (Modbus / S7 only)

When per-point parameters differ, use `--input points.json`:

```json
[
  {"selector": "hr:0", "type": "f32"},
  {"selector": "hr:2", "type": "u16", "count": 3}
]
```

```bash
otagent modbus -H 10.0.0.5 --input points.json
```

---

## Writing (`write`): Explicit Authorization

Writes are disabled by default (deny by default): you must explicitly pass `--allow-write`, otherwise an error is returned before any connection is established.

```bash
$ otagent modbus write -H 10.0.0.5 hr:10 --value 25.5 -t f32
error: WRITE_NOT_ALLOWED — write requires --allow-write
hint: re-run with --allow-write: otagent modbus write --host 10.0.0.5 hr:10 --value 25.5 --type f32 --allow-write
# exit code 3
```

Dry run first (`--dry-run`): validates and encodes arguments only, no connection is made, and `--allow-write` is not required:

```bash
$ otagent modbus write -H 10.0.0.5 --dry-run hr:10 --value 25.5 -t f32
dry-run  modbus://10.0.0.5:502?unit=1
hr:10    f32  25.5  (encoded 41cc0000)
```

Performing a write (use `--verify` for read-back verification):

```bash
# Modbus
otagent modbus write -H 10.0.0.5 hr:10 --value 25.5 -t f32 --allow-write --verify

# OPC UA: selectors and --value pair up in order
otagent opcua write -u opc.tcp://10.0.0.5:4840 --allow-write \
  "ns=2;s=Setpoint" "ns=2;s=Enabled" --value 42.5 --value true

# BACnet with priority
otagent bacnet write -H 10.0.0.20 -D 100 --allow-write \
  analog-output:1/present-value --value 42.5 --priority 8

# S7
otagent s7 write -H 10.0.0.30 --allow-write DB1.DBD4 --value 42 -t i32
```

Write semantics and safety guarantees:

- `--allow-write` has no short option and cannot be inferred automatically
- Write commands are never retried automatically; writes exceeding a single protocol request limit are not split implicitly
- On partial failure in a batch write, each item is marked `accepted: true/false/null` and the overall result is `PARTIAL_FAILURE` (exit code 4)
- `accepted: null` means the result is unknown due to a dropped connection, distinct from success (`true`) and failure (`false`)

---

## probe / browse / discover / watch

```bash
# Connectivity probe and device identification
otagent modbus probe -H 10.0.0.5
otagent s7 probe -H 10.0.0.30

# Browse the address space
otagent opcua browse -u opc.tcp://10.0.0.5:4840 --node "ns=2;s=Line1" --depth 1 --limit 50
otagent bacnet browse -H 10.0.0.20 -D 100 --filter temp
otagent s7 browse -H 10.0.0.30 --kind db

# Discover (scan scope must be specified explicitly)
otagent bacnet discover --broadcast 10.0.0.255 --timeout 3s
otagent modbus discover -H 10.0.0.5 --units 1-16
otagent opcua discover -u opc.tcp://10.0.0.5:4840

# Bounded watch: at least one of --count or --duration is required
otagent modbus watch -H 10.0.0.5 hr:0 -n 1 --interval 1s --count 5 --format ndjson
otagent opcua watch -u opc.tcp://10.0.0.5:4840 "ns=2;s=Temp" --duration 10s --format ndjson

# Invoke a method (OPC UA): --arg is {"type":"<type>","value":<value>}
otagent opcua call -u opc.tcp://10.0.0.5:4840 --allow-write \
  --object "ns=2;i=1001" --method "ns=2;i=1002" \
  --arg '{"type":"Int32","value":2}' --arg '{"type":"Int32","value":3}'
```

---

## Agent Integration

### 1. Command Introspection: `otagent schema`

```bash
otagent schema              # all commands
otagent schema modbus.read  # a single command
```

Each command entry includes: arguments, defaults, selector regexes, response structure, error codes, examples, and whether it modifies the device or requires write permission. An agent can construct every valid invocation from this output alone.

### 2. Output Contract

For one-shot commands with `--format json`, stdout is always a single JSON document with four fixed top-level keys:

```json
{
  "ok": true,
  "data": {},
  "error": null,
  "meta": {"schema_version": 1, "command": "modbus.read", "version": "0.1.0", "duration_ms": 12}
}
```

Partial failures use the same envelope: `ok: false`, data that succeeded stays in `data`, and failed points carry their own `error` in their entries:

```json
{
  "ok": false,
  "data": {
    "target": "opc.tcp://10.0.0.5:4840",
    "points": [
      {"selector": "ns=2;s=Temp", "type": "Float", "value": 23.4, "quality": "good", "timestamp": "2026-12-31T11:27:00.123Z", "source_timestamp": null},
      {"selector": "ns=2;s=Missing", "type": null, "value": null, "quality": "bad", "timestamp": "2026-12-31T11:27:00.123Z", "source_timestamp": null,
       "error": {"code": "NOT_FOUND", "message": "BadNodeIdUnknown", "details": {"status": "BadNodeIdUnknown"}}}
    ]
  },
  "error": {
    "code": "PARTIAL_FAILURE",
    "message": "1 of 2 points failed",
    "hint": "Inspect data.points[].quality and data.points[].error for per-point details.",
    "retryable": false,
    "details": {"succeeded": 1, "failed": 1}
  },
  "meta": {"schema_version": 1, "command": "opcua.read", "version": "0.1.0", "duration_ms": 15}
}
```

### 3. Exit Codes and Error Codes

| Exit code | Meaning |
|---|---|
| 0 | All succeeded |
| 1 | Runtime failure (see `error.code`) |
| 2 | Usage / input error (including `UNSUPPORTED`) |
| 3 | Denied by read-only policy (`WRITE_NOT_ALLOWED`) |
| 4 | Partial success (`PARTIAL_FAILURE`) |
| 130 | Interrupted by SIGINT |

Common `error.code` values: `INVALID_ARGUMENT`, `UNSUPPORTED`, `WRITE_NOT_ALLOWED`, `PARTIAL_FAILURE`, `CONNECTION_FAILED`, `AUTH_FAILED`, `TIMEOUT`, `PROTOCOL_ERROR`, `DEVICE_ERROR`, `NOT_FOUND`. Native protocol error codes are preserved in `error.details`. See [Section 9 of the specification](docs/cli-spec.md#9-错误模型与退出码) for the complete definitions (in Chinese).

### 4. MCP Server

```bash
# By default only read-only tools are registered: modbus_read, opcua_browse, s7_probe ...
otagent mcp

# Register write tools: modbus_write, opcua_write, opcua_call ...
otagent mcp --allow-write

# Expose only specified protocols
otagent mcp --protocols modbus,opcua
```

- Transport: stdio (stdout is used exclusively for MCP protocol messages)
- Tool names: `<protocol>_<verb>`
- Input: structured JSON; output: the same JSON envelope as the CLI
- Write tools are registered only when `--allow-write` or `OTAGENT_MCP_ALLOW_WRITE=1` is set

Example MCP client configuration:

```json
{
  "mcpServers": {
    "otagent": {
      "command": "otagent",
      "args": ["mcp", "--protocols", "modbus,opcua"]
    }
  }
}
```

---

## Profiles: Named Targets

Save connection parameters to `~/.config/otagent/config.toml`:

```toml
[targets.plc1]
protocol = "modbus"
host = "10.0.0.5"
unit = 1

[targets.line1-ua]
protocol = "opcua"
endpoint = "opc.tcp://10.0.0.5:4840"
username = "operator"
password_file = "/run/secrets/ua.pass"

[targets.ahu-1]
protocol = "bacnet"
host = "10.0.0.20"
device = 100

[targets.s7-line1]
protocol = "s7"
host = "10.0.0.30"
rack = 0
slot = 1
```

Reference by `--target`, or use `@<name>` as a positional shorthand:

```bash
otagent modbus read --target plc1 hr:0 --count 2 --type u16
otagent @plc1 hr:0 -n 2 -t u16
otagent @plc1 write hr:10 --value 25.5 -t f32 --allow-write
otagent @plc1 probe

# Override a single connection parameter temporarily
otagent @plc1 --host 10.0.0.6 hr:0
```

- Precedence: explicit CLI options > `--target` (name or URI) > protocol defaults
- The config file does not accept plaintext passwords; use `password_file`, `--password-stdin`, or the `OTAGENT_PASSWORD` environment variable
- Custom config path: `OTAGENT_CONFIG=/path/to/my.toml`

---

## Shell Completion (Tab Completion)

```bash
# Enable in the current session
eval "$(otagent completion bash)"
source <(otagent completion zsh)
otagent completion fish | source

# Persistent installation
otagent completion install --shell auto
```

Completion covers: protocols, verbs, valid options and enum values for the current command, profile names, per-protocol selector prefixes and built-in dictionaries (BACnet object/property, S7 area notations), and a cache of previously used addresses.

Device-level live completion (e.g. browsing OPC UA nodes, BACnet objects, S7 blocks) is disabled by default:

```bash
OTAGENT_COMPLETE_LIVE=1 otagent ...
```

```toml
[completion]
live = true
```

Live completion constraints: read-only, no scanning, no broadcasting; 500ms hard timeout per attempt; results cached for 5 minutes; failures silently fall back to static candidates without blocking terminal input.

---

## Shorthand Syntax

The canonical long form is the only complete syntax; shorthand is normalized to an equivalent canonical invocation at parse time, producing identical output, errors, and exit codes.

| Shorthand | Equivalent canonical form |
|---|---|
| `otagent modbus -H 10.0.0.5 hr:0` | `otagent modbus read --host 10.0.0.5 hr:0` |
| `otagent @plc1 hr:0` | `otagent modbus read --target plc1 hr:0` |
| `otagent @plc1 write hr:10 --value 25.5 -t f32 --allow-write` | `otagent modbus write --target plc1 hr:10 --value 25.5 --type f32 --allow-write` |

- Only `read` may omit the verb; write operations are never inferred from arguments
- Short options: `-H` host, `-p` port, `-U` unit, `-u` endpoint, `-D` device, `-r`/`-s` rack/slot, `-t` type, `-n` count, `-T` timeout, `-o` format, `-i` input, `-a` attribute, `-d` debug
- `--allow-write`, `--dry-run`, and `--verify` have no short forms

---

## Connection Parameters and Defaults

| Protocol | Required | Defaults | Canonical URI |
|---|---|---|---|
| modbus | `--host` | port `502`, unit `1` | `modbus://host:502?unit=1` |
| opcua | `--endpoint` | security `none` | `opc.tcp://host:4840` |
| bacnet | `--host`, `--device` | port `47808` | `bacnet://host:47808?device=100` |
| s7 | `--host` | port `102`, rack `0`, slot `1` | `s7://host:102?rack=0&slot=1` |

Global options:

| Option | Default | Description |
|---|---|---|
| `--format auto\|json\|ndjson\|text` | `auto` | `text` in a TTY, `json` when not a TTY (`ndjson` for `watch`) |
| `--timeout <duration>` | `5s` | Total timeout for the whole command |
| `--retries <n>` | `0` | Accepted by read-only verbs only |
| `--debug` | off | Diagnostic output to stderr |
| `--pretty` | off | `json` / `ndjson` only: pretty-print with indentation; compact by default |
| `--help` / `--version` | – | Human-oriented; for machine-readable definitions use `otagent schema` |

> The current OPC UA implementation supports only `--security none` (anonymous and username/password authentication); security policies requiring certificates return `UNSUPPORTED`.

---

## Documentation

- [User Guide (in Chinese)](docs/guide.md) — get started in 5 minutes, four-protocol cheat sheet, common tasks, pitfalls, AI/MCP setup
- [CLI Specification v1 (in Chinese)](docs/cli-spec.md) — command syntax, output contract, error model, safety model, MCP, completion
- `otagent --help`, `otagent schema`
- Demos: [CLI read/write across four protocols](docs/demo/otagent-demo.gif) · [Claude Code × MCP](docs/demo/claude-code-mcp.gif) · [Field test notes](docs/demo/claude-code-mcp.md)

## Development

```bash
pip install -e ".[dev]"
pytest
```

## Contributing

Issues and pull requests are welcome.

- Before filing an issue, check the specification and `otagent schema` output first
- New protocols or verbs must not change existing verbs, the output envelope, or error codes; only compatible additions are allowed
- Breaking changes must bump `schema_version`
- Make sure tests pass and add tests for new behavior before submitting

## Security and Disclaimer

otagent targets industrial field devices, and write operations can directly affect physical equipment and production processes. Always verify commands in a test environment or with `--dry-run` first, and ensure you have the proper authorization; the authors and contributors accept no liability for any loss caused by using this tool.

If you find a security issue, please do not open a public issue; contact the maintainers privately through the repository's security channel.

## License

[Apache License 2.0](LICENSE) © otagent contributors
