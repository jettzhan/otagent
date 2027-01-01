"""Shell completion: `__complete` candidates, shell scripts and history cache."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from otagent import __version__
from otagent.config import load_config
from otagent.core.spec import (
    CONNECTION_PARAMS,
    GLOBAL_FLAGS,
    PROTOCOLS,
    SHORT_FLAGS,
    TYPE_ENUM,
    VERB_MATRIX,
    VERB_PARAMS,
    SELECTOR_META,
)

TARGET_VERBS = {"read", "write", "watch"}

FLAG_DESCRIPTIONS = {
    "--format": "Output format: auto|json|ndjson|text",
    "--pretty": "Pretty-print JSON",
    "--timeout": "Total command timeout (default 5s)",
    "--retries": "Retries for read-only verbs (default 0)",
    "--input": "Batch JSON input file or -",
    "--target": "Named target or canonical URI",
    "--debug": "Diagnostics on stderr",
    "--host": "Device host",
    "--port": "TCP/UDP port",
    "--unit": "Modbus unit id",
    "--endpoint": "OPC UA endpoint URL",
    "--security": "OPC UA security policy (default none)",
    "--username": "Username",
    "--password-file": "Password file",
    "--password-stdin": "Read password from stdin",
    "--device": "BACnet device instance",
    "--rack": "S7 rack (default 0)",
    "--slot": "S7 slot (default 1)",
    "--type": "Data type",
    "--count": "Element count",
    "--include-raw": "Include raw hex bytes",
    "--word-order": "big|little",
    "--byte-order": "big|little",
    "--layout": "abcd|cdab|badc|dcba",
    "--attribute": "OPC UA attribute (default Value)",
    "--value": "Value to write",
    "--verify": "Read back after writing",
    "--dry-run": "Validate and encode without connecting",
    "--allow-write": "Explicit write permission",
    "--priority": "BACnet write priority 1-16",
    "--node": "OPC UA starting NodeId (default i=85)",
    "--depth": "Browse depth",
    "--limit": "Maximum items",
    "--offset": "Skip first N items",
    "--filter": "Substring filter",
    "--kind": "S7 block kind: db|fb|fc|all",
    "--broadcast": "BACnet broadcast address",
    "--local": "Local/broadcast address",
    "--device-range": "BACnet device range a-b",
    "--units": "Modbus units, e.g. 1-16 or 1,2,5",
    "--duration": "Watch duration",
    "--interval": "Watch interval (default 1s)",
    "--object": "OPC UA object NodeId",
    "--method": "OPC UA method NodeId",
    "--arg": "OPC UA method argument JSON",
    "--help": "Show help",
}

_VALUE_FLAGS = {
    "--format", "-o", "--timeout", "-T", "--input", "-i", "--target", "--host", "-H",
    "--port", "-p", "--unit", "-U", "--endpoint", "-u", "--security", "--username",
    "--password-file", "--device", "-D", "--rack", "-r", "--slot", "-s", "--type", "-t",
    "--count", "-n", "--word-order", "--byte-order", "--layout", "--attribute", "-a",
    "--value", "--priority", "--node", "--depth", "--limit", "--offset", "--filter",
    "--kind", "--broadcast", "--local", "--device-range", "--units", "--duration",
    "--interval", "--object", "--method", "--arg",
}

_BOOL_FLAGS = {
    "--pretty", "--debug", "-d", "--include-raw", "--verify", "--dry-run", "--allow-write",
    "--password-stdin", "--help", "-h",
}

_ENUM_VALUES: dict[str, list[str]] = {
    "--format": ["auto", "json", "ndjson", "text"],
    "--type": list(TYPE_ENUM),
    "--word-order": ["big", "little"],
    "--byte-order": ["big", "little"],
    "--layout": ["abcd", "cdab", "badc", "dcba"],
    "--kind": ["db", "fb", "fc", "all"],
    "--priority": [str(i) for i in range(1, 17)],
    "--attribute": ["Value", "DisplayName", "Description", "DataType", "NodeClass", "BrowseName", "AccessLevel", "StatusCode"],
}


# ---------- history cache ----------

def _cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "otagent" / "complete"


def _cache_file(protocol: str, target_key: str) -> Path:
    digest = hashlib.sha256(f"{protocol}|{target_key}".encode()).hexdigest()[:16]
    return _cache_dir() / f"{protocol}-{digest}.json"


def record_selectors(protocol: str, target_key: str | None, selectors: list[str]) -> None:
    if not target_key or not selectors:
        return
    try:
        path = _cache_file(protocol, target_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        existing: list[str] = []
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                existing = [s for s in data if isinstance(s, str)]
        seen = set(existing)
        for s in selectors:
            if s and s not in seen:
                existing.append(s)
                seen.add(s)
        path.write_text(json.dumps(existing[-200:], ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def load_selectors(protocol: str, target_key: str | None) -> list[str]:
    if not target_key:
        return []
    try:
        path = _cache_file(protocol, target_key)
        if not path.exists():
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
        return [s for s in data if isinstance(s, str)] if isinstance(data, list) else []
    except Exception:
        return []


# ---------- completion engine ----------

def _profiles() -> list[tuple[str, str]]:
    try:
        cfg = load_config()
    except Exception:
        return []
    out = []
    for name, tcfg in cfg.get("targets", {}).items():
        desc = f"{tcfg.get('protocol', '?')} · {tcfg.get('host') or tcfg.get('endpoint') or ''}"
        out.append((f"@{name}", desc))
    return out


def _valid_flags(protocol: str, verb: str | None) -> list[str]:
    flags = ["--format", "--pretty", "--timeout", "--debug", "--input", "--target"]
    if verb in ("read", "browse", "probe", "discover", None):
        flags.append("--retries")
    conn = CONNECTION_PARAMS.get(protocol, {})
    for meta in conn.values():
        flags.append(meta["cli"])
    if protocol == "opcua" and verb is not None:
        flags.extend(["--security", "--username", "--password-file", "--password-stdin"])
    if verb and verb in VERB_PARAMS:
        from otagent.core.spec import UNSUPPORTED_BY_PROTOCOL, UNSUPPORTED_OPTIONS

        unsupported = UNSUPPORTED_BY_PROTOCOL.get(protocol, set()) | UNSUPPORTED_OPTIONS.get((protocol, verb), set())
        for name, meta in VERB_PARAMS[verb].items():
            if name == "selector" or name == "count_elems":
                continue
            if name in unsupported:
                continue
            if "cli" in meta:
                flags.append(meta["cli"])
    if verb in ("read", "write", "watch"):
        flags.extend(["--type", "--count"] if protocol in ("modbus", "s7") else [])
    return list(dict.fromkeys(flags))


def _flag_value_candidates(flag: str, protocol: str | None, verb: str | None) -> list[tuple[str, str]]:
    if flag in ("--target",):
        return _profiles()
    if flag == "--format":
        vals = ["auto", "json", "ndjson", "text"]
        if verb == "watch":
            vals = ["auto", "ndjson", "text"]
        return [(v, "") for v in vals]
    if flag in _ENUM_VALUES:
        vals = _ENUM_VALUES[flag]
        if flag == "--type" and protocol in ("opcua", "bacnet"):
            return []
        return [(v, "") for v in vals]
    if flag == "--input":
        return []
    return []


def _selector_candidates(protocol: str, current: str) -> list[tuple[str, str]]:
    if protocol == "modbus":
        return [(p + ":", "Modbus area") for p in ("coil", "di", "hr", "ir")]
    if protocol == "s7":
        return [
            ("DB", "Data block (e.g. DB1.DBD0)"),
            ("M", "Marker area (e.g. M0.0, MW10)"),
            ("I", "Input area (e.g. I0.0)"),
            ("Q", "Output area (e.g. Q0.0)"),
        ]
    if protocol == "bacnet":
        return [(t + ":", "BACnet object type") for t in sorted(
            ["analog-input", "analog-output", "analog-value", "binary-input", "binary-output",
             "binary-value", "multi-state-input", "multi-state-output", "multi-state-value", "device"]
        )]
    if protocol == "opcua":
        return []
    return []


def complete(args: list[str]) -> tuple[list[tuple[str, str]], int]:
    """Return (candidates[(value, description)], directive)."""
    tokens = list(args)
    current = tokens[-1] if tokens else ""
    prior = tokens[:-1] if tokens else []
    directive = 4  # no file completion by default

    if prior:
        first = next((t for t in prior if not t.startswith("-")), None)
        if first == "schema":
            from otagent.core.spec import command_ids

            items = [(cid, "command id") for cid in command_ids()]
            return [(c, d) for c, d in items if c.startswith(current)], directive
        if first == "completion":
            if "install" in prior:
                items = [(s, "shell") for s in ("auto", "bash", "zsh", "fish")]
            else:
                items = [(s, "shell") for s in ("bash", "zsh", "fish", "install")]
            return [(c, d) for c, d in items if c.startswith(current)], directive

    # protocol / verb detection
    protocol = None
    for tok in prior:
        if tok in PROTOCOLS:
            protocol = tok
            break
    verb = None
    if protocol:
        seen_proto = False
        for tok in prior:
            if not seen_proto:
                if tok == protocol:
                    seen_proto = True
                continue
            if tok in VERB_MATRIX.get(protocol, ()):
                verb = tok
                break
            if tok.startswith("-") or tok.startswith("@"):
                continue
            break
    # @profile may imply protocol (only if no explicit protocol)
    if protocol is None:
        for tok in prior:
            if tok.startswith("@") and len(tok) > 1:
                try:
                    cfg = load_config()
                    prof = cfg.get("targets", {}).get(tok[1:])
                    if prof:
                        protocol = prof.get("protocol")
                except Exception:
                    pass
                break

    # flag value completion
    if prior:
        last = prior[-1]
        if last in _VALUE_FLAGS or (last.startswith("--") and "=" not in last and last in _VALUE_FLAGS):
            if last == "--input":
                return [], 0
            cands = _flag_value_candidates(last, protocol, verb)
            return [(c, d) for c, d in cands if c.startswith(current)], directive
        if "=" in last and last.startswith("--") and last.split("=", 1)[0] in _VALUE_FLAGS:
            flag = last.split("=", 1)[0]
            return [(c, d) for c, d in _flag_value_candidates(flag, protocol, verb) if c.startswith(current)], directive
    if current.startswith("--") and "=" in current:
        flag = current.split("=", 1)[0]
        if flag in _VALUE_FLAGS:
            prefix = current.split("=", 1)[1]
            return [(c, d) for c, d in _flag_value_candidates(flag, protocol, verb) if c.startswith(prefix)], directive

    # @profile completion
    if current.startswith("@"):
        cands = _profiles()
        if protocol:
            cands = [p for p in cands if p[1].startswith(protocol + " ")]
        return [(c, d) for c, d in cands if c.startswith(current)], directive

    if protocol is None:
        if current.startswith("-"):
            items = [(f, FLAG_DESCRIPTIONS.get(f, "")) for f in ["--format", "--pretty", "--timeout", "--debug", "--target", "--help", "--version"]]
        else:
            items = [(p, "Protocol") for p in PROTOCOLS]
            items += _profiles()
            items += [("schema", "Machine-readable command catalog"), ("mcp", "Run MCP server (stdio)"), ("completion", "Shell completion"), ("version", "Show version")]
        return [(c, d) for c, d in items if c.startswith(current)], directive

    used_flags = {tok.split("=", 1)[0] for tok in prior if tok.startswith("--")}
    if current.startswith("-"):
        flags = _valid_flags(protocol, verb)
        items = []
        for f in flags:
            if f not in used_flags:
                items.append((f, FLAG_DESCRIPTIONS.get(f, "")))
        # short aliases
        all_short = {**SHORT_FLAGS["common"], **SHORT_FLAGS[protocol]}
        for long_flag, short in all_short.items():
            if long_flag in flags and long_flag not in used_flags:
                items.append((short, f"Alias for {long_flag}"))
        return [(c, d) for c, d in items if c.startswith(current)], directive

    if verb is None:
        items = [(v, "Verb") for v in VERB_MATRIX[protocol] if v != "discover" or protocol != "s7"]
        items += _selector_candidates(protocol, current)
        target_key = None
        for tok in prior:
            if tok.startswith("@") and len(tok) > 1:
                target_key = tok[1:]
        for idx, tok in enumerate(prior):
            if tok == "--target" and idx + 1 < len(prior):
                target_key = prior[idx + 1]
        items += [(s, "recent") for s in load_selectors(protocol, target_key)]
        items += [p for p in _profiles() if p[1].startswith(protocol + " ")]
        items += [(f, FLAG_DESCRIPTIONS.get(f, "")) for f in _valid_flags(protocol, None)]
        return [(c, d) for c, d in items if c.startswith(current)], directive

    if verb in TARGET_VERBS:
        items = _selector_candidates(protocol, current)
        # history cache
        target_key = None
        for tok in prior:
            if tok.startswith("@") and len(tok) > 1:
                target_key = tok[1:]
        for idx, tok in enumerate(prior):
            if tok == "--target" and idx + 1 < len(prior):
                target_key = prior[idx + 1]
        items += [(s, "recent") for s in load_selectors(protocol, target_key)]
        items += [p for p in _profiles() if p[1].startswith(protocol + " ")]
        return [(c, d) for c, d in items if c.startswith(current)], directive

    items = [p for p in _profiles() if p[1].startswith(protocol + " ")]
    return [(c, d) for c, d in items if c.startswith(current)], directive


def render_complete(args: list[str]) -> str:
    cands, directive = complete(args)
    lines = [f"{cand}\t{desc}" if desc else cand for cand, desc in cands]
    lines.append(f":{directive}")
    return "\n".join(lines)


# ---------- shell scripts ----------

_BASH = r'''# otagent bash completion
_otagent_complete() {
    local cur="${COMP_WORDS[COMP_CWORD]}"
    local words=("${COMP_WORDS[@]:1:COMP_CWORD}")
    words+=("$cur")
    local out
    out=$(otagent __complete "${words[@]}" 2>/dev/null) || return 0
    local line
    COMPREPLY=()
    while IFS= read -r line; do
        case "$line" in
            :*) ;;
            *) COMPREPLY+=("${line%%$'\t'*}") ;;
        esac
    done <<< "$out"
    return 0
}
complete -o default -F _otagent_complete otagent
'''

_ZSH = r'''#compdef otagent
_otagent() {
    local -a words
    words=("${words[@]:1:$CURRENT-1}")
    words+=("${words[CURRENT]}")
    local -a cands
    local line
    while IFS= read -r line; do
        case "$line" in
            :*) ;;
            *) cands+=("${line//$'\t'/':'}") ;;
        esac
    done < <(otagent __complete "${words[@]}" 2>/dev/null)
    _describe 'otagent' cands
}
compdef _otagent otagent
'''

_FISH = r'''# otagent fish completion
function __otagent_complete
    set -l tokens (commandline -opc)
    set -l cur (commandline -ct)
    set -l out (otagent __complete $tokens[2..-1] $cur 2>/dev/null)
    for line in $out
        switch $line
            case ':'
                continue
            case '*'
                echo $line
        end
    end
end
complete -c otagent -f -a '(__otagent_complete)'
'''

_POWERSHELL = r'''# otagent PowerShell completion
Register-ArgumentCompleter -Native -CommandName otagent -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)
    $words = $commandAst.CommandElements | Select-Object -Skip 1 | ForEach-Object { $_.ToString() }
    $words += $wordToComplete
    otagent __complete @words 2>$null | Where-Object { $_ -notmatch '^:' } | ForEach-Object {
        $parts = $_ -split "`t", 2
        [System.Management.Automation.CompletionResult]::new($parts[0], $parts[0], 'ParameterValue', ($(if ($parts.Length -gt 1) { $parts[1] } else { $parts[0] })))
    }
}
'''


def completion_script(shell: str) -> str:
    scripts = {"bash": _BASH, "zsh": _ZSH, "fish": _FISH, "powershell": _POWERSHELL}
    if shell not in scripts:
        raise ValueError(shell)
    return scripts[shell]


def install_completion(shell: str) -> list[Path]:
    """Write the script into the shell's standard user completion directory."""
    home = Path.home()
    script = completion_script(shell)
    written: list[Path] = []
    if shell == "bash":
        base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share") / "bash-completion" / "completions"
        dest = base / "otagent"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(script, encoding="utf-8")
        written.append(dest)
    elif shell == "zsh":
        base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share") / "zsh" / "site-functions"
        dest = base / "_otagent"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(script, encoding="utf-8")
        written.append(dest)
    elif shell == "fish":
        base = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "fish" / "completions"
        dest = base / "otagent.fish"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(script, encoding="utf-8")
        written.append(dest)
    elif shell == "powershell":
        base = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "otagent"
        dest = base / "completion.ps1"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(script, encoding="utf-8")
        written.append(dest)
    else:
        raise ValueError(shell)
    return written
