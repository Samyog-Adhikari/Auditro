"""Headless UI tests for Admin Staff & Access view."""
from __future__ import annotations

from unittest.mock import MagicMock

from pytestqt.qtbot import QtBot

from auditro.data.dtos import ClientDTO, UserProfileDTO
from auditro.services.user_admin_service import UserAdminService
from auditro.ui.views.staff_access_view import StaffAccessView


def test_staff_access_view_displays_profiles_and_client_file_access(qtbot: QtBot) -> None:
    admin = UserProfileDTO(
        id="admin-1", email="admin@firm.test", full_name="Admin", role="admin"
    )
    staff = UserProfileDTO(
        id="staff-1", email="staff@firm.test", full_name="Staff Member", role="junior"
    )
    client = ClientDTO(
        id="client-1", code="ACME", legal_name="Acme Limited", pan="123456789"
    )
    service = MagicMock(spec=UserAdminService)
    service.list_staff.return_value = [admin, staff]
    service.list_client_members.return_value = []
    client_service = MagicMock()
    client_service.list_clients.return_value = [client]
    view = StaffAccessView(service, client_service, admin)
    qtbot.addWidget(view)

    qtbot.waitUntil(lambda: view.staff_table.rowCount() == 2, timeout=3000)
    qtbot.waitUntil(lambda: view.client_combo.count() == 1, timeout=3000)
    view.staff_table.selectRow(1)

    assert view.staff_table.item(1, 0).text() == "Staff Member"  # type: ignore[union-attr]
    assert view.edit_btn.isEnabled()
    assert view.access_btn.text() == "Grant File Access"


def test_staff_access_navigation_is_admin_only() -> None:
    from auditro.ui.app_window import NAV_ITEMS

    item = next(nav for nav in NAV_ITEMS if nav.key == "staff_access")

    assert item.min_roles == ("admin",)
