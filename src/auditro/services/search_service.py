"""Validated global search orchestration; query values are never logged."""
from __future__ import annotations

from auditro.core.exceptions import GateError
from auditro.data.dtos import SearchResultDTO
from auditro.data.repositories.search_repo import SearchRepository


class SearchService:
    """Search authorized records through the authenticated repository only."""

    def __init__(self, repo: SearchRepository) -> None:
        self.repo = repo

    def search(self, query: str, *, limit: int = 30) -> list[SearchResultDTO]:
        clean_query = query.strip()
        if len(clean_query) < 2:
            return []
        if len(clean_query) > 64 or any(ord(char) < 32 for char in clean_query):
            raise GateError("Search text must be 2-64 printable characters.", code="SEARCH_INVALID")
        if not 1 <= limit <= 50:
            raise GateError(
                "Search result limit must be from 1 to 50.", code="SEARCH_LIMIT_INVALID"
            )
        return self.repo.search(clean_query, limit=limit)
