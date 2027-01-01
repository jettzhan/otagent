"""Protocol API layer interfaces: adapters and one-shot sessions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from otagent.api.errors import UnsupportedCapability
from otagent.api.models import (
    BrowseOptions,
    BrowsePage,
    CallOptions,
    CallOutput,
    DiscoverOptions,
    DiscoverResult,
    PointResult,
    PointSpec,
    ProbeResult,
    ReadOptions,
    Target,
    WatchOptions,
    WatchSample,
    WriteItem,
    WriteOptions,
    WriteResult,
)


class ProtocolSession(ABC):
    """A single-use session; open -> operate -> close within one command."""

    @abstractmethod
    async def close(self) -> None: ...

    async def read(self, points: list[PointSpec], options: ReadOptions) -> list[PointResult]:
        raise UnsupportedCapability("read is not supported by this protocol")

    async def write(self, items: list[WriteItem], options: WriteOptions) -> list[WriteResult]:
        raise UnsupportedCapability("write is not supported by this protocol")

    async def browse(self, options: BrowseOptions) -> BrowsePage:
        raise UnsupportedCapability("browse is not supported by this protocol")

    async def probe(self) -> ProbeResult:
        raise UnsupportedCapability("probe is not supported by this protocol")

    async def call(self, object_id: str, method_id: str, options: CallOptions) -> list[CallOutput]:
        raise UnsupportedCapability("call is not supported by this protocol")

    def watch(self, points: list[PointSpec], options: WatchOptions) -> AsyncIterator[WatchSample]:
        raise UnsupportedCapability("watch is not supported by this protocol")


class ProtocolAdapter(ABC):
    protocol: str
    verbs: frozenset[str]

    @abstractmethod
    async def open(self, target: Target, timeout: float) -> ProtocolSession: ...

    async def discover(self, target: Target, options: DiscoverOptions) -> DiscoverResult:
        raise UnsupportedCapability(f"discover is not supported by {self.protocol}")

    async def dry_run_write(self, target: Target, items: list[WriteItem], options: WriteOptions) -> list[WriteResult]:
        raise UnsupportedCapability("write is not supported by this protocol")

    @asynccontextmanager
    async def session(self, target: Target, timeout: float) -> AsyncIterator[ProtocolSession]:
        session = await self.open(target, timeout)
        try:
            yield session
        finally:
            try:
                await session.close()
            except Exception:
                pass
