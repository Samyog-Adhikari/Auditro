"""Shared pipeline orchestration for local batch bill checks."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from auditro.core.exceptions import GateError
from auditro.data.dtos import CheckFileResultDTO, ClientDTO, ClientServiceDTO
from auditro.services.ticket_service import TicketService

MAX_BATCH_FILES = 50


@dataclass(frozen=True)
class BatchFileResult:
    """One source file's result and any duplicate relationship within its batch."""

    file_path: Path
    result: CheckFileResultDTO | None = None
    error: str | None = None
    duplicate_of: Path | None = None
    duplicate_reason: str | None = None
    duplicate_paths: tuple[Path, ...] = ()
    duplicate_reasons: tuple[str, ...] = ()


class BatchCheckService:
    """Check each bill through the existing TicketService, isolating per-file failures."""

    def __init__(self, ticket_service: TicketService) -> None:
        self.ticket_service = ticket_service

    def check_files(
        self,
        paths: list[Path],
        *,
        client: ClientDTO,
        services: list[ClientServiceDTO] | None = None,
        on_progress: Callable[[int, int, str], None] | None = None,
    ) -> list[BatchFileResult]:
        """Run one deterministic check per file, then identify hash/invoice duplicates."""
        if len(paths) > MAX_BATCH_FILES:
            raise GateError(
                f"Batch checks are limited to {MAX_BATCH_FILES} files at a time.",
                code="BATCH_LIMIT_EXCEEDED",
            )
        history = self.ticket_service.load_history_context(client_id=client.id)
        results: list[BatchFileResult] = []
        total = len(paths)
        for index, path in enumerate(paths, start=1):
            try:
                result = self.ticket_service.check_local_file(
                    path,
                    client=client,
                    services=services,
                    gate="bill",
                    history=history,
                )
                results.append(BatchFileResult(file_path=path, result=result))
            except GateError as exc:
                results.append(
                    BatchFileResult(
                        file_path=path,
                        error=f"{exc.code}: {exc.message}",
                    )
                )
            except Exception:
                results.append(
                    BatchFileResult(
                        file_path=path,
                        error="CHECK_FAILED: This file could not be checked.",
                    )
                )
            if on_progress is not None:
                on_progress(index, total, path.name)
        return _mark_duplicates(results)


def _mark_duplicates(results: list[BatchFileResult]) -> list[BatchFileResult]:
    """Mark repeated source hashes and client invoice numbers within the batch."""
    first_by_hash: dict[str, int] = {}
    first_by_invoice: dict[tuple[str, str], int] = {}
    duplicate_targets: dict[int, tuple[int, str]] = {}
    duplicates_by_primary: dict[int, list[tuple[Path, str]]] = {}

    for index, row in enumerate(results):
        result = row.result
        if result is None:
            continue
        primary_index = first_by_hash.get(result.file_sha256)
        duplicate_reason = "same file hash" if primary_index is not None else ""
        invoice = (
            _invoice_number(result)
            if not result.unrouted and result.submission_data is not None
            else ""
        )
        if primary_index is None and invoice:
            key = (result.client_code.casefold(), invoice.casefold())
            primary_index = first_by_invoice.get(key)
            if primary_index is not None:
                duplicate_reason = "same client/invoice number"
        if primary_index is not None:
            duplicate_targets[index] = (primary_index, duplicate_reason)
            duplicates_by_primary.setdefault(primary_index, []).append(
                (row.file_path, duplicate_reason)
            )
            continue
        first_by_hash[result.file_sha256] = index
        if invoice:
            first_by_invoice[(result.client_code.casefold(), invoice.casefold())] = index

    return [
        BatchFileResult(
            file_path=row.file_path,
            result=row.result,
            error=row.error,
            duplicate_of=(
                results[duplicate_targets[index][0]].file_path
                if index in duplicate_targets
                else None
            ),
            duplicate_reason=(duplicate_targets[index][1] if index in duplicate_targets else None),
            duplicate_paths=tuple(
                path for path, _reason in duplicates_by_primary.get(index, [])
            ),
            duplicate_reasons=tuple(
                reason for _path, reason in duplicates_by_primary.get(index, [])
            ),
        )
        for index, row in enumerate(results)
    ]


def _invoice_number(result: CheckFileResultDTO) -> str:
    """Return a normalized extracted invoice number, if available."""
    submission = result.submission_data
    header = submission.get("header") if submission else None
    value = header.get("invoice_no") if isinstance(header, dict) else None
    return str(value).strip() if value else ""
