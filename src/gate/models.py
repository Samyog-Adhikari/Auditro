"""Central ORM model registry for Alembic metadata discovery."""
from __future__ import annotations

from gate.approvals.models import Approval
from gate.audit.models import AuditLog
from gate.auth.models import User
from gate.clients.models import Client, ClientService
from gate.drive.models import Document, DriveAccessLog, DriveSyncState
from gate.history.models import Counterparty, ExceptionWaiver, HistoryFact
from gate.mailio.models import MailMessage
from gate.ocr.models import ExtractedField, LayoutProfile, OcrPage
from gate.outputs.models import OutputArtifact
from gate.rules.db_models import RuleSetRecord
from gate.tickets.models import Attachment, Finding, Round, Submission, Ticket, TicketSequence

__all__ = [
    "Approval",
    "Attachment",
    "AuditLog",
    "Client",
    "ClientService",
    "Counterparty",
    "Document",
    "DriveAccessLog",
    "DriveSyncState",
    "ExceptionWaiver",
    "ExtractedField",
    "Finding",
    "HistoryFact",
    "LayoutProfile",
    "MailMessage",
    "OcrPage",
    "OutputArtifact",
    "Round",
    "RuleSetRecord",
    "Submission",
    "Ticket",
    "TicketSequence",
    "User",
]
