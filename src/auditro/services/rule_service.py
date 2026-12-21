"""Business orchestration for rule set listing, dry-run testing, and approval."""
from __future__ import annotations

from pathlib import Path

from auditro.core.exceptions import AccessDeniedError, GateError
from auditro.data.dtos import (
    CheckFileResultDTO,
    ClientDTO,
    RuleSetSummaryDTO,
    UserProfileDTO,
)
from auditro.data.repositories.rule_repo import RuleRepository
from auditro.rules.loader import load_ruleset
from auditro.services.ticket_service import TicketService


class RuleService:
    """Manages rule set inspection, dry-run evaluation, and version activation."""

    def __init__(self, repo: RuleRepository | None, *, rules_dir: Path) -> None:
        self.repo = repo
        self.rules_dir = rules_dir

    def list_rule_sets(self, gate: str | None = None) -> list[RuleSetSummaryDTO]:
        """List rule sets from Supabase or fallback to local YAML metadata."""
        if self.repo is not None:
            remote = self.repo.list_rule_sets(gate=gate)
            if remote:
                return remote
        local: list[RuleSetSummaryDTO] = []
        for gate_dir in sorted(self.rules_dir.iterdir()):
            if not gate_dir.is_dir() or gate_dir.name == "params":
                continue
            if gate and gate_dir.name != gate:
                continue
            if (gate_dir / "ruleset.yaml").is_file():
                rs = load_ruleset(self.rules_dir, gate_dir.name, production=False)
                local.append(
                    RuleSetSummaryDTO(
                        gate=rs.gate,
                        version=rs.version,
                        status=rs.status,
                        effective_from_bs=rs.effective_from_bs,
                        rule_count=len(rs.rules),
                    )
                )
        return local

    def dry_run(self, file_path: Path, *, gate: str, client: ClientDTO) -> CheckFileResultDTO:
        """Run a rule dry-run against a local file without persisting a ticket."""
        svc = TicketService(repo=None, rules_dir=self.rules_dir, production=False)
        return svc.check_local_file(file_path, client=client, gate=gate)

    def approve_version(
        self,
        actor: UserProfileDTO,
        *,
        gate: str,
        version: str,
        effective_from_bs: str,
    ) -> RuleSetSummaryDTO:
        """Approve and activate a rule set version (requires can_approve_rules or admin)."""
        if not (actor.can_approve_rules or actor.role == "admin"):
            raise AccessDeniedError("Rule Approver permission is required to activate rule sets.")
        if self.repo is None:
            raise GateError("Supabase repository is not configured.")
        return self.repo.approve_version(
            gate=gate,
            version=version,
            effective_from_bs=effective_from_bs,
            approved_by=actor.id,
        )
