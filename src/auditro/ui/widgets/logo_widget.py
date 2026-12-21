"""Reusable brand logo widget supporting custom PNG/SVG in assets/."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


def resolve_logo_path(assets_dir: Path) -> Path | None:
    """Return assets/logo.png or assets/logo.svg if present."""
    for name in ("logo.png", "logo.svg"):
        candidate = assets_dir / name
        if candidate.is_file():
            return candidate
    return None


class BrandLogoWidget(QWidget):
    """Displays the firm/app logo with a clean fallback badge when no file exists."""

    def __init__(self, assets_dir: Path, size: int = 40, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        logo_path = resolve_logo_path(assets_dir)
        if logo_path is not None and logo_path.suffix.lower() == ".svg":
            svg = QSvgWidget(str(logo_path), self)
            svg.setFixedSize(size, size)
            layout.addWidget(svg)
        elif logo_path is not None:
            label = QLabel(self)
            pix = QPixmap(str(logo_path)).scaled(
                size,
                size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            label.setPixmap(pix)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(label)
        else:
            fallback = QLabel("A", self)
            fallback.setAlignment(Qt.AlignmentFlag.AlignCenter)
            fallback.setStyleSheet(
                "background:#1E3A8A; color:#FFFFFF; font-weight:700; "
                f"font-size:{max(size // 2, 12)}px; border-radius:{size // 4}px;"
            )
            layout.addWidget(fallback)
