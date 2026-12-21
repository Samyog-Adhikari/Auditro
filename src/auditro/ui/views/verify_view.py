"""PySide6 split-pane OCR Verification Overlay with QGraphicsView bbox viewer."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


@dataclass(frozen=True)
class VerificationItem:
    """Single OCR-extracted field item displayed in VerifyView."""

    field: str
    label: str
    value_ocr: str
    value_final: str
    page_no: int = 1
    bbox: list[float] | None = None
    confidence: float = 1.0
    status: str = "unverified"


def confidence_color(confidence: float) -> QColor:
    """Return green (>=0.90), amber (0.70-0.90), or red (<0.70) bbox color."""
    if confidence >= 0.90:
        return QColor("#16A34A")
    if confidence >= 0.70:
        return QColor("#D97706")
    return QColor("#DC2626")


class VerifyView(QWidget):
    """Split-pane page viewer with color-coded bboxes and editable field table."""

    verifications_submitted = Signal(dict)
    layout_profile_saved = Signal(dict)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._items: list[VerificationItem] = []
        self._rect_items: dict[str, QGraphicsRectItem] = {}
        self.last_submitted_corrections: dict[str, tuple[str, str]] = {}
        self.last_saved_profile: dict[str, list[float]] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.scene = QGraphicsScene(self)
        self.graphics_view = QGraphicsView(self.scene)
        self.graphics_view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.graphics_view.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)

        top = QHBoxLayout()
        title = QLabel("OCR Verification Overlay")
        title.setObjectName("ViewTitle")
        top.addWidget(title)
        top.addStretch(1)

        self.zoom_in_btn = QPushButton("Zoom +")
        self.zoom_in_btn.setProperty("secondary", True)
        self.zoom_in_btn.clicked.connect(lambda: self.graphics_view.scale(1.2, 1.2))
        top.addWidget(self.zoom_in_btn)

        self.zoom_out_btn = QPushButton("Zoom -")
        self.zoom_out_btn.setProperty("secondary", True)
        self.zoom_out_btn.clicked.connect(lambda: self.graphics_view.scale(0.83, 0.83))
        top.addWidget(self.zoom_out_btn)

        self.save_profile_btn = QPushButton("Save as Layout Profile")
        self.save_profile_btn.setProperty("secondary", True)
        self.save_profile_btn.clicked.connect(self._save_profile)
        top.addWidget(self.save_profile_btn)

        self.submit_btn = QPushButton("Submit Verifications")
        self.submit_btn.clicked.connect(self._submit_edits)
        top.addWidget(self.submit_btn)
        layout.addLayout(top)

        splitter = QSplitter()
        splitter.addWidget(self.graphics_view)

        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(8, 0, 0, 0)
        self.info_label = QLabel(
            "Green >= 0.90 | Amber 0.70-0.90 | Red < 0.70. Click a row to focus its box."
        )
        self.info_label.setProperty("card", True)
        right_lay.addWidget(self.info_label)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Field", "OCR Value", "Conf", "Verified Value"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        right_lay.addWidget(self.table, 1)
        splitter.addWidget(right)
        splitter.setSizes([560, 440])
        layout.addWidget(splitter, 1)

    def load_page(
        self,
        items: list[VerificationItem],
        *,
        image_bytes: bytes | None = None,
    ) -> None:
        """Render page image, draw color-coded bounding boxes, and populate fields."""
        self._items = list(items)
        self._rect_items.clear()
        self.scene.clear()

        if image_bytes:
            pixmap = QPixmap()
            if pixmap.loadFromData(image_bytes):
                self.scene.addPixmap(pixmap)
                self.scene.setSceneRect(pixmap.rect().toRectF())
        else:
            self.scene.setSceneRect(0, 0, 800, 1000)

        self.table.setRowCount(len(items))
        for row, item in enumerate(items):
            field_cell = QTableWidgetItem(item.label)
            field_cell.setFlags(field_cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
            ocr_cell = QTableWidgetItem(item.value_ocr)
            ocr_cell.setFlags(ocr_cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
            conf_cell = QTableWidgetItem(f"{item.confidence:.2f}")
            conf_cell.setFlags(conf_cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
            final_cell = QTableWidgetItem(item.value_final)

            self.table.setItem(row, 0, field_cell)
            self.table.setItem(row, 1, ocr_cell)
            self.table.setItem(row, 2, conf_cell)
            self.table.setItem(row, 3, final_cell)

            if item.bbox and len(item.bbox) == 4:
                x1, y1, x2, y2 = item.bbox
                col = confidence_color(item.confidence)
                pen = QPen(col, 2.0)
                fill = QBrush(QColor(col.red(), col.green(), col.blue(), 40))
                rect = self.scene.addRect(x1, y1, max(1.0, x2 - x1), max(1.0, y2 - y1), pen, fill)
                self._rect_items[item.field] = rect

    def _on_row_selected(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        idx = rows[0].row()
        if not (0 <= idx < len(self._items)):
            return
        selected_field = self._items[idx].field
        for field, rect in self._rect_items.items():
            pen = rect.pen()
            pen.setWidthF(4.0 if field == selected_field else 2.0)
            rect.setPen(pen)
            if field == selected_field:
                self.graphics_view.centerOn(rect)

    def collect_corrections(self) -> dict[str, tuple[str, str]]:
        """Return `{field: (ocr_value, verified_value)}` from the edit table."""
        out: dict[str, tuple[str, str]] = {}
        for row, item in enumerate(self._items):
            cell = self.table.item(row, 3)
            final_val = cell.text().strip() if cell is not None else item.value_final
            out[item.field] = (item.value_ocr, final_val)
        return out

    def _submit_edits(self) -> None:
        corrections = self.collect_corrections()
        self.last_submitted_corrections = corrections
        self.info_label.setText(f"Submitted {len(corrections)} verified field(s).")
        self.verifications_submitted.emit(corrections)

    def _save_profile(self) -> None:
        boxes = {
            item.field: list(item.bbox)
            for item in self._items
            if item.bbox and len(item.bbox) == 4
        }
        self.last_saved_profile = boxes
        self.info_label.setText(f"Saved layout profile with {len(boxes)} region(s).")
        self.layout_profile_saved.emit(boxes)
