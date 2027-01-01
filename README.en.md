# otagent

[简体中文](README.md) | **English**

**An agent-friendly CLI for industrial protocols.** One unified command model for Modbus, OPC UA, BACnet, and S7: stable JSON output, read-only by default, and a built-in MCP server.

![protocols](https://img.shields.io/badge/protocols-Modbus%20%C2%B7%20OPC%20UA%20%C2%B7%20BACnet%20%C2%B7%20S7-blue)
![output](https://img.shields.io/badge/output-versioned%20JSON%20contract-informational)
![safety](https://img.shields.io/badge/safety-read--only%20by%20default-success)
![mcp](https://img.shields.io/badge/MCP-stdio-blueviolet)
![license](https://img.shields.io/badge/license-Apache--2.0-blue)

[User Guide](docs/guide.md) · [CLI Spec](docs/cli-spec.md)

```bash
otagent modbus -H 10.0.0.5 -U 1 hr:0 -n 2
otagent opcua   -u opc.tcp://10.0.0.5:4840 "ns=2;s=Temp"
otagent bacnet  -H 10.0.0.20 -D 100 analog-input:1/present-value
otagent s7      -H 10.0.0.30 DB1.DBD0 -t f32
```

<p align="center">
  <img src="docs/demo/otagent-demo.gif" alt="CLI four-protocol read/write" width="48%">
  <img src="docs/demo/claude-code-mcp.gif" alt="Claude Code × otagent MCP" width="48%">
</p>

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

## Capability Matrix

| Verb | Modbus | OPC UA | BACnet | S7 | Description |
|---|:---:|:---:|:---:|:---:|---|
| `read` | ✓ | ✓ | ✓ | ✓ | Read points |
| `write` | ✓ | ✓ | ✓ | ✓ | Write points, requires `--allow-write` |
| `browse` | – | ✓ | ✓ | ✓ | Browse nodes / objects / blocks |
| `probe` | ✓ | ✓ | ✓ | ✓ | Connectivity probe |
| `discover` | ✓ | ✓ | ✓ | – | Discover slaves / endpoints / devices |
| `watch` | ✓ | ✓ | ✓ | ✓ | Bounded streaming samples |
| `call` | – | ✓ | – | – | Invoke methods (OPC UA), requires `--allow-write` |

## Usage

```bash
# Read (the verb can be omitted; short options -H/-u/-D/-t)
otagent modbus -H 10.0.0.5 -U 1 hr:0 -t f32 --layout cdab
otagent opcua -u opc.tcp://10.0.0.5:4840 "ns=2;s=Temp"
otagent bacnet -H 10.0.0.20 -D 100 analog-input:1/present-value
otagent s7 -H 10.0.0.30 --rack 0 --slot 1 DB1.DBD0 -t f32

# Writes are denied by default and require explicit authorization
otagent modbus write -H 10.0.0.5 hr:10 --value 25.5 -t f32 --allow-write --verify

# Probe / browse / watch
otagent modbus probe -H 10.0.0.5
otagent opcua browse -u opc.tcp://10.0.0.5:4840 --node "ns=2;s=Line1" --depth 1
otagent modbus watch -H 10.0.0.5 hr:0 --interval 1s --count 5 --format ndjson

# Agent integration
otagent schema              # Command introspection with full params and response contract
otagent mcp                 # MCP server (stdio, read-only tools by default)
otagent mcp --allow-write   # Register write tools
```

## Output Contract

Under `--format json`, stdout is always a JSON document with the same four top-level keys:

```json
{"ok":true,"data":{},"error":null,"meta":{"schema_version":1,"command":"modbus.read","version":"0.1.0","duration_ms":12}}
```

Exit codes: `0` success · `1` runtime failure · `2` usage error · `3` rejected by read-only policy · `4` partial success · `130` SIGINT.

MCP client configuration:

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

## More

- [User Guide](docs/guide.md) — four-protocol cheat sheet, common tasks, AI/MCP integration
- [CLI Spec](docs/cli-spec.md) — full syntax, output contract, error model
- Profiles, shell completion, `otagent schema`, and more are covered in the docs

## Development and License

```bash
pip install -e ".[dev]"
pytest
```

[Apache License 2.0](LICENSE) © otagent contributors
