"""PySide6 UI tests for M4 Gate views (CheckFile, Tickets, Clients, Rules)."""
from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

from pytestqt.qtbot import QtBot

from auditro.data.dtos import (
    CheckFileResultDTO,
    ClientDTO,
    ClientServiceDTO,
    DailyTaskDTO,
    DriveFileMetadataDTO,
    FindingDTO,
    RoundDTO,
    TicketApprovalStepDTO,
    TicketDetailDTO,
    TicketSourceDocumentDTO,
    TicketSummaryDTO,
    UserProfileDTO,
)
from auditro.services.client_service import ClientService
from auditro.services.drive_service import XLSX_MIME
from auditro.services.rule_service import RuleService
from auditro.services.ticket_service import TicketService
from auditro.ui.views.check_file_view import CheckFileView
from auditro.ui.views.clients_view import ClientsView
from auditro.ui.views.rules_view import RulesView
from auditro.ui.views.tickets_view import TicketsView

ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = ROOT / "rules"
TEMPLATE_XLSX = ROOT / "templates_xlsx" / "bill_v1.xlsx"


def _actor(role: str = "senior", can_approve: bool = True) -> UserProfileDTO:
    return UserProfileDTO(
        id="u-senior",
        email="senior@auditro.local",
        full_name="Sita Senior",
        role=role,  # type: ignore[arg-type]
        can_approve_rules=can_approve,
    )


def _client() -> ClientDTO:
    return ClientDTO(
        id="c1",
        code="ABC",
        legal_name="ABC Trading Pvt. Ltd.",
        pan="601234567",
        vat_registered=True,
        pan_required_on_invoice=True,
        invoice_series=r"^INV-2083-\d{3}$",
    )


