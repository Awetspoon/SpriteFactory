"""Tests for periodic workspace crash recovery."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication, QMessageBox

from image_engine_app.app.paths import ensure_app_paths
from image_engine_app.app.settings_store import SessionStore
from image_engine_app.engine.models import AssetRecord, SessionState, SourceType
from image_engine_app.ui.main_window.workspace_recovery import WorkspaceRecoveryCoordinator


class _UIState:
    def __init__(self, session: SessionState) -> None:
        self.session = session


class _RecoveryWindow(QObject):
    def __init__(self, session: SessionState, assets: list[AssetRecord]) -> None:
        super().__init__()
        self.ui_state = _UIState(session)
        self._assets = list(assets)
        self.restored: list[object] = []

    @property
    def workspace_assets(self) -> list[AssetRecord]:
        return list(self._assets)

    def apply_loaded_workspace(self, loaded: object, *, source_label: str) -> None:
        self.restored.append((loaded, source_label))


def _session() -> SessionState:
    return SessionState(
        session_id="session-recovery",
        opened_at=datetime.now(timezone.utc),
        active_tab_asset_id="asset-a",
        tab_order=["asset-a"],
        pinned_tabs=set(),
        batch_queue=[],
        macros=[],
        last_export_dir=None,
    )


def _asset(path: Path) -> AssetRecord:
    return AssetRecord(
        id="asset-a",
        source_type=SourceType.FILE,
        source_uri=str(path),
        cache_path=str(path),
        original_name=path.name,
    )


class WorkspaceRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls._app = QApplication.instance() or QApplication([])

    def test_autosave_survives_unclean_exit_and_clean_exit_removes_it(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            paths = ensure_app_paths(base_dir=temp_dir)
            source = Path(temp_dir) / "sprite.png"
            source.write_bytes(b"source")
            store = SessionStore(paths)
            window = _RecoveryWindow(_session(), [_asset(source)])
            coordinator = WorkspaceRecoveryCoordinator(
                window=window,
                session_store=store,
                logger=logging.getLogger("workspace-recovery-test"),
            )

            coordinator.request_autosave()
            deadline = time.monotonic() + 3.0
            while not store.list_session_files() and time.monotonic() < deadline:
                self._app.processEvents()
                time.sleep(0.01)
            coordinator.shutdown(clean_exit=False)

            self.assertIsNotNone(store.load_latest_autosave_workspace())

            cleanup = WorkspaceRecoveryCoordinator(
                window=window,
                session_store=store,
                logger=logging.getLogger("workspace-recovery-test"),
            )
            cleanup.shutdown(clean_exit=True)
            self.assertIsNone(store.load_latest_autosave_workspace())

    def test_recovery_prompt_restores_latest_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            paths = ensure_app_paths(base_dir=temp_dir)
            source = Path(temp_dir) / "sprite.png"
            source.write_bytes(b"source")
            store = SessionStore(paths)
            store.autosave_workspace(_session(), [_asset(source)])
            window = _RecoveryWindow(_session(), [])
            coordinator = WorkspaceRecoveryCoordinator(
                window=window,
                session_store=store,
                logger=logging.getLogger("workspace-recovery-test"),
            )

            with patch(
                "image_engine_app.ui.main_window.workspace_recovery.QMessageBox.question",
                return_value=QMessageBox.StandardButton.Yes,
            ):
                restored = coordinator.offer_recovery()

            self.assertTrue(restored)
            self.assertEqual(1, len(window.restored))
            self.assertEqual("Recovered workspace", window.restored[0][1])
            coordinator.shutdown(clean_exit=False)


if __name__ == "__main__":
    unittest.main()
