"""Crash-recovery orchestration for the desktop workspace."""

from __future__ import annotations

from copy import deepcopy
import logging
from typing import Any

from PySide6.QtCore import QObject, QTimer, Slot
from PySide6.QtWidgets import QMessageBox

from image_engine_app.app.settings_store import SessionStore
from image_engine_app.ui.common.background_jobs import BackgroundJobRunner


class WorkspaceRecoveryCoordinator(QObject):
    """Own periodic autosaves and one-time recovery after an unclean exit."""

    JOB_ID = "workspace-autosave"
    AUTOSAVE_INTERVAL_MS = 30_000
    INITIAL_AUTOSAVE_DELAY_MS = 5_000

    def __init__(
        self,
        *,
        window: Any,
        session_store: SessionStore,
        logger: logging.Logger,
    ) -> None:
        super().__init__(window)
        self._window = window
        self._session_store = session_store
        self._logger = logger
        self._runner = BackgroundJobRunner(self, max_threads=1)
        self._runner.succeeded.connect(self._on_autosave_succeeded)
        self._runner.failed.connect(self._on_autosave_failed)
        self._timer = QTimer(self)
        self._timer.setInterval(self.AUTOSAVE_INTERVAL_MS)
        self._timer.timeout.connect(self.request_autosave)

    def offer_recovery(self) -> bool:
        """Offer the latest crash snapshot, returning whether it was restored."""

        try:
            candidate = self._session_store.load_latest_autosave_workspace()
        except Exception as exc:
            self._logger.exception("Unable to read workspace recovery snapshot: %s", exc)
            self._session_store.clear_autosaves()
            QMessageBox.warning(
                self._window,
                "Recovery File Unavailable",
                "Sprite Factory found a damaged recovery file and removed it. "
                "Your normal saved workspaces were not changed.",
            )
            return False

        if candidate is None or not _workspace_has_content(candidate.session, candidate.assets):
            self._session_store.clear_autosaves()
            return False

        answer = QMessageBox.question(
            self._window,
            "Restore Unsaved Workspace?",
            "Sprite Factory did not close normally last time. Restore the latest "
            f"recovery copy with {len(candidate.assets)} asset(s)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self._session_store.clear_autosaves()
            return False

        self._window.apply_loaded_workspace(candidate, source_label="Recovered workspace")
        return True

    def start(self) -> None:
        self._timer.start()
        QTimer.singleShot(self.INITIAL_AUTOSAVE_DELAY_MS, self.request_autosave)

    @Slot()
    def request_autosave(self) -> None:
        if self._runner.is_running(self.JOB_ID):
            return
        session = self._window.ui_state.session
        assets = self._window.workspace_assets
        if session is None or not _workspace_has_content(session, assets):
            return

        session_snapshot = deepcopy(session)
        asset_snapshot = deepcopy(assets)
        self._runner.start(
            self.JOB_ID,
            lambda _progress, _cancelled: self._session_store.autosave_workspace(
                session_snapshot,
                asset_snapshot,
            ),
        )

    def shutdown(self, *, clean_exit: bool) -> None:
        self._timer.stop()
        self._runner.shutdown(wait=True)
        if clean_exit:
            try:
                self._session_store.clear_autosaves()
            except Exception as exc:
                self._logger.warning("Unable to clear recovery snapshot: %s", exc)

    @Slot(str, object)
    def _on_autosave_succeeded(self, job_id: str, result: object) -> None:
        if job_id == self.JOB_ID:
            self._logger.debug("Workspace recovery snapshot saved: %s", getattr(result, "path", ""))

    @Slot(str, object)
    def _on_autosave_failed(self, job_id: str, error: object) -> None:
        if job_id == self.JOB_ID:
            self._logger.warning("Workspace recovery snapshot failed: %s", error)


def _workspace_has_content(session: object, assets: list[object]) -> bool:
    if assets:
        return True
    return bool(
        getattr(session, "active_tab_asset_id", None)
        or getattr(session, "tab_order", [])
        or getattr(session, "pinned_tabs", set())
        or getattr(session, "batch_queue", [])
        or getattr(session, "macros", [])
    )
