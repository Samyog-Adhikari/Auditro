"""Background QRunnable worker bridge keeping PySide6 GUI responsive."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from auditro.core.exceptions import GateError

_ACTIVE_WORKERS: set[TaskWorker] = set()


class WorkerSignals(QObject):
    """Qt signals emitted by TaskWorker upon completion or failure."""

    finished = Signal(object)
    error = Signal(str, str)


class TaskWorker(QRunnable):
    """Executes a callable in QThreadPool and forwards result or structured error."""

    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.signals = WorkerSignals()

    def run(self) -> None:
        """Execute target callable and emit finished or error signal."""
        try:
            result = self.fn(*self.args, **self.kwargs)
        except GateError as exc:
            self.signals.error.emit(exc.code, exc.message)
        except Exception as exc:
            self.signals.error.emit("UNEXPECTED_ERROR", str(exc) or type(exc).__name__)
        else:
            self.signals.finished.emit(result)


def run_in_background(
    fn: Callable[..., Any],
    *args: Any,
    on_success: Callable[[Any], None] | None = None,
    on_error: Callable[[str, str], None] | None = None,
    **kwargs: Any,
) -> TaskWorker:
    """Schedule a callable on the global Qt thread pool."""
    worker = TaskWorker(fn, *args, **kwargs)
    _ACTIVE_WORKERS.add(worker)

    def _cleanup(*_args: object) -> None:
        _ACTIVE_WORKERS.discard(worker)

    if on_success is not None:
        worker.signals.finished.connect(on_success)
    if on_error is not None:
        worker.signals.error.connect(on_error)
    worker.signals.finished.connect(_cleanup)
    worker.signals.error.connect(_cleanup)

    QThreadPool.globalInstance().start(worker)
    return worker
