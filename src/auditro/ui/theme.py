"""Clean, modern light-mode Qt stylesheet and design tokens for Auditro."""
from __future__ import annotations

COLORS: dict[str, str] = {
    "bg": "#F8FAFC",
    "surface": "#FFFFFF",
    "surface_alt": "#F1F5F9",
    "sidebar_bg": "#0F172A",
    "sidebar_text": "#E2E8F0",
    "sidebar_muted": "#94A3B8",
    "sidebar_active": "#1E3A8A",
    "border": "#E2E8F0",
    "text": "#0F172A",
    "text_muted": "#64748B",
    "primary": "#1D4ED8",
    "primary_hover": "#1E40AF",
    "blocker_bg": "#FEE2E2",
    "blocker_fg": "#B91C1C",
    "major_bg": "#FFEDD5",
    "major_fg": "#C2410C",
    "minor_bg": "#FEF9C3",
    "minor_fg": "#A16207",
    "info_bg": "#DBEAFE",
    "info_fg": "#1D4ED8",
    "ok_bg": "#DCFCE7",
    "ok_fg": "#15803D",
}


def build_stylesheet() -> str:
    """Return the application-wide QSS stylesheet."""
    c = COLORS
    return f"""
    QMainWindow, QWidget#MainContent {{
        background-color: {c["bg"]};
        color: {c["text"]};
        font-family: "Segoe UI", Arial, sans-serif;
        font-size: 13px;
    }}
    QFrame#Sidebar {{
        background-color: {c["sidebar_bg"]};
        border-right: 1px solid #1E293B;
        min-width: 224px;
        max-width: 224px;
    }}
    QLabel#BrandTitle {{
        color: #FFFFFF;
        font-size: 16px;
        font-weight: 700;
    }}
    QLabel#BrandSubtitle {{
        color: {c["sidebar_muted"]};
        font-size: 11px;
    }}
    QPushButton[nav="true"] {{
        text-align: left;
        padding: 10px 14px;
        border: none;
        border-radius: 6px;
        color: {c["sidebar_text"]};
        background-color: transparent;
        font-weight: 500;
    }}
    QPushButton[nav="true"]:hover {{
        background-color: #1E293B;
    }}
    QPushButton[nav="true"]:checked {{
        background-color: {c["sidebar_active"]};
        color: #FFFFFF;
        font-weight: 600;
    }}
    QFrame[card="true"] {{
        background-color: {c["surface"]};
        border: 1px solid {c["border"]};
        border-radius: 10px;
    }}
    QPushButton {{
        background-color: {c["primary"]};
        color: #FFFFFF;
        border: none;
        border-radius: 6px;
        padding: 7px 14px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        background-color: {c["primary_hover"]};
    }}
    QPushButton:disabled {{
        background-color: #CBD5E1;
        color: #64748B;
    }}
    QPushButton[secondary="true"] {{
        background-color: {c["surface"]};
        color: {c["text"]};
        border: 1px solid {c["border"]};
    }}
    QPushButton[secondary="true"]:hover {{
        background-color: {c["surface_alt"]};
    }}
    QLineEdit, QComboBox, QTextEdit, QPlainTextEdit, QDateEdit, QSpinBox {{
        background-color: {c["surface"]};
        border: 1px solid {c["border"]};
        border-radius: 6px;
        padding: 6px 8px;
        color: {c["text"]};
    }}
    QLineEdit:focus, QComboBox:focus, QTextEdit:focus {{
        border: 1px solid {c["primary"]};
    }}
    QTableWidget, QTreeWidget {{
        background-color: {c["surface"]};
        border: 1px solid {c["border"]};
        border-radius: 8px;
        gridline-color: {c["surface_alt"]};
        selection-background-color: #EFF6FF;
        selection-color: {c["text"]};
    }}
    QHeaderView::section {{
        background-color: {c["surface_alt"]};
        color: {c["text_muted"]};
        font-weight: 600;
        padding: 6px 8px;
        border: none;
        border-bottom: 1px solid {c["border"]};
    }}
    QFrame#ToastBanner {{
        background-color: {c["blocker_bg"]};
        border-left: 4px solid {c["blocker_fg"]};
        border-radius: 6px;
        padding: 8px 12px;
    }}
    QStatusBar {{
        background-color: {c["surface"]};
        border-top: 1px solid {c["border"]};
        color: {c["text_muted"]};
    }}
    """
