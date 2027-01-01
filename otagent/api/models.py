"""Protocol API data models shared by core, adapters and the CLI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from otagent.core.codec import CodecOptions
from otagent.core.util import now_iso


@dataclass
class Target:
    protocol: str
    host: str | None = None
    port: int | None = None
    unit: int | None = None
    endpoint: str | None = None
    device: int | None = None
    rack: int | None = None
    slot: int | None = None
    security: str | None = None
    username: str | None = None
    password: str | None = None
    password_file: str | None = None
    timeout: float | None = None
    retries: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def uri(self) -> str:
        proto = self.protocol
        if proto == "modbus":
            port = self.port or 502
            unit = self.unit if self.unit is not None else 1
            return f"modbus://{self.host}:{port}?unit={unit}"
        if proto == "opcua":
            return self.endpoint or ""
        if proto == "bacnet":
            port = self.port or 47808
            suffix = f"?device={self.device}" if self.device is not None else ""
            return f"bacnet://{self.host}:{port}{suffix}"
        if proto == "s7":
            port = self.port or 102
            rack = self.rack if self.rack is not None else 0
            slot = self.slot if self.slot is not None else 1
            return f"s7://{self.host}:{port}?rack={rack}&slot={slot}"
        return f"{proto}://{self.host}"


@dataclass
class PointSpec:
    selector: str
    type: str | None = None
    count: int = 1


@dataclass
class WriteItem:
    selector: str
    value: Any
    type: str | None = None


@dataclass
class ReadOptions:
    codec: CodecOptions = field(default_factory=CodecOptions)
    include_raw: bool = False
    attribute: str = "Value"


@dataclass
class WriteOptions:
    codec: CodecOptions = field(default_factory=CodecOptions)
    priority: int | None = None
    verify: bool = False
    dry_run: bool = False


@dataclass
class BrowseOptions:
    node: str | None = None
    depth: int = 1
    limit: int = 100
    offset: int = 0
    filter: str | None = None
    kind: str = "db"


@dataclass
class WatchOptions:
    codec: CodecOptions = field(default_factory=CodecOptions)
    include_raw: bool = False
    attribute: str = "Value"
    interval: float = 1.0
    count: int | None = None
    duration: float | None = None


@dataclass
class CallOptions:
    dry_run: bool = False
    args: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class DiscoverOptions:
    broadcast: str | None = None
    local: str | None = None
    device_range: tuple[int, int] | None = None
    units: list[int] | None = None
    timeout: float | None = None


@dataclass
class PointError:
    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


@dataclass
class PointResult:
    selector: str
    type: str | None = None
    value: Any = None
    quality: str = "good"
    timestamp: str = field(default_factory=now_iso)
    source_timestamp: str | None = None
    raw: str | None = None
    error: PointError | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "selector": self.selector,
            "type": self.type,
            "value": self.value,
            "quality": self.quality,
            "timestamp": self.timestamp,
            "source_timestamp": self.source_timestamp,
        }
        if self.raw is not None:
            out["raw"] = self.raw
        if self.error is not None:
            out["error"] = self.error.to_dict()
        return out


@dataclass
class WriteResult:
    selector: str
    type: str | None = None
    value: Any = None
    accepted: bool | None = None
    verified: bool | None = None
    readback: Any = None
    encoded: str | None = None
    error: PointError | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "selector": self.selector,
            "type": self.type,
            "value": self.value,
            "accepted": self.accepted,
            "verified": self.verified,
            "readback": self.readback,
        }
        if self.encoded is not None:
            out["encoded"] = self.encoded
        if self.error is not None:
            out["error"] = self.error.to_dict()
        return out


@dataclass
class BrowseItem:
    id: str
    name: str | None
    kind: str
    depth: int
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "kind": self.kind, "depth": self.depth, "details": self.details}


@dataclass
class BrowsePage:
    items: list[BrowseItem]
    truncated: bool
    next_offset: int | None
    limit: int
    offset: int
    node: str | None = None

    def to_dict(self, target_uri: str) -> dict[str, Any]:
        out: dict[str, Any] = {"target": target_uri}
        if self.node is not None:
            out["node"] = self.node
        out.update(
            {
                "items": [item.to_dict() for item in self.items],
                "truncated": self.truncated,
                "next_offset": self.next_offset,
                "limit": self.limit,
                "offset": self.offset,
            }
        )
        return out


@dataclass
class Identity:
    vendor: str | None = None
    model: str | None = None
    firmware: str | None = None
    serial: str | None = None
    native: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "vendor": self.vendor,
            "model": self.model,
            "firmware": self.firmware,
            "serial": self.serial,
            "native": self.native,
        }


@dataclass
class ProbeResult:
    reachable: bool
    latency_ms: int | None = None
    identity: Identity | None = None

    def to_dict(self, target_uri: str) -> dict[str, Any]:
        return {
            "target": target_uri,
            "reachable": self.reachable,
            "latency_ms": self.latency_ms,
            "identity": (self.identity or Identity()).to_dict(),
        }


@dataclass
class DiscoverResult:
    data: dict[str, Any]


@dataclass
class CallOutput:
    type: str
    value: Any

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "value": self.value}


@dataclass
class WatchSample:
    points: list[PointResult]
