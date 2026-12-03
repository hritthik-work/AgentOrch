"""In-memory snapshots of gateway-authorized routing candidates."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from app.connectors.gateway import Resource


@dataclass(frozen=True)
class RegistrySnapshot:
    resources: Mapping[str, Resource]
    warnings: tuple[str, ...]


class ResourceRegistry:
    def __init__(self, gateway):
        self.gateway = gateway
        self._lock = asyncio.Lock()
        self._snapshot = RegistrySnapshot(MappingProxyType({}), ())

    @property
    def snapshot(self):
        return self._snapshot

    async def refresh(self):
        # Publish only complete discovery results; a failed refresh never authorizes
        # execution using an old snapshot. Each turn must await its own refresh.
        async with self._lock:
            resources, warnings = await self.gateway.discover()
            self._snapshot = RegistrySnapshot(
                MappingProxyType(dict(resources)), tuple(warnings)
            )
            return self._snapshot
