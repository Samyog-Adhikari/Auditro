"""Unit tests for the async Realtime bridge used by the synchronous desktop app."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

from auditro.data.client import SupabaseGateway
from auditro.services.realtime_service import RealtimeService


def test_realtime_subscribes_to_scoped_tables_and_closes_cleanly() -> None:
    subscriptions: list[tuple[str, str, list[str]]] = []
    observed: dict[str, object] = {}
    service: RealtimeService

    class _Channel:
        def on_postgres_changes(
            self,
            _event: str,
            _callback: object,
            *,
            schema: str,
            table: str,
            select: list[str],
        ) -> _Channel:
            assert schema == "public"
            subscriptions.append((schema, table, select))
            return self

        async def subscribe(self, callback: object) -> _Channel:
            assert callable(callback)
            asyncio.get_running_loop().call_soon(service._stop_event.set)  # type: ignore[union-attr]
            return self

    class _Realtime:
        async def set_auth(self, token: str) -> None:
            observed["token"] = token

        async def close(self) -> None:
            observed["socket_closed"] = True

    class _Client:
        realtime = _Realtime()

        def channel(self, _name: str) -> _Channel:
            return _Channel()

        async def remove_all_channels(self) -> None:
            observed["channels_removed"] = True

    async def client_factory(_url: str, _anon_key: str) -> Any:
        return _Client()

    gateway = MagicMock(spec=SupabaseGateway)
    gateway.settings = SimpleNamespace(
        supabase_url="https://auditro.example.test",
        supabase_anon_key="public-test-key",
    )
    service = RealtimeService(gateway, client_factory=client_factory)
    asyncio.run(service._subscribe("user-jwt"))

    assert subscriptions == [
        ("public", "daily_tasks", ["id"]),
        ("public", "activity_log", ["id"]),
        ("public", "tickets", ["id"]),
    ]
    assert observed == {
        "token": "user-jwt",
        "channels_removed": True,
        "socket_closed": True,
    }
