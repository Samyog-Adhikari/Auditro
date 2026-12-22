"""Global search validation and result routing tests."""
from __future__ import annotations

import pytest

from auditro.core.exceptions import GateError
from auditro.data.dtos import SearchResultDTO
from auditro.services.search_service import SearchService


class _FakeRepository:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def search(self, query: str, *, limit: int = 10) -> list[SearchResultDTO]:
        self.queries.append(query)
        assert limit <= 50
        return [
            SearchResultDTO(
                kind="ticket",
                title="GATE-2083-00001",
                subtitle="Gate #bill · Client ABC",
                target_view="tickets",
                target_id="ticket-1",
            )
        ]


def test_search_service_trims_text_and_returns_typed_destination() -> None:
    repo = _FakeRepository()
    result = SearchService(repo).search("  GATE-2083  ")  # type: ignore[arg-type]
    assert repo.queries == ["GATE-2083"]
    assert result[0].target_view == "tickets"
    assert result[0].target_id == "ticket-1"


def test_search_service_rejects_control_characters_and_invalid_limits() -> None:
    service = SearchService(_FakeRepository())  # type: ignore[arg-type]
    with pytest.raises(GateError) as exc_info:
        service.search("ABC\n123")
    assert exc_info.value.code == "SEARCH_INVALID"
    with pytest.raises(GateError) as exc_info:
        service.search("ABC", limit=51)
    assert exc_info.value.code == "SEARCH_LIMIT_INVALID"

\n