"""Authenticated Supabase Realtime bridge for the synchronous desktop app."""
from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from threading import Event, Thread
from typing import Any

from PySide6.QtCore import QObject, Signal
from supabase import create_async_client

from auditro.data.client import SupabaseGateway

AsyncClientFactory = Callable[[str, str], Awaitable[Any]]
_REALTIME_TABLES = ("daily_tasks", "activity_log", "tickets")


class RealtimeService(QObject):
    """Receive RLS-scoped table events on an asyncio thread and notify Qt safely."""

    table_changed = Signal(str)
    status_changed = Signal(str)

    def __init__(
        self,
        gateway: SupabaseGateway,
        *,
        client_factory: AsyncClientFactory = create_async_client,
    ) -> None:
        super().__init__()
        self.gateway = gateway
        self.client_factory = client_factory
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._stop_requested = Event()
        self._thread: Thread | None = None
        self._auth_subscription: Any = None
        self._async_client: Any = None

    def start(self) -> None:
        """Start one authenticated channel on a background asyncio event loop."""
        if self._thread is not None and self._thread.is_alive():
            return
        token = self.gateway.access_token()
        if not token:
            self.status_changed.emit("Realtime unavailable; manual refresh is active")
            return
        self._stop_requested.clear()
        self._auth_subscription = self.gateway.client.auth.on_auth_state_change(
            self._on_auth_state_change
        )
        self._thread = Thread(
            target=self._run_loop,
            args=(token,),
            name="Auditro-Realtime",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop the channel and unsubscribe the sync Auth listener."""
        self._stop_requested.set()
        subscription = self._auth_subscription
        self._auth_subscription = None
        if subscription is not None:
            with contextlib.suppress(Exception):
                subscription.unsubscribe()
        loop = self._loop
        stop_event = self._stop_event
        if loop is not None and not loop.is_closed():
            if stop_event is not None:
                loop.call_soon_threadsafe(stop_event.set)
            else:
                loop.call_soon_threadsafe(loop.stop)

    def _on_auth_state_change(self, event: object, session: object) -> None:
        token = getattr(session, "access_token", None) if session is not None else None
        loop = self._loop
        client = self._async_client
        if token and loop is not None and client is not None and not loop.is_closed():
            loop.call_soon_threadsafe(
                lambda: asyncio.create_task(client.realtime.set_auth(str(token)))
            )
        elif str(getattr(event, "value", event)) == "SIGNED_OUT":
            self.stop()

    def _run_loop(self, token: str) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        task = loop.create_task(self._subscribe(token))
        task.add_done_callback(lambda _task: loop.stop())
        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for background_task in pending:
                background_task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.close()
            self._loop = None
            self._stop_event = None
            self._async_client = None

    async def _subscribe(self, token: str) -> None:
        client: Any = None
        try:
            client = await self.client_factory(
                self.gateway.settings.supabase_url.strip(),
                self.gateway.settings.supabase_anon_key.strip(),
            )
            self._async_client = client
            await client.realtime.set_auth(token)
            channel = client.channel("auditro-workspace-changes")
            for table_name in _REALTIME_TABLES:
                channel.on_postgres_changes(
                    "*",
                    lambda _payload, name=table_name: self.table_changed.emit(name),
                    schema="public",
                    table=table_name,
                    select=["id"],
                )
            self._stop_event = asyncio.Event()
            await channel.subscribe(self._on_subscription_state)
            if self._stop_requested.is_set():
                self._stop_event.set()
            await self._stop_event.wait()
        except Exception:
            self.status_changed.emit("Realtime unavailable; manual refresh is active")
        finally:
            if client is not None:
                with contextlib.suppress(Exception):
                    await client.remove_all_channels()
                with contextlib.suppress(Exception):
                    await client.realtime.close()

    def _on_subscription_state(self, status: object, error: Exception | None) -> None:
        status_name = str(getattr(status, "name", status))
        if error is not None or status_name in {"CHANNEL_ERROR", "TIMED_OUT"}:
            self.status_changed.emit("Realtime reconnecting; manual refresh is active")
        elif status_name == "SUBSCRIBED":
            self.status_changed.emit("Realtime connected")
