"""Main desktop window with role-aware sidebar, logo slot, status bar, and view stack."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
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
    section: str


NAV_ITEMS: tuple[NavItem, ...] = (
    NavItem(
        "daily_tasks",
        "Daily Tasks",
        ("junior", "senior", "manager", "partner", "admin"),
        "WORKSPACE",
    ),
    NavItem("master_tasks", "Master Tasks", ("senior", "manager", "partner", "admin"), "WORKSPACE"),
    NavItem("activity", "Activity Monitor", ("manager", "partner", "admin"), "WORKSPACE"),
    NavItem(
        "check_file",
        "Check File",
        ("junior", "senior", "manager", "partner", "admin"),
        "QUALITY REVIEW",
    ),
    NavItem(
        "tickets",
        "Gate Tickets",
        ("junior", "senior", "manager", "partner", "admin"),
        "QUALITY REVIEW",
    ),
    NavItem(
        "verify",
        "OCR Verification",
        ("junior", "senior", "manager", "partner", "admin"),
        "QUALITY REVIEW",
    ),
    NavItem("clients", "Clients", ("senior", "manager", "partner", "admin"), "ADMINISTRATION"),
    NavItem(
        "rules",
        "Rules & Dry Run",
        ("senior", "manager", "partner", "admin"),
        "ADMINISTRATION",
    ),
    NavItem(
        "waivers",
        "Waivers & History",
        ("senior", "manager", "partner", "admin"),
        "ADMINISTRATION",
    ),
    NavItem("reports", "Reports", ("manager", "partner", "admin"), "ADMINISTRATION"),
    NavItem(
        "settings",
        "Settings",
        ("junior", "senior", "manager", "partner", "admin"),
        "ADMINISTRATION",
    ),
)

NAV_ICONS: dict[str, str] = {
    "daily_tasks": "list-todo",
    "master_tasks": "clipboard-list",
    "activity": "activity",
    "check_file": "file-check",
    "tickets": "ticket",
    "verify": "scan-search",
    "clients": "users-round",
    "rules": "list-checks",
    "waivers": "shield-check",
    "reports": "chart-no-axes-combined",
    "settings": "settings-2",
}

class MainWindow(QMainWindow):
    """Primary desktop window hosting navigation, toast banner, and stacked views."""

    sign_out_requested = Signal()

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        self.setWindowTitle(f"Auditro v{__version__} — Quality Review Gate & Task Workspace")
        self.resize(1360, 860)
        self.setMinimumSize(1040, 680)

        root = QWidget()
        root.setObjectName("MainContent")
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Sidebar
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setMinimumWidth(246)
        self.sidebar.setMaximumWidth(246)
        side_layout = QVBoxLayout(self.sidebar)
        side_layout.setContentsMargins(16, 18, 16, 14)
        side_layout.setSpacing(7)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        self.logo_widget = BrandLogoWidget(settings.assets_dir, size=38, parent=self.sidebar)
        brand_row.addWidget(self.logo_widget)

        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        title_lbl = QLabel("Auditro")
        title_lbl.setObjectName("BrandTitle")
        sub_lbl = QLabel("QUALITY REVIEW DESK")
        sub_lbl.setObjectName("BrandSubtitle")
        brand_text.addWidget(title_lbl)
        brand_text.addWidget(sub_lbl)
        brand_row.addLayout(brand_text)
        brand_row.addStretch(1)
        side_layout.addLayout(brand_row)
        side_layout.addSpacing(8)

        self.nav_scroll = QScrollArea()
        self.nav_scroll.setObjectName("NavScroll")
        self.nav_scroll.setWidgetResizable(True)
        self.nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav_content = QWidget()
        self.nav_content.setObjectName("NavContent")
        nav_layout = QVBoxLayout(self.nav_content)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(3)
        self.nav_scroll.setWidget(self.nav_content)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        self.view_indices: dict[str, int] = {}
        self.nav_sections: dict[str, QLabel] = {}

        self.stack = QStackedWidget()
        for item in NAV_ITEMS:
            if item.section not in self.nav_sections:
                section = QLabel(item.section)
                section.setObjectName("NavSection")
                self.nav_sections[item.section] = section
                nav_layout.addWidget(section)

            btn = QPushButton(item.label)
            btn.setProperty("nav", True)
            btn.setCheckable(True)
            btn.setMinimumHeight(32)
            icon_path = settings.assets_dir / "icons" / f"{NAV_ICONS[item.key]}.svg"
            if icon_path.is_file():
                btn.setIcon(QIcon(str(icon_path)))
                btn.setIconSize(QSize(17, 17))
            btn.clicked.connect(lambda _checked=False, k=item.key: self.switch_view(k))
            self.nav_group.addButton(btn)
            self.nav_buttons[item.key] = btn
            nav_layout.addWidget(btn)

            placeholder = self._make_placeholder_view(item.label)
            self.view_indices[item.key] = self.stack.addWidget(placeholder)

        nav_layout.addStretch(1)
        side_layout.addWidget(self.nav_scroll, 1)

        profile = QFrame()
        profile.setObjectName("SidebarProfile")
        profile_layout = QVBoxLayout(profile)
        profile_layout.setContentsMargins(12, 11, 12, 11)
        profile_layout.setSpacing(5)
        self.user_badge = QLabel("Not signed in")
        self.user_badge.setObjectName("SidebarUserName")
        self.user_badge.setWordWrap(True)
        self.user_role_label = QLabel("Local workspace")
        self.user_role_label.setObjectName("SidebarUserRole")
        profile_layout.addWidget(self.user_badge)
        profile_layout.addWidget(self.user_role_label)

        self.sign_out_btn = QPushButton("Sign Out")
        self.sign_out_btn.setProperty("secondary", True)
        self.sign_out_btn.hide()
        self.sign_out_btn.clicked.connect(self.sign_out_requested.emit)
        profile_layout.addWidget(self.sign_out_btn)
        side_layout.addWidget(profile)

        # Right content area
        right_col = QWidget()
        right_layout = QVBoxLayout(right_col)
        right_layout.setContentsMargins(22, 18, 22, 12)
        right_layout.setSpacing(13)

        workspace_bar = QFrame()
        workspace_bar.setObjectName("WorkspaceBar")
        bar_layout = QHBoxLayout(workspace_bar)
        bar_layout.setContentsMargins(17, 11, 17, 11)
        bar_layout.setSpacing(12)
        heading_col = QVBoxLayout()
        heading_col.setSpacing(2)
        workspace_title = QLabel("Auditro Workspace")
        workspace_title.setObjectName("WorkspaceTitle")
        workspace_hint = QLabel("Tasks, review and client delivery")
        workspace_hint.setObjectName("WorkspaceHint")
        heading_col.addWidget(workspace_title)
        heading_col.addWidget(workspace_hint)
        bar_layout.addLayout(heading_col)
        bar_layout.addStretch(1)

        ad_today, bs_today = ktm_today_ad_and_bs()
        self.date_label = QLabel(f"BS {bs_today}  ·  AD {ad_today.isoformat()}")
        self.date_label.setObjectName("DateBadge")
        bar_layout.addWidget(self.date_label)

        self.profile_initial = QLabel("A")
        self.profile_initial.setObjectName("ProfileInitial")
        self.profile_initial.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.profile_initial.setFixedSize(36, 36)
        self.top_user_label = QLabel("Local workspace")
        self.top_user_label.setObjectName("TopUserName")
        bar_layout.addWidget(self.profile_initial)
        bar_layout.addWidget(self.top_user_label)
        right_layout.addWidget(workspace_bar)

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
        self._toast_opacity = QGraphicsOpacityEffect(self.toast_banner)
        self.toast_banner.setGraphicsEffect(self._toast_opacity)
        self._toast_animation = QPropertyAnimation(self._toast_opacity, b"opacity", self)
        self._toast_animation.setDuration(170)
        self._toast_animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        right_layout.addWidget(self.toast_banner)
        right_layout.addWidget(self.stack, 1)
        self._stack_opacity = QGraphicsOpacityEffect(self.stack)
        self.stack.setGraphicsEffect(self._stack_opacity)
        self._stack_fade = QPropertyAnimation(self._stack_opacity, b"opacity", self)
        self._stack_fade.setDuration(150)
        self._stack_fade.setEasingCurve(QEasingCurve.Type.OutCubic)

        root_layout.addWidget(self.sidebar)
        root_layout.addWidget(right_col, 1)
        self.setCentralWidget(root)

        self.connection_label = QLabel("Supabase: Offline / Local Mode")
        self.connection_label.setObjectName("ConnectionStatus")
        self.connection_label.setProperty("state", "offline")
        self.statusBar().addWidget(self.connection_label)

        self.apply_role_visibility("junior")
        self.switch_view("daily_tasks")

    def _make_placeholder_view(self, title: str) -> QWidget:
        frame = QFrame()
        frame.setProperty("card", True)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(24, 24, 24, 24)
        heading = QLabel(title)
        heading.setObjectName("ViewTitle")
        desc = QLabel("Connect to the firm's shared workspace to use this module.")
        desc.setObjectName("EmptyStateHint")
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
        previous = self.stack.currentIndex()
        self.nav_buttons[key].setChecked(True)
        next_index = self.view_indices[key]
        self.stack.setCurrentIndex(next_index)
        if previous != next_index:
            self._stack_fade.stop()
            self._stack_fade.setStartValue(0.72)
            self._stack_fade.setEndValue(1.0)
            self._stack_fade.start()
        current_view = self.stack.widget(next_index)
        refresh = getattr(current_view, "refresh", None)
        if callable(refresh):
            refresh()

    def apply_role_visibility(self, role: str, *, full_name: str = "") -> None:
        """Show/hide navigation tabs based on authenticated user role."""
        for item in NAV_ITEMS:
            btn = self.nav_buttons[item.key]
            visible = role in item.min_roles
            btn.setVisible(visible)
        for section, label in self.nav_sections.items():
            label.setVisible(any(
                item.section == section
                and self.nav_buttons[item.key].isVisibleTo(self.nav_content)
                for item in NAV_ITEMS
            ))
        if full_name:
            self.user_badge.setText(f"{full_name} ({role})")
            self.user_role_label.setText("Signed in")
            self.top_user_label.setText(full_name)
            initial = full_name.strip()[:1].upper() or "A"
            self.profile_initial.setText(initial)
            self.sign_out_btn.show()
        else:
            self.user_badge.setText(f"Role: {role}")
            self.user_role_label.setText("Local workspace")
            self.top_user_label.setText("Local workspace")
            self.profile_initial.setText("A")
            self.sign_out_btn.hide()

    def show_error(self, code: str, message: str) -> None:
        """Display a non-blocking error banner at the top of the workspace."""
        self.toast_label.setText(f"{code}: {message}")
        self._toast_animation.stop()
        self._toast_animation.setStartValue(0.0)
        self._toast_animation.setEndValue(1.0)
        self.toast_banner.show()
        self._toast_animation.start()

    def set_connection_status(self, text: str) -> None:
        """Update the bottom status bar connection text."""
        self.connection_label.setText(text)
        state = "online" if "Connected" in text or "Online" in text else "offline"
        self.connection_label.setProperty("state", state)
        self.connection_label.style().unpolish(self.connection_label)
        self.connection_label.style().polish(self.connection_label)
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
        drive_svc = DriveService()

        self.register_view("check_file", CheckFileView(ticket_svc, actor=actor))
        self.register_view("rules", RulesView(rule_svc, actor))
        self.register_view(
            "settings",
            SettingsView(self.settings, drive_service=drive_svc, actor=actor),
        )

        if gateway is None:
            for key in ("daily_tasks", "master_tasks", "activity", "tickets", "verify", "clients"):
                self.register_view(key, self._make_placeholder_view(self.nav_buttons[key].text()))
            for key in ("waivers", "reports"):
                self.register_view(key, self._make_placeholder_view(self.nav_buttons[key].text()))
            self.set_connection_status("Supabase: Offline / Local Gate Mode")
            self.apply_role_visibility(actor.role)
            self.switch_view("check_file")
            return

        approval_svc = ApprovalService(gateway, matrix_path=matrix_path)
        report_svc = ReportService(gateway)
        task_svc = TaskService(TaskRepository(gateway))
        activity_svc = ActivityService(ActivityRepository(gateway))
        client_svc = ClientService(ClientRepository(gateway))
        self.register_view("daily_tasks", DailyTasksView(task_svc, actor))
        self.register_view("master_tasks", MasterTasksView(task_svc, actor, client_svc))
        self.register_view("activity", ActivityView(activity_svc, actor))
        self.register_view(
            "tickets", TicketsView(ticket_svc, actor, client_svc, approval_svc)
        )
        self.register_view("verify", VerifyView())
        self.register_view("clients", ClientsView(client_svc, actor))
        self.register_view("waivers", WaiversView(approval_svc))
        self.register_view("reports", ReportsView(report_svc, actor))
        self.register_view(
            "check_file",
            CheckFileView(ticket_svc, client_service=client_svc, actor=actor),
        )
        self.set_connection_status(f"Supabase: Connected ({actor.email})")

        self.apply_role_visibility(actor.role, full_name=actor.full_name)
        self.switch_view("daily_tasks")
