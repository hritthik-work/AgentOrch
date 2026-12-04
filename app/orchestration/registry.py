"""Bounded session-scoped snapshots of gateway-authorized resources."""

import asyncio
import math
import os
import time
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from app.connectors.gateway import Resource


@dataclass(frozen=True)
class RegistrySnapshot:
    resources: Mapping[str, Resource]
    warnings: tuple[str, ...]


class ResourceRegistry:
    def __init__(self, gateway, *, ttl=None, max_sessions=256):
        self.gateway = gateway
        self.ttl = (
            float(os.getenv("REGISTRY_CACHE_TTL_SECONDS", "300"))
            if ttl is None
            else ttl
        )
        if not math.isfinite(self.ttl) or self.ttl < 0:
            raise ValueError("REGISTRY_CACHE_TTL_SECONDS must be nonnegative")
        self.max_sessions = max_sessions
        self._lock = asyncio.Lock()
        self._snapshot = RegistrySnapshot(MappingProxyType({}), ())
        self._sessions = OrderedDict()

    @property
    def snapshot(self):
        return self._snapshot

    async def _refresh(self):
        resources, warnings = await self.gateway.discover()
        snapshot = RegistrySnapshot(MappingProxyType(dict(resources)), tuple(warnings))
        self._snapshot = snapshot
        return snapshot

    async def refresh(self):
        async with self._lock:
            return await self._refresh()

    async def get(self, session_id):
        # No server-side identity exists for OpenAI-compatible requests.
        if session_id is None:
            return await self.refresh(), False
        async with self._lock:
            cached = self._sessions.get(session_id)
            if cached and time.monotonic() < cached[0]:
                self._sessions.move_to_end(session_id)
                return cached[1], True
            self._sessions.pop(session_id, None)
            snapshot = await self._refresh()
            # Retry transient category failures next turn, rather than caching them.
            incomplete = any(
                "unavailable" in warning.lower() for warning in snapshot.warnings
            )
            if self.ttl and not incomplete:
                self._sessions[session_id] = (time.monotonic() + self.ttl, snapshot)
                while len(self._sessions) > self.max_sessions:
                    self._sessions.popitem(last=False)
            return snapshot, False
