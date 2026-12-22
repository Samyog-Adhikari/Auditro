"""Asynchronous append-only comments for one Daily Task."""

from __future__ import annotations

from datetime import UTC
from html import escape
from zoneinfo import ZoneInfo

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from auditro.data.dtos import DailyTaskDTO, TaskCommentDTO, UserProfileDTO
from auditro.services.task_service import TaskService
from auditro.ui.workers import run_in_background


class TaskCommentsDialog(QDialog):
    """Display and append comments without blocking the desktop UI thread."""

    def __init__(
        self,
        task_service: TaskService,
        actor: UserProfileDTO,
        task: DailyTaskDTO,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.task_service = task_service
        self.actor = actor
        self.task = task
        self.setWindowTitle(f"Task comments · {task.task_code}")
        self.setMinimumSize(600, 500)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)

        title = QLabel("Task comments")
        title.setObjectName("ViewTitle")
        layout.addWidget(title)

        task_label = QLabel(f"{task.task_code} · {task.title}")
        task_label.setObjectName("WorkspaceHint")
        task_label.setWordWrap(True)
        layout.addWidget(task_label)

        self.comment_view = QTextBrowser()
        self.comment_view.setObjectName("TaskCommentHistory")
        self.comment_view.setOpenExternalLinks(False)
        self.comment_view.setPlaceholderText("No comments have been added to this task.")
        layout.addWidget(self.comment_view, 1)

        self.status_label = QLabel("Loading comments…")
        self.status_label.setObjectName("WorkspaceHint")
        layout.addWidget(self.status_label)

        self.comment_input = QPlainTextEdit()
        self.comment_input.setObjectName("TaskCommentInput")
        self.comment_input.setPlaceholderText("Add a clear task update for the team…")
        self.comment_input.setMaximumHeight(105)
        self.comment_input.textChanged.connect(self._update_counter)
        layout.addWidget(self.comment_input)
        self.counter_label = QLabel("2000 characters remaining")
        self.counter_label.setObjectName("WorkspaceHint")
        layout.addWidget(self.counter_label)
        self._update_counter()

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.close_btn = QPushButton("Close")
        self.close_btn.setProperty("secondary", True)
        self.close_btn.clicked.connect(self.reject)
        actions.addWidget(self.close_btn)
        self.post_btn = QPushButton("Post comment")
        self.post_btn.clicked.connect(self._post_comment)
        actions.addWidget(self.post_btn)
        layout.addLayout(actions)

        self._refresh_comments()

    def _refresh_comments(self) -> None:
        """Load RLS-scoped comments off the UI thread."""
        self.status_label.setText("Loading comments…")
        run_in_background(
            self.task_service.list_task_comments,
            self.actor,
            self.task,
            on_success=self._show_comments,
            on_error=self._show_error,
        )

    def _show_comments(self, comments: list[TaskCommentDTO]) -> None:
        """Render escaped user text and author metadata."""
        if not comments:
            self.comment_view.clear()
            self.status_label.setText("No comments yet.")
            return
        cards: list[str] = []
        ktm = ZoneInfo("Asia/Kathmandu")
        for comment in comments:
            created_at = comment.created_at
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=UTC)
            timestamp = created_at.astimezone(ktm).strftime("%d %b %Y · %H:%M KTM")
            body = escape(comment.body).replace("\n", "<br>")
            cards.append(
                "<section style='margin: 0 0 16px 0; padding: 12px; "
                "border: 1px solid #e3e9f2; border-radius: 8px;'>"
                f"<b>{escape(comment.author_name)}</b> "
                f"<span style='color:#718096'>· {escape(timestamp)}</span>"
                f"<p style='margin:8px 0 0 0'>{body}</p></section>"
            )
        self.comment_view.setHtml("".join(cards))
        self.status_label.setText(f"{len(comments)} comment(s) · Comments are append-only.")

    def _show_error(self, code: str, message: str) -> None:
        self.status_label.setText(f"Could not load comments ({code}).")
        QMessageBox.warning(self, "Task comments", message)

    def _update_counter(self) -> None:
        remaining = 2000 - len(self.comment_input.toPlainText().strip())
        self.post_btn.setEnabled(0 <= remaining < 2000)
        if remaining < 0:
            self.counter_label.setText(f"{-remaining} characters over the limit")
            self.counter_label.setStyleSheet("color: #BF3F4C")
        else:
            self.counter_label.setText(f"{remaining} characters remaining")
            self.counter_label.setStyleSheet("")
        self.post_btn.setToolTip(
            "Comment limit is 2000 characters." if remaining < 0 else ""
        )

    def _post_comment(self) -> None:
        body = self.comment_input.toPlainText().strip()
        if not body:
            QMessageBox.information(self, "Comment required", "Enter a comment before posting.")
            return
        self.post_btn.setDisabled(True)
        self.status_label.setText("Posting comment…")
        run_in_background(
            self.task_service.add_task_comment,
            self.actor,
            self.task,
            body,
            on_success=self._comment_added,
            on_error=self._post_failed,
        )

    def _comment_added(self, _comment: TaskCommentDTO) -> None:
        self.comment_input.clear()
        self.post_btn.setEnabled(False)
        self.status_label.setText("Comment added.")
        self._refresh_comments()

    def _post_failed(self, code: str, message: str) -> None:
        self.post_btn.setEnabled(True)
        self.status_label.setText(f"Could not post comment ({code}).")
        QMessageBox.warning(self, "Task comments", message)
