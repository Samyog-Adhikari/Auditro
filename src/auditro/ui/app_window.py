"""Main desktop window with role-aware sidebar, logo slot, status bar, and view stack."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from auditro import __version__
from auditro.core.config import Settings
from auditro.data.client import SupabaseGateway
from auditro.data.dtos import UserProfileDTO
from auditro.data.repositories.activity_repo import ActivityRepository
from auditro.data.repositories.client_repo import ClientRepository
from auditro.data.repositories.rule_repo import RuleRepository
from auditro.data.repositories.task_repo import TaskRepository
from auditro.data.repositories.ticket_repo import TicketRepository
from auditro.services.activity_service import ActivityService
from auditro.services.approval_service import ApprovalService
from auditro.services.client_service import ClientService
from auditro.services.drive_service import DriveService
from auditro.services.report_service import ReportService
from auditro.services.rule_service import RuleService
from auditro.services.task_service import TaskService
from auditro.services.ticket_service import TicketService
from auditro.ui.views.activity_view import ActivityView
from auditro.ui.views.check_file_view import CheckFileView
from auditro.ui.views.clients_view import ClientsView
from auditro.ui.views.daily_tasks_view import DailyTasksView
from auditro.ui.views.master_tasks_view import MasterTasksView
from auditro.ui.views.reports_view import ReportsView
from auditro.ui.views.rules_view import RulesView
from auditro.ui.views.settings_view import SettingsView
from auditro.ui.views.tickets_view import TicketsView
from auditro.ui.views.verify_view import VerifyView
from auditro.ui.views.waivers_view import WaiversView
from auditro.ui.widgets.logo_widget import BrandLogoWidget
from auditro.utils.dates_bs import ktm_today_ad_and_bs


@dataclass(frozen=True)
class NavItem:
    """Sidebar navigation item definition."""

    key: str
    label: str
    min_roles: tuple[str, ...]


NAV_ITEMS: tuple[NavItem, ...] = (
    NavItem("daily_tasks", "Daily Tasks", ("junior", "senior", "manager", "partner", "admin")),
    NavItem("master_tasks", "Master Tasks", ("senior", "manager", "partner", "admin")),
    NavItem("activity", "Activity Monitor", ("manager", "partner", "admin")),
    NavItem("check_file", "Check File", ("junior", "senior", "manager", "partner", "admin")),
    NavItem("tickets", "Gate Tickets", ("junior", "senior", "manager", "partner", "admin")),
    NavItem("verify", "OCR Verification", ("junior", "senior", "manager", "partner", "admin")),
    NavItem("clients", "Clients", ("senior", "manager", "partner", "admin")),
    NavItem("rules", "Rules & Dry Run", ("senior", "manager", "partner", "admin")),
    NavItem("waivers", "Waivers & History", ("senior", "manager", "partner", "admin")),
    NavItem("reports", "Reports", ("manager", "partner", "admin")),
    NavItem("settings", "Settings", ("junior", "senior", "manager", "partner", "admin")),
)


class MainWindow(QMainWindow):
    """Primary desktop window hosting navigation, toast banner, and stacked views."""

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        self.setWindowTitle(f"Auditro v{__version__} — Quality Review Gate & Task Workspace")
        self.resize(1280, 800)
        self.setMinimumSize(980, 640)

        root = QWidget()
        root.setObjectName("MainContent")
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Sidebar
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        side_layout = QVBoxLayout(self.sidebar)
        side_layout.setContentsMargins(14, 16, 14, 14)
        side_layout.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        self.logo_widget = BrandLogoWidget(settings.assets_dir, size=38, parent=self.sidebar)
        brand_row.addWidget(self.logo_widget)

        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        title_lbl = QLabel("Auditro")
        title_lbl.setObjectName("BrandTitle")
        sub_lbl = QLabel("Quality Review Gate")
        sub_lbl.setObjectName("BrandSubtitle")
        brand_text.addWidget(title_lbl)
        brand_text.addWidget(sub_lbl)
        brand_row.addLayout(brand_text)
        brand_row.addStretch(1)
        side_layout.addLayout(brand_row)
        side_layout.addSpacing(12)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        self.view_indices: dict[str, int] = {}

        self.stack = QStackedWidget()
        for item in NAV_ITEMS:
            btn = QPushButton(item.label)
            btn.setProperty("nav", True)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _checked=False, k=item.key: self.switch_view(k))
            self.nav_group.addButton(btn)
            self.nav_buttons[item.key] = btn
            side_layout.addWidget(btn)

            placeholder = self._make_placeholder_view(item.label)
            self.view_indices[item.key] = self.stack.addWidget(placeholder)

        side_layout.addStretch(1)

        self.user_badge = QLabel("Not signed in")
        self.user_badge.setObjectName("BrandSubtitle")
        self.user_badge.setWordWrap(True)
        side_layout.addWidget(self.user_badge)

        self.sign_out_btn = QPushButton("Sign Out")
        self.sign_out_btn.setProperty("secondary", True)
        self.sign_out_btn.hide()
        side_layout.addWidget(self.sign_out_btn)

        # Right content area
        right_col = QWidget()
        right_layout = QVBoxLayout(right_col)
        right_layout.setContentsMargins(18, 16, 18, 12)
        right_layout.setSpacing(12)

        self.toast_banner = QFrame()
        self.toast_banner.setObjectName("ToastBanner")
        toast_layout = QHBoxLayout(self.toast_banner)
        toast_layout.setContentsMargins(8, 4, 8, 4)
        self.toast_label = QLabel("")
        self.toast_label.setWordWrap(True)
        toast_close = QPushButton("Dismiss")
        toast_close.setProperty("secondary", True)
        toast_close.clicked.connect(self.toast_banner.hide)
        toast_layout.addWidget(self.toast_label, 1)
        toast_layout.addWidget(toast_close)
        self.toast_banner.hide()

        right_layout.addWidget(self.toast_banner)
        right_layout.addWidget(self.stack, 1)

        root_layout.addWidget(self.sidebar)
        root_layout.addWidget(right_col, 1)
        self.setCentralWidget(root)

        ad_today, bs_today = ktm_today_ad_and_bs()
        self.connection_label = QLabel("Supabase: Offline / Local Mode")
        self.date_label = QLabel(f"BS {bs_today} ({ad_today.isoformat()})")
        self.statusBar().addWidget(self.connection_label)
        self.statusBar().addPermanentWidget(self.date_label)

        self.apply_role_visibility("junior")
        self.switch_view("daily_tasks")

    def _make_placeholder_view(self, title: str) -> QWidget:
        frame = QFrame()
        frame.setProperty("card", True)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(24, 24, 24, 24)
        heading = QLabel(title)
        heading.setStyleSheet("font-size: 18px; font-weight: 700;")
        desc = QLabel("Module ready for milestone binding.")
        desc.setStyleSheet("color: #64748B;")
        layout.addWidget(heading)
        layout.addWidget(desc)
        layout.addStretch(1)
        return frame

    def register_view(self, key: str, widget: QWidget) -> None:
        """Replace the placeholder widget for a navigation key."""
        idx = self.view_indices.get(key)
        if idx is None:
            return
        old = self.stack.widget(idx)
        if old is not None:
            self.stack.removeWidget(old)
            old.deleteLater()
        self.stack.insertWidget(idx, widget)
        if self.nav_buttons[key].isChecked():
            self.stack.setCurrentIndex(idx)

    def switch_view(self, key: str) -> None:
        """Activate a sidebar view by key."""
        if key not in self.view_indices:
            return
        self.nav_buttons[key].setChecked(True)
        self.stack.setCurrentIndex(self.view_indices[key])

    def apply_role_visibility(self, role: str, *, full_name: str = "") -> None:
        """Show/hide navigation tabs based on authenticated user role."""
        for item in NAV_ITEMS:
            btn = self.nav_buttons[item.key]
            visible = role in item.min_roles
            btn.setVisible(visible)
        if full_name:
            self.user_badge.setText(f"{full_name} ({role})")
            self.sign_out_btn.show()
        else:
            self.user_badge.setText(f"Role: {role}")

    def show_error(self, code: str, message: str) -> None:
        """Display a non-blocking error banner at the top of the workspace."""
        self.toast_label.setText(f"{code}: {message}")
        self.toast_banner.show()

    def set_connection_status(self, text: str) -> None:
        """Update the bottom status bar connection text."""
        self.connection_label.setText(text)
        self.connection_label.setAlignment(Qt.AlignmentFlag.AlignLeft)

    def bind_workspace(
        self,
        actor: UserProfileDTO,
        *,
        gateway: SupabaseGateway | None = None,
    ) -> None:
        """Instantiate and register all desktop views for the active user session."""
        is_prod = self.settings.auditor_env == "prod"
        rules_dir = self.settings.rules_dir
        matrix_path = rules_dir / "approval_matrix.yaml"

        ticket_repo = TicketRepository(gateway) if gateway else None
        rule_repo = RuleRepository(gateway) if gateway else None

        ticket_svc = TicketService(ticket_repo, rules_dir=rules_dir, production=is_prod)
        rule_svc = RuleService(rule_repo, rules_dir=rules_dir)
        approval_svc = ApprovalService(gateway, matrix_path=matrix_path)
        report_svc = ReportService(gateway)
        drive_svc = DriveService()

        self.register_view("check_file", CheckFileView(ticket_svc, actor=actor))
        self.register_view("tickets", TicketsView(ticket_svc, actor))
        self.register_view("verify", VerifyView())
        self.register_view("rules", RulesView(rule_svc, actor))
        self.register_view("waivers", WaiversView(approval_svc))
        self.register_view("reports", ReportsView(report_svc, actor))
        self.register_view(
            "settings",
            SettingsView(self.settings, drive_service=drive_svc, actor=actor),
        )

        if gateway is not None:
            task_svc = TaskService(TaskRepository(gateway))
            activity_svc = ActivityService(ActivityRepository(gateway))
            client_svc = ClientService(ClientRepository(gateway))
            self.register_view("daily_tasks", DailyTasksView(task_svc, actor))
            self.register_view("master_tasks", MasterTasksView(task_svc, actor))
            self.register_view("activity", ActivityView(activity_svc, actor))
            self.register_view("clients", ClientsView(client_svc, actor))
            self.register_view(
                "check_file",
                CheckFileView(ticket_svc, client_service=client_svc, actor=actor),
            )
            self.set_connection_status(f"Supabase: Connected ({actor.email})")
        else:
            self.set_connection_status("Supabase: Offline / Local Gate Mode")

        self.apply_role_visibility(actor.role, full_name=actor.full_name)
        self.switch_view("daily_tasks" if gateway is not None else "check_file")
