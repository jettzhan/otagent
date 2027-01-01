"""Human-readable text renderer (presentation layer only)."""

from __future__ import annotations

import json
from typing import Any

from otagent.core.errors import OtagError


def _fmt_value(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _table(rows: list[list[str]], headers: list[str]) -> str:
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    lines = ["  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)).rstrip()]
    for row in rows:
        lines.append("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip())
    return "\n".join(lines)


def render_data(command: str, data: Any) -> str:
    verb = command.split(".", 1)[1] if "." in command else command
    if not isinstance(data, dict):
        return str(data)
    if verb == "read":
        lines = [f"target   {data.get('target', '')}"]
        rows = []
        for p in data.get("points", []):
            value = _fmt_value(p.get("value"))
            if p.get("quality") == "bad":
                err = p.get("error") or {}
                value = f"ERROR {err.get('code', '')}: {err.get('message', '')}"
            rows.append([str(p.get("selector", "")), str(p.get("type") or "-"), value])
        lines.append(_table(rows, ["SELECTOR", "TYPE", "VALUE"]))
        return "\n".join(lines)
    if verb == "write":
        lines = [f"target   {data.get('target', '')}"]
        rows = []
        for w in data.get("writes", []):
            if data.get("dry_run"):
                status = f"dry-run {w.get('encoded', '')}"
            elif w.get("accepted") is True:
                status = "accepted"
                if w.get("verified") is True:
                    status += " verified"
                elif w.get("verified") is False:
                    status += " verify-failed"
            elif w.get("accepted") is False:
                err = w.get("error") or {}
                status = f"rejected {err.get('code', '')}: {err.get('message', '')}"
            else:
                status = "uncertain"
            rows.append([str(w.get("selector", "")), str(w.get("type") or "-"), _fmt_value(w.get("value")), status])
        lines.append(_table(rows, ["SELECTOR", "TYPE", "VALUE", "STATUS"]))
        return "\n".join(lines)
    if verb == "browse":
        lines = [f"target   {data.get('target', '')}"]
        if data.get("node"):
            lines.append(f"node     {data['node']}")
        rows = [[str(it.get("id", "")), str(it.get("kind", "")), str(it.get("name") or "-")] for it in data.get("items", [])]
        lines.append(_table(rows, ["ID", "KIND", "NAME"]))
        if data.get("truncated"):
            lines.append(f"truncated: next --offset {data.get('next_offset')}")
        return "\n".join(lines)
    if verb == "probe":
        ident = data.get("identity") or {}
        lines = [
            f"target      {data.get('target', '')}",
            f"reachable   {_fmt_value(data.get('reachable'))}",
            f"latency_ms  {_fmt_value(data.get('latency_ms'))}",
            f"vendor      {_fmt_value(ident.get('vendor'))}",
            f"model       {_fmt_value(ident.get('model'))}",
            f"firmware    {_fmt_value(ident.get('firmware'))}",
            f"serial      {_fmt_value(ident.get('serial'))}",
        ]
        return "\n".join(lines)
    if verb == "discover":
        lines = []
        if "endpoints" in data:
            lines.append(f"target   {data.get('target', '')}")
            rows = [[str(e.get("endpoint_url", "")), str(e.get("security_mode", "")), str(e.get("security_policy_uri", ""))] for e in data.get("endpoints", [])]
            lines.append(_table(rows, ["ENDPOINT", "SECURITY", "POLICY"]))
            return "\n".join(lines)
        rows = [[str(r.get("target", "")), _fmt_value(r.get("reachable")), _fmt_value(r.get("latency_ms"))] for r in data.get("results", [])]
        lines.append(_table(rows, ["TARGET", "REACHABLE", "LATENCY_MS"]))
        lines.append(f"total {len(rows)}")
        return "\n".join(lines)
    if verb == "call":
        lines = [f"target   {data.get('target', '')}"]
        rows = [[str(o.get("type", "")), _fmt_value(o.get("value"))] for o in data.get("outputs", [])]
        lines.append(_table(rows, ["TYPE", "VALUE"]) if rows else "outputs  (none)")
        return "\n".join(lines)
    return json.dumps(data, ensure_ascii=False, indent=2)


def render_error(error: OtagError) -> str:
    text = f"error: {error.code} — {error.message}"
    if error.hint:
        text += f"\nhint: {error.hint}"
    return text


def render_watch_line(data: dict[str, Any]) -> str:
    parts = []
    for p in data.get("points", []):
        value = _fmt_value(p.get("value"))
        if p.get("quality") == "bad":
            err = p.get("error") or {}
            value = f"ERROR {err.get('code', '')}"
        parts.append(f"{p.get('selector')}={value}")
    if data.get("final"):
        s = data.get("summary") or {}
        return f"done samples={s.get('samples')} changes={s.get('changes')} duration_ms={s.get('duration_ms')}"
    return f"[{data.get('seq')}] " + " ".join(parts)
