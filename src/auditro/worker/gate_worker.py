"""Headless Python worker for idempotent `#bill` Drive link intake."""

from __future__ import annotations

import argparse
import hashlib
import logging
import threading
import uuid
from pathlib import Path

import httpx
from supabase import Client

from auditro.core.exceptions import GateError
from auditro.data.dtos import ClaimedIntakeRequestDTO, DriveFileMetadataDTO
from auditro.data.repositories.ticket_repo import TicketRepository
from auditro.services.drive_service import SUPPORTED_BILL_MIME_EXTENSIONS, DriveService
from auditro.services.ticket_service import TicketService
from auditro.worker.config import GateWorkerSettings
from auditro.worker.google_auth import GoogleServiceAccountTokenProvider
from auditro.worker.intake_repository import WorkerIntakeRepository
from auditro.worker.supabase_client import create_worker_supabase_client

logger = logging.getLogger("auditro.gate_worker")


class _WorkerGateway:
    """Minimal gateway surface required by TicketRepository in the worker process."""

    def __init__(self, client: Client) -> None:
        self.client = client


class GateWorker:
    """Claims, authorizes, checks and records one Drive intake request at a time."""

    def __init__(
        self,
        *,
        settings: GateWorkerSettings,
        repository: WorkerIntakeRepository,
        drive_service: DriveService,
        token_provider: GoogleServiceAccountTokenProvider,
        ticket_service: TicketService,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.drive_service = drive_service
        self.token_provider = token_provider
        self.ticket_service = ticket_service
        self._active_temp_path: Path | None = None

    @classmethod
    def from_environment(cls) -> GateWorker:
        """Build the automation-PC worker from protected environment/file credentials."""
        settings = GateWorkerSettings()  # type: ignore[call-arg]  # populated from environment
        client = create_worker_supabase_client(settings)
        repository = WorkerIntakeRepository(client)
        ticket_repository = TicketRepository(_WorkerGateway(client))  # type: ignore[arg-type]
        ticket_service = TicketService(
            ticket_repository,
            rules_dir=settings.rules_dir,
            production=True,
        )
        return cls(
            settings=settings,
            repository=repository,
            drive_service=DriveService(),
            token_provider=GoogleServiceAccountTokenProvider(settings.google_service_account_file),
            ticket_service=ticket_service,
        )

    def run_once(self, *, request_id: str | None = None) -> bool:
        """Process one request if available, returning whether a row was claimed."""
        try:
            request = self.repository.claim_next(
                worker_id=self.settings.worker_id,
                lease_seconds=self.settings.lease_seconds,
                request_id=request_id,
            )
        except GateError as exc:
            logger.warning("Gate worker could not claim a request (%s)", exc.code)
            return False
        except Exception as exc:
            logger.warning("Gate worker could not claim a request (%s)", type(exc).__name__)
            return False
        if request is None:
            return False
        self._active_temp_path = None
        try:
            self._process_request(request)
            return True
        except GateError as exc:
            if self._is_retryable_code(exc.code):
                self._release_for_retry(request, exc.code)
            else:
                try:
                    self.repository.complete_failure(
                        request,
                        safe_error_code=self._safe_error_code(exc.code),
                        reply_text=self._safe_failure_reply(exc.code),
                    )
                except Exception as completion_error:
                    self._release_for_retry(request, "intake_complete_failed")
                    logger.warning(
                        "Drive intake request %s could not save failure (%s)",
                        request.id,
                        type(completion_error).__name__,
                    )
            logger.info("Drive intake request %s ended with %s", request.id, exc.code)
            return True
        except httpx.HTTPError:
            self._release_for_retry(request, "drive_network_error")
            logger.warning("Drive intake request %s will retry after a network error", request.id)
            return True
        except Exception as exc:
            self._release_for_retry(request, "worker_processing_error")
            logger.warning(
                "Drive intake request %s will retry after %s",
                request.id,
                type(exc).__name__,
            )
            return True
        finally:
            if self._active_temp_path is not None:
                self._active_temp_path.unlink(missing_ok=True)
                self._active_temp_path = None

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        """Poll Supabase until the supervisor sets the optional stop event."""
        stop = stop_event or threading.Event()
        while not stop.is_set():
            processed = self.run_once()
            if not processed:
                stop.wait(self.settings.poll_interval_seconds)

    def close(self) -> None:
        """Close the owned Google token provider HTTP client."""
        self.token_provider.close()

    def _process_request(self, request: ClaimedIntakeRequestDTO) -> None:
        authorization = self.repository.authorize_claim(request)
        if (
            not authorization.authorized
            or not authorization.actor_id
            or not authorization.client_id
        ):
            code = authorization.safe_error_code or "staff_or_client_not_authorized"
            self.repository.complete_failure(
                request,
                safe_error_code=self._safe_error_code(code),
                reply_text=self._safe_failure_reply(code),
            )
            return
        if request.channel == "app" and (
            request.actor_id != authorization.actor_id
            or request.client_id != authorization.client_id
        ):
            self.repository.complete_failure(
                request,
                safe_error_code="request_identity_changed",
                reply_text=self._safe_failure_reply("request_identity_changed"),
            )
            return

        actor = self.repository.get_actor(authorization.actor_id)
        client = self.repository.get_client(authorization.client_id)
        if client.code.upper() != request.client_code:
            self.repository.complete_failure(
                request,
                safe_error_code="client_code_mismatch",
                reply_text=self._safe_failure_reply("client_code_mismatch"),
            )
            return
        token = self.token_provider.get_access_token()
        source_metadata = self.drive_service.resolve_client_file(
            drive_link=f"https://drive.google.com/file/d/{request.drive_file_id}/view",
            client_folder_id=client.drive_folder_id,
            access_token=token,
            max_size_bytes=self.settings.max_file_size_bytes,
        )
        if source_metadata.id != request.drive_file_id:
            raise GateError("Drive file identity changed.", code="DRIVE_LINK_INVALID")
        self._verify_pinned_metadata(request, source_metadata)
        pinned = self.repository.pin_file_metadata(
            request_id=request.id,
            claim_token=request.claim_token,
            metadata={
                "drive_file_id": source_metadata.id,
                "revision_id": source_metadata.revision_id,
                "md5": source_metadata.md5_checksum,
                "modified_at": (
                    source_metadata.modified_time.isoformat()
                    if source_metadata.modified_time is not None
                    else None
                ),
                "filename": source_metadata.name,
                "mime_type": source_metadata.mime_type,
                "size_bytes": source_metadata.size_bytes,
            },
        )
        if not pinned.file_revision_id:
            raise GateError("Drive revision could not be pinned.", code="DRIVE_REVISION_INVALID")

        suffix = Path(source_metadata.name).suffix.casefold()
        supported_suffixes = {
            extension
            for extensions in SUPPORTED_BILL_MIME_EXTENSIONS.values()
            for extension in extensions
        }
        if suffix not in supported_suffixes:
            raise GateError(
                "The Drive bill file type is not supported.", code="DRIVE_UNSUPPORTED_FILE"
            )
        local_path = self.settings.temp_dir / f"{uuid.uuid4().hex}{suffix}"
        self._active_temp_path = local_path
        self.drive_service.download_file(
            access_token=token,
            file_id=request.drive_file_id,
            revision_id=pinned.file_revision_id,
            dest_path=local_path,
        )
        if (
            not local_path.is_file()
            or local_path.stat().st_size > self.settings.max_file_size_bytes
        ):
            raise GateError("The downloaded Drive file is invalid.", code="DRIVE_FILE_SIZE_INVALID")
        self._verify_download_hash(local_path, source_metadata.md5_checksum)

        history = self.repository.load_history_context(
            client_id=client.id,
            drive_file_id=request.drive_file_id,
        )
        check_result = self.ticket_service.check_local_file(
            local_path,
            client=client,
            services=self.repository.list_client_services(client.id),
            gate="bill",
            history=history,
        )
        needs_verification = any(
            finding.evidence_confidence < float(self.settings.verification_confidence_threshold)
            for finding in check_result.findings
        )
        saved = self.ticket_service.submit_intake_check(
            actor,
            request_id=request.id,
            claim_token=request.claim_token,
            result=check_result,
            needs_verification=needs_verification,
            source_path=local_path,
            client_id=client.id,
            drive_metadata=source_metadata,
        )
        logger.info(
            "Drive intake request %s saved ticket %s round %s",
            request.id,
            saved.ticket.ticket_no,
            saved.round_no,
        )

    def _verify_pinned_metadata(
        self,
        request: ClaimedIntakeRequestDTO,
        metadata: DriveFileMetadataDTO,
    ) -> None:
        """Reject any change between repeated worker attempts and the first metadata pin."""
        if request.file_revision_id and request.file_revision_id != metadata.revision_id:
            raise GateError("Drive source revision changed.", code="DRIVE_SOURCE_CHANGED")
        if request.file_md5 and request.file_md5 != metadata.md5_checksum:
            raise GateError("Drive source checksum changed.", code="DRIVE_SOURCE_CHANGED")
        if request.file_name and request.file_name != metadata.name:
            raise GateError("Drive source name changed.", code="DRIVE_SOURCE_CHANGED")
        if request.file_mime_type and request.file_mime_type != metadata.mime_type:
            raise GateError("Drive source type changed.", code="DRIVE_SOURCE_CHANGED")
        if request.file_size_bytes and request.file_size_bytes != metadata.size_bytes:
            raise GateError("Drive source size changed.", code="DRIVE_SOURCE_CHANGED")
        if request.file_modified_at and request.file_modified_at != metadata.modified_time:
            raise GateError("Drive source timestamp changed.", code="DRIVE_SOURCE_CHANGED")

    @staticmethod
    def _verify_download_hash(path: Path, expected_md5: str | None) -> None:
        """Compare downloaded bytes with the Drive revision checksum before parsing."""
        if not expected_md5:
            raise GateError("Drive did not return a file checksum.", code="DRIVE_CHECKSUM_MISSING")
        digest = hashlib.md5(usedforsecurity=False)
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest().casefold() != expected_md5.casefold():
            raise GateError(
                "Downloaded file checksum did not match.", code="DRIVE_CHECKSUM_MISMATCH"
            )

    def _release_for_retry(self, request: ClaimedIntakeRequestDTO, error_code: str) -> None:
        """Use a bounded exponential retry schedule without logging exception contents."""
        retry_after = min(3600, 15 * (2 ** max(0, request.attempt_count - 1)))
        try:
            self.repository.release_for_retry(
                request,
                retry_after_seconds=retry_after,
                safe_error_code=self._safe_error_code(error_code),
            )
        except Exception:
            logger.warning("Could not release Drive intake request %s for retry", request.id)

    @staticmethod
    def _safe_error_code(code: str) -> str:
        """Normalize an internal code before storing it in the request row."""
        normalized = "".join(
            char if char.isalnum() or char == "_" else "_" for char in code.lower()
        )
        if not normalized[:1].isalpha():
            normalized = f"worker_{normalized}"
        return normalized[:64] if len(normalized) >= 2 else "worker_failed"

    @staticmethod
    def _is_retryable_code(code: str) -> bool:
        return code in {
            "DRIVE_ERROR",
            "WORKER_GOOGLE_AUTH",
            "WORKER_DATA_LOOKUP_FAILED",
            "INTAKE_CLAIM_FAILED",
            "INTAKE_AUTH_FAILED",
            "INTAKE_COMPLETE_FAILED",
            "INTAKE_METADATA_PIN_FAILED",
            "INTAKE_SUBMIT_FAILED",
        }

    @staticmethod
    def _safe_failure_reply(code: str) -> str:
        messages = {
            "DRIVE_LINK_INVALID": (
                "The Google Drive link could not be validated. Please check the link and try again."
            ),
            "DRIVE_ACCESS_DENIED": "The Drive file is unavailable to the authorized account.",
            "DRIVE_DOWNLOAD_NOT_ALLOWED": (
                "The Drive file is unavailable to the authorized account."
            ),
            "DRIVE_FOLDER_NOT_CONFIGURED": (
                "The client's Drive folder is not configured. Please contact the firm."
            ),
            "DRIVE_WRONG_CLIENT": "The Drive file does not belong to the selected client folder.",
            "DRIVE_UNSUPPORTED_FILE": "The Drive file type is not supported for the bill check.",
            "DRIVE_SOURCE_CHANGED": (
                "The Drive file changed after the request. "
                "Please submit the current revision again."
            ),
            "DRIVE_REVISION_INVALID": (
                "The Drive file revision could not be pinned. Please submit the link again."
            ),
            "DRIVE_CHECKSUM_MISMATCH": (
                "The downloaded Drive file did not match its pinned revision."
            ),
            "DRIVE_CHECKSUM_MISSING": (
                "The Drive file could not be safely verified. Please contact the firm."
            ),
            "DRIVE_FILE_SIZE_INVALID": "The Drive file is empty or larger than the supported size.",
            "staff_not_active": "The sender is not an active Auditro staff member.",
            "sender_not_authorized": "The sender could not be authorized for Auditro intake.",
            "client_not_authorized": "The sender is not authorized for the requested client.",
            "client_not_available": "The requested client could not be verified.",
            "client_code_mismatch": "The requested client could not be verified.",
            "request_identity_changed": "The request identity could not be verified.",
        }
        return messages.get(
            code, "The request could not be processed safely. Please contact the firm."
        )


def build_worker() -> GateWorker:
    """Factory kept separate so unit tests can inject in-memory dependencies."""
    return GateWorker.from_environment()


def main(argv: list[str] | None = None) -> int:
    """Start the one-shot worker or run it under Windows Task Scheduler supervision."""
    parser = argparse.ArgumentParser(description="Auditro headless Drive Gate Worker")
    parser.add_argument("--once", action="store_true", help="Process at most one queued request")
    args = parser.parse_args(argv)
    worker = build_worker()
    try:
        if args.once:
            worker.run_once()
        else:
            worker.run_forever()
    finally:
        worker.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
