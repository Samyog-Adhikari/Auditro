"""Unit tests for M1-T2 AuthService, CredentialStore, and ActivityService."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from auditro.core.exceptions import AccessDeniedError, AuthError
from auditro.data.dtos import ActivityItemDTO, UserProfileDTO
from auditro.services.activity_service import ActivityService
from auditro.services.auth_service import AuthService


class _FakeStore:
    def __init__(self) -> None:
        self.access: str | None = None
        self.refresh: str | None = None

    def save_session_tokens(self, access_token: str, refresh_token: str) -> None:
        self.access = access_token
        self.refresh = refresh_token

    def load_session_tokens(self) -> tuple[str | None, str | None]:
        return self.access, self.refresh

    def clear_session_tokens(self) -> None:
        self.access = None
        self.refresh = None


class _FakeAuthRepo:
    def __init__(self) -> None:
        self.signed_out = False

    def sign_in_with_password(self, email: str, password: str) -> tuple[UserProfileDTO, str, str]:
        if password != "secret123":
            raise AuthError("Invalid credentials")
        return (
            UserProfileDTO(id="u1", email=email, full_name="Sita", role="admin"),
            "acc-1",
            "ref-1",
        )

    def restore_session(
        self, access_token: str, refresh_token: str
    ) -> tuple[UserProfileDTO, str, str]:
        del access_token, refresh_token
        return (
            UserProfileDTO(id="u1", email="sita@firm.com.np", full_name="Sita", role="admin"),
            "acc-2",
            "ref-2",
        )

    def sign_out(self) -> None:
        self.signed_out = True


class _FakeActivityRepo:
    def list_activity(self, **_kwargs: Any) -> list[ActivityItemDTO]:
        return [
            ActivityItemDTO(
                id="a1",
                at=datetime(2026, 12, 21, 9, 0, tzinfo=UTC),
                actor_id="u1",
                actor_name="Sita",
                action="task.claimed",
                entity_type="daily_task",
                entity_id="DT-20830906-0001",
                summary="Self-picked task",
            )
        ]


def test_auth_service_signin_restore_and_signout() -> None:
    store = _FakeStore()
    repo = _FakeAuthRepo()
    svc = AuthService(repo=repo, store=store)  # type: ignore[arg-type]

    with pytest.raises(AuthError):
        svc.sign_in("sita@firm.com.np", "wrong")

    profile = svc.sign_in("sita@firm.com.np", "secret123")
    assert profile.role == "admin"
    assert store.access == "acc-1"

    restored = svc.restore_session()
    assert restored is not None
    assert store.access == "acc-2"

    svc.sign_out()
    assert repo.signed_out is True
    assert store.access is None
    assert svc.current_user is None


def test_activity_service_enforces_role_and_exports_csv(tmp_path: Path) -> None:
    svc = ActivityService(repo=_FakeActivityRepo())  # type: ignore[arg-type]
    junior = UserProfileDTO(id="u2", email="jr@firm.com.np", full_name="Jr", role="junior")
    admin = UserProfileDTO(id="u1", email="ad@firm.com.np", full_name="Ad", role="admin")

    with pytest.raises(AccessDeniedError):
        svc.list_activity(junior)

    items = svc.list_activity(admin)
    assert len(items) == 1
    out_csv = svc.export_csv(items, tmp_path / "activity.csv")
    content = out_csv.read_text(encoding="utf-8-sig")
    assert "DT-20830906-0001" in content
    assert "task.claimed" in content
