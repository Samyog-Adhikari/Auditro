"""Light, polished Qt design tokens and shared application styles."""
from __future__ import annotations

COLORS: dict[str, str] = {
    "bg": "#F5F8FC",
    "surface": "#FFFFFF",
    "surface_alt": "#F8FAFD",
    "surface_hover": "#F2F6FC",
    "border": "#E5EAF2",
    "border_strong": "#D7DFEA",
    "text": "#182235",
    "text_muted": "#718096",
    "text_soft": "#91A0B4",
    "primary": "#3869E8",
    "primary_hover": "#2C5BD4",
    "primary_soft": "#EDF3FF",
    "primary_border": "#C9D8FF",
    "blocker_bg": "#FFF0F0",
    "blocker_fg": "#BF3F4C",
    "major_bg": "#FFF3E9",
    "major_fg": "#B96424",
    "minor_bg": "#FFF9E8",
    "minor_fg": "#9A741B",
    "info_bg": "#EEF5FF",
    "info_fg": "#3267C8",
    "ok_bg": "#ECF8F1",
    "ok_fg": "#28815A",
}


def build_stylesheet() -> str:
    """Return the application-wide light stylesheet."""
    c = COLORS
    return f"""
    QMainWindow, QWidget#MainContent {{
        background-color: {c["bg"]};
        color: {c["text"]};
        font-family: "Segoe UI", "Inter", Arial, sans-serif;
        font-size: 13px;
    }}
    QDialog {{
        background-color: {c["surface"]};
        color: {c["text"]};
    }}
    QLabel {{
        color: {c["text"]};
    }}
    QFrame#Sidebar {{
        background-color: {c["surface"]};
        border-right: 1px solid {c["border"]};
    }}
    QLabel#BrandTitle {{
        color: {c["text"]};
        font-size: 17px;
        font-weight: 750;
    }}
    QLabel#BrandSubtitle, QLabel#WorkspaceHint, QLabel#NavSection {{
        color: {c["text_muted"]};
        font-size: 10px;
        font-weight: 650;
        letter-spacing: 0.7px;
    }}
    QScrollArea#NavScroll, QWidget#NavContent {{
        background: transparent;
        border: none;
    }}
    QLabel#NavSection {{
        color: {c["text_soft"]};
        padding: 10px 10px 4px 10px;
    }}
    QPushButton[nav="true"] {{
        text-align: left;
        padding: 5px 11px;
        min-height: 32px;
        border: 1px solid transparent;
        border-radius: 10px;
        color: #5F6E84;
        background-color: transparent;
        font-weight: 550;
    }}
    QPushButton[nav="true"]:hover {{
        color: {c["text"]};
        background-color: {c["surface_hover"]};
    }}
    QPushButton[nav="true"]:checked {{
        color: {c["primary"]};
        background-color: {c["primary_soft"]};
        border: 1px solid {c["primary_border"]};
        font-weight: 650;
    }}
    QFrame#SidebarProfile {{
        background: {c["surface_alt"]};
        border: 1px solid {c["border"]};
        border-radius: 12px;
    }}
    QLabel#SidebarUserName, QLabel#TopUserName {{
        color: {c["text"]};
        font-weight: 650;
    }}
    QLabel#SidebarUserRole {{
        color: {c["text_muted"]};
        font-size: 11px;
    }}
    QFrame#WorkspaceBar {{
        background: {c["surface"]};
        border: 1px solid {c["border"]};
        border-radius: 14px;
    }}
    QLabel#WorkspaceTitle {{
        color: {c["text"]};
        font-size: 15px;
        font-weight: 700;
    }}
    QLabel#WorkspaceHint {{
        color: {c["text_muted"]};
        font-size: 11px;
        font-weight: 450;
        letter-spacing: 0;
    }}
    QLabel#DateBadge {{
        color: #52637B;
        background: {c["surface_alt"]};
        border: 1px solid {c["border"]};
        border-radius: 9px;
        padding: 8px 11px;
        font-size: 11px;
        font-weight: 600;
    }}
    QLabel#ProfileInitial {{
        color: {c["primary"]};
        background: {c["primary_soft"]};
        border: 1px solid {c["primary_border"]};
        border-radius: 18px;
        font-weight: 700;
    }}
    QLabel#ViewTitle, QLabel[viewTitle="true"] {{
        color: {c["text"]};
        font-size: 21px;
        font-weight: 720;
        padding: 1px 0 3px 0;
    }}
    QFrame[card="true"], QLabel[card="true"] {{
        background-color: {c["surface"]};
        border: 1px solid {c["border"]};
        border-radius: 12px;
        padding: 12px 14px;
    }}
    QFrame#DropZone {{
        background: {c["surface"]};
        border: 1px dashed #B8C8E0;
        border-radius: 14px;
        color: {c["text_muted"]};
    }}
    QFrame#TaskMetricCard {{
        background: {c["surface"]};
        border: 1px solid {c["border"]};
        border-radius: 12px;
    }}
    QLabel#TaskMetricValue {{
        color: {c["text"]};
        font-size: 22px;
        font-weight: 720;
    }}
    QLabel#TaskMetricLabel {{
        color: {c["text_muted"]};
        font-size: 10px;
        font-weight: 650;
        letter-spacing: 0.35px;
    }}
    QLabel#EmptyStateTitle {{
        color: {c["text"]};
        font-size: 15px;
        font-weight: 650;
    }}
    QLabel#EmptyStateHint {{
        color: {c["text_muted"]};
        font-size: 12px;
    }}
    QPushButton {{
        background-color: {c["primary"]};
        color: #FFFFFF;
        border: 1px solid {c["primary"]};
        border-radius: 9px;
        padding: 8px 14px;
        min-height: 20px;
        font-weight: 620;
    }}
    QPushButton:hover {{
        background-color: {c["primary_hover"]};
        border-color: {c["primary_hover"]};
    }}
    QPushButton:pressed {{
        background-color: #244CB7;
        border-color: #244CB7;
    }}
    QPushButton:disabled {{
        background-color: #E8EDF4;
        color: #9AA7B8;
        border-color: #E8EDF4;
    }}
    QPushButton[secondary="true"] {{
        background-color: {c["surface"]};
        color: #52637B;
        border: 1px solid {c["border_strong"]};
    }}
    QPushButton[secondary="true"]:hover {{
        color: {c["primary"]};
        background-color: {c["primary_soft"]};
        border-color: {c["primary_border"]};
    }}
    QPushButton[secondary="true"]:checked {{
        color: {c["primary"]};
        background-color: {c["primary_soft"]};
        border-color: {c["primary_border"]};
        font-weight: 650;
    }}
    QPushButton[secondary="true"]:disabled {{
        color: #9AA7B8;
        background-color: #F4F6F9;
        border-color: #E8EDF4;
    }}
    QLineEdit, QComboBox, QTextEdit, QPlainTextEdit, QDateEdit, QSpinBox {{
        background-color: {c["surface"]};
        border: 1px solid {c["border_strong"]};
        border-radius: 8px;
        padding: 7px 9px;
        color: {c["text"]};
        selection-background-color: {c["primary_soft"]};
        selection-color: {c["text"]};
    }}
    QLineEdit:hover, QComboBox:hover, QTextEdit:hover, QDateEdit:hover {{
        border-color: #B9C7D9;
    }}
    QLineEdit:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus,
    QDateEdit:focus, QSpinBox:focus {{
        border: 1px solid {c["primary"]};
    }}
    QComboBox::drop-down, QDateEdit::drop-down {{
        width: 26px;
        border: none;
    }}
    QTableWidget, QTreeWidget {{
        background-color: {c["surface"]};
        border: 1px solid {c["border"]};
        border-radius: 12px;
        color: {c["text"]};
        gridline-color: transparent;
        alternate-background-color: #FAFBFE;
        selection-background-color: {c["primary_soft"]};
        selection-color: {c["text"]};
        outline: 0;
    }}
    QTableWidget::item, QTreeWidget::item {{
        color: {c["text"]};
        padding: 8px 6px;
        border-bottom: 1px solid #F0F3F8;
    }}
    QTableWidget::item:hover, QTreeWidget::item:hover {{
        background-color: #F7F9FD;
    }}
    QHeaderView::section {{
        background-color: {c["surface_alt"]};
        color: {c["text_muted"]};
        font-size: 10px;
        font-weight: 700;
        padding: 10px 9px;
        border: none;
        border-bottom: 1px solid {c["border"]};
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 9px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: #D4DCE8;
        min-height: 28px;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: #B9C5D5;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
        border: none;
        height: 0;
    }}
    QFrame#ToastBanner {{
        background-color: {c["blocker_bg"]};
        border: 1px solid #F4D0D3;
        border-left: 4px solid {c["blocker_fg"]};
        border-radius: 10px;
        padding: 8px 12px;
    }}
    QStatusBar {{
        background-color: transparent;
        border-top: 1px solid {c["border"]};
        color: {c["text_muted"]};
        font-size: 11px;
    }}
    QStatusBar QLabel {{
        color: {c["text_muted"]};
        padding: 4px 2px;
    }}
    QToolTip {{
        color: {c["text"]};
        background: {c["surface"]};
        border: 1px solid {c["border_strong"]};
        border-radius: 6px;
        padding: 5px 8px;
    }}
    """
