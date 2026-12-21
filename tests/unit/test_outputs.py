"""Unit tests for file safety guards, O2-O6 output generators, and Gate services."""
from __future__ import annotations

import zipfile
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import ClientDTO, ClientServiceDTO, UserProfileDTO
from auditro.pipeline.outputs.annotate import generate_annotated_copy
from auditro.pipeline.safety import validate_file_safety
from auditro.rules.models import Finding
from auditro.services.client_service import ClientService
from auditro.services.rule_service import RuleService
from auditro.services.ticket_service import TicketService

ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = ROOT / "rules"
TEMPLATE_XLSX = ROOT / "templates_xlsx" / "bill_v1.xlsx"


def _client_dto() -> ClientDTO:
    return ClientDTO(
        id="c1",
        code="ABC",
        legal_name="ABC Trading Pvt. Ltd.",
        pan="601234567",
        vat_registered=True,
        pan_required_on_invoice=True,
        invoice_series=r"^INV-2083-\d{3}$",
        payment_terms_days=30,
        is_active=True,
    )


def test_safety_rejects_macros_bad_magic_and_empty(tmp_path: Path) -> None:
    xlsm = tmp_path / "macro.xlsm"
    xlsm.write_bytes(b"PK\x03\x04dummy")
    with pytest.raises(GateError, match=r"\.xlsm"):
        validate_file_safety(xlsm)

    fake_pdf = tmp_path / "fake.pdf"
    fake_pdf.write_bytes(b"NOTAPDF")
    with pytest.raises(GateError, match="magic bytes"):
        validate_file_safety(fake_pdf)

    empty = tmp_path / "empty.xlsx"
    empty.write_bytes(b"")
    with pytest.raises(GateError, match="empty"):
        validate_file_safety(empty)

    macro_zip = tmp_path / "sneaky.xlsx"
    with zipfile.ZipFile(macro_zip, "w") as zf:
        zf.writestr("xl/vbaProject.bin", b"evil")
    with pytest.raises(GateError, match=r"vbaProject\.bin"):
        validate_file_safety(macro_zip)


def test_ticket_service_check_and_export_outputs(tmp_path: Path) -> None:
    svc = TicketService(repo=None, rules_dir=RULES_DIR, production=False)
    services = [
        ClientServiceDTO(
            id="s1",
            client_id="c1",
            service_name="Monthly Accounting Retainer",
            default_rate="10000.00",
            vat_applicable=True,
        )
    ]
    res = svc.check_local_file(TEMPLATE_XLSX, client=_client_dto(), services=services)
    assert res.passed is True
    assert res.blockers == 0

    out_dir = tmp_path / "exports"
    outputs = svc.export_outputs(res, out_dir, ticket_no="GATE-2083-00001", approver_name="Sita")
    assert set(outputs.keys()) == {"O2", "O3", "O4", "O6"}
    for path in outputs.values():
        assert path.is_file()
        assert path.stat().st_size > 0

    # Also verify PDF annotation works using generated O2 PDF as input
    annotated_pdf = generate_annotated_copy(
        outputs["O2"],
        out_dir / "annotated.pdf",
        ticket_no="GATE-2083-00001",
        findings=[
            Finding(
                rule_id="BILL-019",
                severity="minor",
                message="Sample minor finding",
                wiki_ref="w",
            )
        ],
    )
    assert annotated_pdf.is_file()
    assert annotated_pdf.stat().st_size > 0


def test_client_and_rule_services_role_guards() -> None:
    junior = UserProfileDTO(
        id="u1",
        email="j@auditro.local",
        full_name="Junior Staff",
        role="junior",
        can_approve_rules=False,
    )
    senior = UserProfileDTO(
        id="u2",
        email="s@auditro.local",
        full_name="Senior Staff",
        role="senior",
        can_approve_rules=True,
    )

    c_svc = ClientService(repo=MagicMock())
    with pytest.raises(AccessDeniedError):
        c_svc.create_client(junior, code="XYZ", legal_name="XYZ Ltd", pan="600000001")
    with pytest.raises(AccessDeniedError):
        c_svc.upsert_service(
            junior,
            client_id="c1",
            service_name="Audit",
            default_rate=Decimal("1000.00"),
        )

    r_svc = RuleService(repo=None, rules_dir=RULES_DIR)
    sets = r_svc.list_rule_sets("bill")
    assert len(sets) == 1
    assert sets[0].gate == "bill"
    dry = r_svc.dry_run(TEMPLATE_XLSX, gate="bill", client=_client_dto())
    assert dry.passed is True

    with pytest.raises(AccessDeniedError):
        r_svc.approve_version(junior, gate="bill", version="1.0.0", effective_from_bs="2083-04-01")
    with pytest.raises(GateError, match="not configured"):
        r_svc.approve_version(senior, gate="bill", version="1.0.0", effective_from_bs="2083-04-01")
