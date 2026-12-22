"""Command palette keyboard and typed result behavior."""
from __future__ import annotations

from pytestqt.qtbot import QtBot

from auditro.data.dtos import SearchResultDTO
from auditro.ui.views.global_search_dialog import GlobalSearchDialog


def test_global_search_dialog_debounces_and_exposes_selected_result(qtbot: QtBot) -> None:
    class _Service:
        def __init__(self) -> None:
            self.queries: list[str] = []

        def search(self, query: str, *, limit: int = 30) -> list[SearchResultDTO]:
            self.queries.append(query)
            assert limit == 30
            return [
                SearchResultDTO(
                    kind="PAN",
                    title="ABC Trading Pvt. Ltd.",
                    subtitle="Client ABC — PAN match",
                    target_view="clients",
                    target_id="client-1",
                )
            ]

    service = _Service()
    dialog = GlobalSearchDialog(service)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    dialog.query_input.setText("601234567")
    qtbot.waitUntil(lambda: dialog.results_list.count() == 1, timeout=3000)
    assert service.queries == ["601234567"]
    assert dialog.selected_result is not None
    assert dialog.selected_result.kind == "PAN"
    assert dialog.open_button.isEnabled()
    assert "601234567" not in dialog.status_label.text()