def test_check_file_view_runs_check_and_exports_outputs(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    ticket_svc = TicketService(repo=None, rules_dir=RULES_DIR, production=False)
    view = CheckFileView(
        ticket_svc,
        actor=_actor(),
        initial_clients=[_client()],
    )
    qtbot.addWidget(view)

    view.run_check_for_path(TEMPLATE_XLSX)
    qtbot.waitUntil(lambda: view.export_btn.isEnabled(), timeout=5000)
    assert "PASSED" in view.summary_label.text()
    assert view.table.rowCount() == 0

    exported = view.export_outputs_to_dir(tmp_path)
    assert set(exported.keys()) == {"O2", "O3", "O4", "O6"}
    assert all(p.is_file() for p in exported.values())


def test_check_file_view_prepares_corrected_ticket_round(qtbot: QtBot) -> None:
    view = CheckFileView(
        TicketService(repo=MagicMock(), rules_dir=RULES_DIR),
        actor=_actor(),
        initial_clients=[_client()],
    )
    qtbot.addWidget(view)

    view.prepare_resubmission("ticket-1", "c1", "bill")

    assert view._resubmission_ticket_id == "ticket-1"
    assert view.client_combo.currentData().id == "c1"
    assert view.submit_btn.text() == "Submit New Round"
    assert not view.submit_btn.isEnabled()


def test_check_file_view_allows_persisting_ambiguous_file_for_routing(qtbot: QtBot) -> None:
    view = CheckFileView(
        TicketService(repo=MagicMock(), rules_dir=RULES_DIR),
        actor=_actor(),
        initial_clients=[_client()],
    )
    qtbot.addWidget(view)
    view._selected_path = TEMPLATE_XLSX

    view._apply_result(
        CheckFileResultDTO(
            file_path=str(TEMPLATE_XLSX),
            file_sha256="a" * 64,
            gate="bill",
            client_code="ABC",
            rule_set_version="1.0.0",
            passed=False,
            blockers=0,
            majors=1,
            minors=0,
            infos=0,
            unrouted=True,
        )
    )

    assert view.summary_label.text().startswith("UNROUTED")
    assert view.submit_btn.text() == "Submit for Routing"
    assert view.submit_btn.isEnabled()


def test_check_file_view_keeps_daily_task_context_and_links_submission(qtbot: QtBot) -> None:
    service = TicketService(repo=MagicMock(), rules_dir=RULES_DIR)
    service.submit_local_check = MagicMock()  # type: ignore[method-assign]
    view = CheckFileView(service, actor=_actor(), initial_clients=[_client()])
    qtbot.addWidget(view)
    task = DailyTaskDTO(
        id="task-1",
        task_code="DT-0042",
        task_date_ad=date(2026, 12, 22),
        task_date_bs="2083-09-07",
        title="Review ABC bill",
        client_id="c1",
        client_code="ABC",
        gate="bill",
        status="InProgress",
        assigned_to="u-senior",
        ticket_id="ticket-existing",
    )
    view.prepare_daily_task(task)
    view._last_result = CheckFileResultDTO(
        file_path=str(TEMPLATE_XLSX),
        file_sha256="a" * 64,
        gate="bill",
        client_code="ABC",
        rule_set_version="1.0.0",
        passed=True,
        blockers=0,
        majors=0,
        minors=0,
        infos=0,
    )

    view._submit_ticket()
    qtbot.waitUntil(lambda: service.submit_local_check.called, timeout=3000)

    kwargs = service.submit_local_check.call_args.kwargs
    assert kwargs["daily_task_id"] == "task-1"
    assert kwargs["ticket_id"] == "ticket-existing"


def test_daily_task_checker_context_selects_task_client_and_gate(qtbot: QtBot) -> None:
    view = CheckFileView(
        TicketService(repo=MagicMock(), rules_dir=RULES_DIR),
        actor=_actor(),
        initial_clients=[_client()],
    )
    qtbot.addWidget(view)
    task = DailyTaskDTO(
        id="task-1",
        task_code="DT-0042",
        task_date_ad=date(2026, 12, 22),
        task_date_bs="2083-09-07",
        title="Review ABC bill",
        client_id="c1",
        client_code="ABC",
        gate="bill",
        status="InProgress",
        assigned_to="u-senior",
    )

    view.prepare_daily_task(task)

    assert view.client_combo.currentData().id == "c1"
    assert view.gate_combo.currentText() == "bill"
    assert view._daily_task_id == "task-1"
    assert view.submit_btn.text() == "Submit Task Check"


def test_check_file_view_checks_drive_link_and_cleans_temp_source(qtbot: QtBot) -> None:
    class _DriveService:
        def resolve_client_file(self, **_kwargs: object) -> DriveFileMetadataDTO:
            return DriveFileMetadataDTO(
                id="drive-file-1",
                name="invoice.xlsx",
                mime_type=XLSX_MIME,
                revision_id="rev-4",
                md5_checksum="digest",
                can_download=True,
            )

        def download_resolved_file(
            self,
            _metadata: DriveFileMetadataDTO,
            *,
            dest_path: Path,
            **_kwargs: object,
        ) -> Path:
            shutil.copyfile(TEMPLATE_XLSX, dest_path)
            return dest_path

    client = ClientDTO(
        id="c1",
        code="ABC",
        legal_name="ABC Trading Pvt. Ltd.",
        pan="601234567",
        vat_registered=True,
        pan_required_on_invoice=True,
        invoice_series=r"^INV-2083-\d{3}$",
        drive_folder_id="folder-abc",
    )
    view = CheckFileView(
        TicketService(repo=None, rules_dir=RULES_DIR),
        actor=_actor(),
        initial_clients=[client],
        drive_service=_DriveService(),  # type: ignore[arg-type]
    )
    qtbot.addWidget(view)
    view.drive_link_input.setText("https://drive.google.com/file/d/drive-file-1/view")
    view.drive_check_btn.click()
    qtbot.waitUntil(lambda: view.export_btn.isEnabled(), timeout=10000)

    assert "Drive revision: rev-4" in view.summary_label.text()
    assert view._drive_result is not None
    drive_source = view._drive_result.source_path
    assert drive_source.is_file()
    assert not view.submit_btn.isEnabled()

    view.run_check_for_path(drive_source)
    qtbot.waitUntil(lambda: "PASSED" in view.summary_label.text(), timeout=10000)
    assert drive_source.is_file()
    assert not view.submit_btn.isEnabled()

    view.set_selected_file(TEMPLATE_XLSX)
    assert not drive_source.exists()


def test_check_file_uploads_outputs_to_private_gate_output(qtbot: QtBot, tmp_path: Path) -> None:
    client = _client().model_copy(update={"drive_folder_id": "folder-abc"})

    class _Drive:
        def __init__(self) -> None:
            self.uploaded: list[tuple[str, str]] = []

        def is_linked(self, _email: str) -> bool:
            return True

        def get_or_create_gate_output_folder(self, **kwargs: object) -> str:
            assert kwargs["parent_folder_id"] == "folder-abc"
            return "gate-output-folder"

        def upload_output(self, **kwargs: object) -> str:
            path = kwargs["local_path"]
            folder_id = kwargs["folder_id"]
            assert isinstance(path, Path) and path.is_file()
            assert folder_id == "gate-output-folder"
            drive_file_id = f"drive-output-{len(self.uploaded) + 1}"
            self.uploaded.append((path.name, drive_file_id))
            return drive_file_id

    drive = _Drive()
    service = TicketService(repo=MagicMock(), rules_dir=RULES_DIR)
    view = CheckFileView(
        service,
        actor=_actor(),
        initial_clients=[client],
        drive_service=drive,  # type: ignore[arg-type]
    )
    qtbot.addWidget(view)
    view._last_result = CheckFileResultDTO(
        file_path=str(TEMPLATE_XLSX),
        file_sha256="a" * 64,
        gate="bill",
        client_code="ABC",
        rule_set_version="1.0.0",
        passed=True,
        blockers=0,
        majors=0,
        minors=0,
        infos=0,
    )

    exported = view.export_outputs_to_dir(tmp_path)
    assert view.upload_outputs_btn.isEnabled()
    view.upload_outputs_btn.click()

    qtbot.waitUntil(
        lambda: "Uploaded" in view.summary_label.text()
        or "upload failed" in view.summary_label.text().casefold(),
        timeout=5000,
    )
    expected_labels = ", ".join(sorted(exported))
    assert view.summary_label.text().startswith(f"Uploaded {expected_labels}"), (
        view.summary_label.text()
    )
    assert {name for name, _drive_id in drive.uploaded} == {
        path.name for path in exported.values()
    }
    assert len(view._uploaded_output_ids) == len(exported)
    assert not view.upload_outputs_btn.isEnabled()


def test_changing_client_clears_exported_drive_outputs(qtbot: QtBot, tmp_path: Path) -> None:
    clients = [
        _client().model_copy(update={"drive_folder_id": "folder-abc"}),
        ClientDTO(
            id="c2",
            code="XYZ",
            legal_name="XYZ Trading",
            pan="502345678",
            drive_folder_id="folder-xyz",
        ),
    ]

    class _Drive:
        def is_linked(self, _email: str) -> bool:
            return True

    view = CheckFileView(
        TicketService(repo=MagicMock(), rules_dir=RULES_DIR),
        actor=_actor(),
        initial_clients=clients,
        drive_service=_Drive(),  # type: ignore[arg-type]
    )
    qtbot.addWidget(view)
    view._last_result = CheckFileResultDTO(
        file_path=str(TEMPLATE_XLSX),
        file_sha256="a" * 64,
        gate="bill",
        client_code="ABC",
        rule_set_version="1.0.0",
        passed=True,
        blockers=0,
        majors=0,
        minors=0,
        infos=0,
    )
    view.export_outputs_to_dir(tmp_path)
    assert view.upload_outputs_btn.isEnabled()

    view.client_combo.setCurrentIndex(1)

    assert not view.upload_outputs_btn.isEnabled()
    assert not view._last_exported_outputs


def test_watch_folder_selects_one_stable_scan_and_ignores_hash_duplicate(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    watch_folder = tmp_path / "scanner"
    watch_folder.mkdir()
    view = CheckFileView(
        TicketService(repo=None, rules_dir=RULES_DIR),
        actor=_actor(),
        initial_clients=[_client()],
    )
    qtbot.addWidget(view)
    view.set_watch_folder(str(watch_folder))
    first_scan = watch_folder / "scan-a.xlsx"
    duplicate_scan = watch_folder / "scan-b.xlsx"
    shutil.copyfile(TEMPLATE_XLSX, first_scan)
    shutil.copyfile(TEMPLATE_XLSX, duplicate_scan)

    view._scan_watch_folder()

    qtbot.waitUntil(lambda: not view._watch_worker_running, timeout=5000)
    assert view._selected_path in {first_scan, duplicate_scan}
    assert len(view._watch_seen_hashes) == 1
    assert len(view._watch_seen_paths) == 2
    assert not view._watch_queue
    assert not view.submit_btn.isEnabled()


def test_tickets_view_loads_queue_and_detail(qtbot: QtBot) -> None:
    repo = MagicMock()
    ticket = TicketSummaryDTO(
        id="t1",
        ticket_no="GATE-2083-00001",
        client_id="c1",
        client_code="ABC",
        gate="bill",
        status="ReadyForApproval",
        current_round=1,
        submitted_by="u-junior",
        submitted_by_name="Ram Junior",
    )
    repo.list_tickets.return_value = [ticket]
    repo.get_ticket_detail.return_value = TicketDetailDTO(
        ticket=ticket,
        rounds=[RoundDTO(id="r1", ticket_id="t1", round_no=1, passed=True)],
        findings=[
            FindingDTO(
                rule_id="BILL-019",
                severity="minor",
                message="Minor note",
                status_vs_previous="new",
            )
        ],
        approvals=[
            TicketApprovalStepDTO(step_no=1, required_role="senior", status="pending")
        ],
    )
    svc = TicketService(repo=repo, rules_dir=RULES_DIR)
    view = TicketsView(svc, _actor("senior"))
    qtbot.addWidget(view)

    view.refresh()
    qtbot.waitUntil(lambda: view.queue_table.rowCount() == 1, timeout=5000)
    assert view.queue_table.item(0, 0).text() == "GATE-2083-00001"  # type: ignore[union-attr]

    view.queue_table.selectRow(0)
    qtbot.waitUntil(lambda: view.findings_table.rowCount() == 1, timeout=5000)
    assert view.approve_btn.isEnabled()


def test_ticket_review_warns_when_drive_source_revision_changed(qtbot: QtBot) -> None:
    client = _client().model_copy(update={"drive_folder_id": "folder-abc"})
    ticket = TicketSummaryDTO(
        id="t-drive",
        ticket_no="GATE-2083-00004",
        client_id=client.id,
        client_code=client.code,
        gate="bill",
        status="ReadyForApproval",
        current_round=2,
        submitted_by="u-junior",
        submitted_by_name="Ram Junior",
    )
    source = TicketSourceDocumentDTO(
        id="doc-1",
        round_id="round-2",
        filename="invoice.xlsx",
        mime=XLSX_MIME,
        size_bytes=100,
        sha256="a" * 64,
        storage_path="hidden",
        drive_file_id="drive-file-1",
        drive_revision_id="revision-old",
        drive_md5="old-md5",
    )
    repo = MagicMock()
    repo.get_ticket_detail.return_value = TicketDetailDTO(
        ticket=ticket,
        source_document=source,
    )

    class _Drive:
        def is_linked(self, _email: str) -> bool:
            return True

        def resolve_client_file(self, **_kwargs: object) -> DriveFileMetadataDTO:
            return DriveFileMetadataDTO(
                id="drive-file-1",
                name="invoice.xlsx",
                mime_type=XLSX_MIME,
                revision_id="revision-new",
                md5_checksum="new-md5",
                size_bytes=100,
                can_download=True,
            )

    client_repo = MagicMock()
    client_repo.list_clients.return_value = [client]
    service = TicketService(repo=repo, rules_dir=RULES_DIR)
    view = TicketsView(
        service,
        _actor(),
        client_service=ClientService(client_repo),
        drive_service=_Drive(),  # type: ignore[arg-type]
    )
    qtbot.addWidget(view)
    view._populate_queue([ticket])
    view.queue_table.selectRow(0)
    qtbot.waitUntil(lambda: view.drive_revision_btn.isEnabled(), timeout=3000)

    view.drive_revision_btn.click()

    qtbot.waitUntil(lambda: "Warning: Drive source changed" in view.drive_revision_label.text())
    assert "revision-old" in view.drive_revision_label.text()
    assert "revision-new" in view.drive_revision_label.text()
    repo.log_drive_access_event.assert_called_once_with(
        file_id="drive-file-1",
        action="revision_check",
        result="changed",
        client_id="c1",
        ticket_id="t-drive",
    )


def test_clients_view_loads_clients_and_services(qtbot: QtBot) -> None:
    repo = MagicMock()
    repo.list_clients.return_value = [_client()]
    repo.list_services.return_value = [
        ClientServiceDTO(
            id="s1",
            client_id="c1",
            service_name="Monthly Accounting Retainer",
            default_rate="10000.00",
        )
    ]
    c_svc = ClientService(repo)
    view = ClientsView(c_svc, _actor("senior"))
    qtbot.addWidget(view)

    view.refresh()
    qtbot.waitUntil(lambda: view.clients_table.rowCount() == 1, timeout=5000)
    view.clients_table.selectRow(0)
    qtbot.waitUntil(lambda: view.services_table.rowCount() == 1, timeout=5000)
    assert view.services_table.item(0, 0).text() == "Monthly Accounting Retainer"  # type: ignore[union-attr]


def test_rules_view_lists_rulesets_and_runs_dry_run(qtbot: QtBot) -> None:
    r_svc = RuleService(repo=None, rules_dir=RULES_DIR)
    view = RulesView(r_svc, _actor("junior", can_approve=False))
    qtbot.addWidget(view)

    qtbot.waitUntil(lambda: view.table.rowCount() >= 2, timeout=5000)
    assert view.approve_btn.isHidden()

    view.run_dry_run(TEMPLATE_XLSX, _client())
    qtbot.waitUntil(lambda: "Dry Run PASSED" in view.status_label.text(), timeout=5000)
