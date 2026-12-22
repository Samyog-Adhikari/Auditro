"""Create an automation-PC Supabase client with no persisted Auth session."""

from __future__ import annotations

from supabase import Client, ClientOptions, create_client

from auditro.worker.config import GateWorkerSettings


def create_worker_supabase_client(settings: GateWorkerSettings) -> Client:
    """Create a service-role client for the headless worker process only."""
    return create_client(
        settings.supabase_url,
        settings.supabase_secret_key.get_secret_value(),
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )
