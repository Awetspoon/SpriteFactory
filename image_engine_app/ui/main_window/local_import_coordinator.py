"""Local file and folder import coordinator for the main window."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QFileDialog

from image_engine_app.engine.ingest.import_result import ImportResult
from image_engine_app.ui.common.background_jobs import BackgroundJobRunner


class LocalImportCoordinator:
    """Owns the File menu's two distinct add workflows."""

    JOB_ID = "local-import"

    def __init__(self, window: Any, *, job_runner: object | None = None) -> None:
        self._window = window
        self._runner = job_runner or BackgroundJobRunner(window, max_threads=1)
        self._runner.succeeded.connect(self._on_import_succeeded)
        self._runner.failed.connect(self._on_import_failed)
        self._pending_source_label = "Import"

    def import_files(self) -> None:
        if not self._has_controller():
            return

        paths, _selected = QFileDialog.getOpenFileNames(
            self._window,
            "Add Files to Workspace",
            self._default_import_directory(),
            self._window._local_import_dialog_filter(),
        )
        if not paths:
            return

        self._import_sources(
            paths,
            recursive=False,
            preserve_structure=False,
            source_label="Added files",
        )

    def import_folder(self) -> None:
        if not self._has_controller():
            return

        path = QFileDialog.getExistingDirectory(
            self._window,
            "Import Folder",
            self._default_import_directory(),
        )
        if not path:
            return

        self._import_sources(
            [path],
            recursive=True,
            preserve_structure=True,
            source_label="Imported folder",
        )

    def _has_controller(self) -> bool:
        if self._window.controller is not None:
            return True
        self._window._status("Import unavailable: controller not configured")
        return False

    def _import_sources(
        self,
        sources: list[str],
        *,
        recursive: bool,
        preserve_structure: bool,
        source_label: str,
    ) -> None:
        controller = self._window.controller
        if controller is None:
            self._window._status("Import unavailable: controller not configured")
            return

        if self._runner.is_running(self.JOB_ID):
            self._window._status("Import already running")
            return

        self._pending_source_label = source_label
        source_snapshot = list(sources)
        self._window._status(f"{source_label}: preparing {len(source_snapshot)} source(s)...")
        self._runner.start(
            self.JOB_ID,
            lambda _progress, _cancel_requested: controller.import_local_sources(
                source_snapshot,
                recursive=recursive,
                preserve_structure=preserve_structure,
                flatten=not preserve_structure,
                dedupe_by_hash=True,
            ),
        )

    def _on_import_succeeded(self, job_id: str, result: object) -> None:
        if job_id != self.JOB_ID:
            return
        if not isinstance(result, ImportResult):
            self._on_import_failed(job_id, RuntimeError("Import returned an invalid result"))
            return
        self._finish_import(result, source_label=self._pending_source_label)

    def _finish_import(self, summary: ImportResult, *, source_label: str) -> None:
        assets = list(summary.assets)
        if assets:
            self._window._register_assets(assets, set_active=True)

        parts = [f"{source_label}: {len(assets)} asset(s)"]
        if summary.duplicates:
            parts.append(f"{len(summary.duplicates)} duplicate(s) skipped")
        if summary.unsupported:
            parts.append(f"{len(summary.unsupported)} unsupported file(s) skipped")
        if summary.failed:
            parts.append(f"{len(summary.failed)} source(s) failed")
            self._window._show_error(
                "Some Sources Could Not Be Added",
                "\n".join(summary.failed[:20]),
            )
        if not assets and not summary.duplicates and not summary.unsupported and not summary.failed:
            parts = [f"{source_label}: no importable files found"]
        self._window._status(" | ".join(parts))

    def _on_import_failed(self, job_id: str, error: object) -> None:
        if job_id != self.JOB_ID:
            return
        message = str(error)
        self._window._show_error("Import Failed", message)
        self._window._status(f"Import failed: {message}")

    def shutdown(self, *, wait: bool = False) -> None:
        self._runner.shutdown(wait=wait)

    def _default_import_directory(self) -> str:
        current_export = self._window.export_bar.export_directory()
        if current_export:
            return current_export

        controller = self._window.controller
        app_paths = getattr(controller, "app_paths", None) if controller is not None else None
        if app_paths is not None:
            return str(app_paths.root)
        return str(Path.home())

