"""Reusable Qt thread-pool runner for blocking application workflows."""

from __future__ import annotations

from collections.abc import Callable
import threading

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot


ProgressReporter = Callable[[object], None]
CancelRequested = Callable[[], bool]
BackgroundTask = Callable[[ProgressReporter, CancelRequested], object]


class _JobSignals(QObject):
    progress = Signal(str, object)
    succeeded = Signal(str, object)
    failed = Signal(str, object)


class _BackgroundJob(QRunnable):
    def __init__(self, job_id: str, task: BackgroundTask, cancel_event: threading.Event) -> None:
        super().__init__()
        self.signals = _JobSignals()
        self._job_id = job_id
        self._task = task
        self._cancel_event = cancel_event

    @Slot()
    def run(self) -> None:
        try:
            result = self._task(
                lambda payload: self.signals.progress.emit(self._job_id, payload),
                self._cancel_event.is_set,
            )
        except Exception as exc:
            self.signals.failed.emit(self._job_id, exc)
            return
        self.signals.succeeded.emit(self._job_id, result)


class BackgroundJobRunner(QObject):
    """Run named blocking tasks away from the UI thread with progress and cancellation."""

    progress = Signal(str, object)
    succeeded = Signal(str, object)
    failed = Signal(str, object)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        max_threads: int = 1,
        thread_pool: QThreadPool | None = None,
    ) -> None:
        super().__init__(parent)
        self._owns_pool = thread_pool is None
        self._pool = thread_pool or QThreadPool(self)
        if self._owns_pool:
            self._pool.setMaxThreadCount(max(1, int(max_threads)))
        self._jobs: dict[str, tuple[threading.Event, _BackgroundJob]] = {}

    def start(self, job_id: str, task: BackgroundTask) -> None:
        normalized_id = str(job_id).strip()
        if not normalized_id:
            raise ValueError("job_id is required")
        if normalized_id in self._jobs:
            raise RuntimeError(f"Background job is already running: {normalized_id}")

        cancel_event = threading.Event()
        job = _BackgroundJob(normalized_id, task, cancel_event)
        job.signals.progress.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        job.signals.succeeded.connect(self._on_succeeded, Qt.ConnectionType.QueuedConnection)
        job.signals.failed.connect(self._on_failed, Qt.ConnectionType.QueuedConnection)
        self._jobs[normalized_id] = (cancel_event, job)
        self._pool.start(job)

    def cancel(self, job_id: str) -> bool:
        entry = self._jobs.get(str(job_id))
        if entry is None:
            return False
        entry[0].set()
        return True

    def is_running(self, job_id: str | None = None) -> bool:
        if job_id is None:
            return bool(self._jobs)
        return str(job_id) in self._jobs

    def shutdown(self, *, wait: bool = False) -> None:
        for cancel_event, _job in tuple(self._jobs.values()):
            cancel_event.set()
        if self._owns_pool:
            self._pool.clear()
            if wait:
                self._pool.waitForDone()

    @Slot(str, object)
    def _on_progress(self, job_id: str, payload: object) -> None:
        if job_id in self._jobs:
            self.progress.emit(job_id, payload)

    @Slot(str, object)
    def _on_succeeded(self, job_id: str, result: object) -> None:
        if self._jobs.pop(job_id, None) is not None:
            self.succeeded.emit(job_id, result)

    @Slot(str, object)
    def _on_failed(self, job_id: str, error: object) -> None:
        if self._jobs.pop(job_id, None) is not None:
            self.failed.emit(job_id, error)
