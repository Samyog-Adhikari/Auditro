"""Tests for Admin-only staff and client access service rules."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import UserProfileDTO
from auditro.services.user_admin_service import UserAdminService


def _actor(role: str = "admin") -> UserProfileDTO:
    return UserProfileDTO(
        id="admin-1", email="admin@firm.test", full_name="Admin", role=role  # type: ignore[arg-type]
    )


def test_only_active_admin_can_invite_staff() -> None:
    repo = MagicMock()
    service = UserAdminService(repo)

    with pytest.raises(AccessDeniedError):
        service.invite_staff(_actor("manager"), "staff@firm.test", "Staff Member")
    with pytest.raises(GateError, match="valid company email"):
        service.invite_staff(_actor(), "bad", "Staff Member")

    service.invite_staff(_actor(), "  New.Staff@Firm.Test ", "  New   Staff ")

    repo.invite_staff.assert_called_once_with("new.staff@firm.test", "New Staff")


def test_staff_access_changes_require_reason_and_safe_rule_role() -> None:
    repo = MagicMock()
    service = UserAdminService(repo)

    with pytest.raises(GateError, match="senior and Admin"):
        service.update_profile(
            _actor(),
            "staff-1",
            role="junior",
            can_approve_rules=True,
            is_active=True,
            reason="Access change reason",
        )
    with pytest.raises(GateError, match="clear reason"):
        service.update_profile(
            _actor(),
            "staff-1",
            role="senior",
            can_approve_rules=True,
            is_active=True,
            reason="short",
        )

    with pytest.raises(GateError, match="another Admin"):
        service.update_profile(
            _actor(),
            "admin-1",
            role="admin",
            can_approve_rules=True,
            is_active=False,
            reason="Employee leaving firm",
        )
    repo.update_profile.assert_not_called()
