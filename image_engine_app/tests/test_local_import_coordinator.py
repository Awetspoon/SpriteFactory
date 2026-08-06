"""Local import coordinator tests."""

from __future__ import annotations

from pathlib import Path
import os
import time
import unittest
from unittest.mock import patch


try:
    from PySide6.QtWidgets import QFileDialog
except Exception:  # pragma: no cover - optional dependency in some environments
    QFileDialog = None  # type: ignore[assignment]

from image_engine_app.engine.ingest.import_result import (  # noqa: E402
    ImportIssueKind,
    ImportResult,
    ImportedAsset,
)
from image_engine_app.engine.models import AssetRecord, SourceType  # noqa: E402
from image_engine_app.ui.main_window.local_import_coordinator import LocalImportCoordinator  # noqa: E402


class _FakeSignal:
    def __init__(self) -> None:
        self._callbacks: list = []

    def connect(self, callback) -> None:  # noqa: ANN001
        self._callbacks.append(callback)

    def emit(self, *args) -> None:  # noqa: ANN002
        for callback in tuple(self._callbacks):
            callback(*args)


class _ImmediateJobRunner:
    def __init__(self) -> None:
        self.succeeded = _FakeSignal()
        self.failed = _FakeSignal()
        self._running = False

    def start(self, job_id: str, task) -> None:  # noqa: ANN001
        self._running = True
        try:
            result = task(lambda _payload: None, lambda: False)
        except Exception as exc:
            self._running = False
            self.failed.emit(job_id, exc)
            return
        self._running = False
        self.succeeded.emit(job_id, result)

    def is_running(self, _job_id: str | None = None) -> bool:
        return self._running

    def shutdown(self, *, wait: bool = False) -> None:
        _ = wait


class _FakeExportBar:
    def __init__(self, export_dir: str = "") -> None:
        self._export_dir = export_dir

    def export_directory(self) -> str:
        return self._export_dir


class _FakeController:
    def __init__(self, summary: ImportResult) -> None:
        self.summary = summary
        self.calls: list[tuple[list[str], dict[str, object]]] = []
        self.app_paths = None

    def import_local_sources(self, sources: list[str], **kwargs: object) -> ImportResult:
        self.calls.append((list(sources), dict(kwargs)))
        return self.summary


class _FakeWindow:
    def __init__(self, *, controller: _FakeController | None) -> None:
        self.controller = controller
        self.export_bar = _FakeExportBar("")
        self.status_messages: list[str] = []
        self.error_messages: list[tuple[str, str]] = []
        self.registered_assets: list[tuple[list[AssetRecord], bool]] = []

    @staticmethod
    def _supported_local_extensions() -> list[str]:
        return [".png", ".jpg", ".gif", ".webp", ".bmp", ".ico", ".tif", ".tiff"]

    @staticmethod
    def _local_import_dialog_filter() -> str:
        return "Supported Images and ZIPs (*.png *.jpg *.zip);;All Files (*)"

    def _register_assets(self, assets: list[AssetRecord], *, set_active: bool) -> None:
        self.registered_assets.append((list(assets), bool(set_active)))

    def _status(self, text: str) -> None:
        self.status_messages.append(text)

    def _show_error(self, title: str, message: str) -> None:
        self.error_messages.append((title, message))


def _asset(asset_id: str = "asset-1") -> AssetRecord:
    return AssetRecord(
        id=asset_id,
        source_type=SourceType.FILE,
        source_uri=f"C:/images/{asset_id}.png",
        cache_path=f"C:/images/{asset_id}.png",
        original_name=f"{asset_id}.png",
    )


def _result(*assets: AssetRecord) -> ImportResult:
    return ImportResult(
        entries=[
            ImportedAsset(asset=asset, source=asset.source_uri, local_path=Path(asset.source_uri))
            for asset in assets
        ]
    )


@unittest.skipIf(QFileDialog is None, "PySide6 not installed")
class LocalImportCoordinatorTests(unittest.TestCase):
    def test_import_files_registers_assets_and_reports_summary(self) -> None:
        summary = _result(_asset("asset-a"))
        summary.add_issue(ImportIssueKind.DUPLICATE, "C:/images/dupe.png")
        summary.add_issue(ImportIssueKind.UNSUPPORTED, "C:/images/not-image.txt")
        controller = _FakeController(summary)
        window = _FakeWindow(controller=controller)
        coordinator = LocalImportCoordinator(window, job_runner=_ImmediateJobRunner())

        with patch(
            "image_engine_app.ui.main_window.local_import_coordinator.QFileDialog.getOpenFileNames",
            return_value=(["C:/images/asset-a.png"], ""),
        ):
            coordinator.import_files()

        self.assertEqual(1, len(controller.calls))
        imported_sources, kwargs = controller.calls[0]
        self.assertEqual(["C:/images/asset-a.png"], imported_sources)
        self.assertEqual(False, kwargs.get("recursive"))
        self.assertEqual(False, kwargs.get("preserve_structure"))
        self.assertEqual(True, kwargs.get("flatten"))
        self.assertEqual(True, kwargs.get("dedupe_by_hash"))
        self.assertEqual(1, len(window.registered_assets))
        self.assertIn("Added files: 1 asset(s)", window.status_messages[-1])
        self.assertIn("1 duplicate(s) skipped", window.status_messages[-1])
        self.assertIn("1 unsupported file(s) skipped", window.status_messages[-1])

    def test_import_files_passes_zip_and_regular_images_to_one_controller_call(self) -> None:
        summary = _result(_asset("asset-a"))
        controller = _FakeController(summary)
        window = _FakeWindow(controller=controller)
        coordinator = LocalImportCoordinator(window, job_runner=_ImmediateJobRunner())

        with patch(
            "image_engine_app.ui.main_window.local_import_coordinator.QFileDialog.getOpenFileNames",
            return_value=(["C:/images/direct.png", "C:/images/bundle.zip"], ""),
        ):
            coordinator.import_files()

        self.assertEqual(1, len(controller.calls))
        imported_sources, _kwargs = controller.calls[0]
        self.assertEqual(
            ["C:/images/direct.png", "C:/images/bundle.zip"],
            imported_sources,
        )

    def test_import_files_reports_source_failure_from_shared_result(self) -> None:
        summary = ImportResult()
        summary.add_issue(ImportIssueKind.FAILED, "broken.zip", "Bad ZIP file")
        controller = _FakeController(summary)
        window = _FakeWindow(controller=controller)
        coordinator = LocalImportCoordinator(window, job_runner=_ImmediateJobRunner())

        with patch(
            "image_engine_app.ui.main_window.local_import_coordinator.QFileDialog.getOpenFileNames",
            return_value=(["C:/images/broken.zip"], ""),
        ):
            coordinator.import_files()

        self.assertEqual(1, len(controller.calls))
        self.assertEqual([], window.registered_assets)
        self.assertEqual("Some Sources Could Not Be Added", window.error_messages[-1][0])
        self.assertIn("broken.zip", window.error_messages[-1][1])
        self.assertIn("1 source(s) failed", window.status_messages[-1])

    def test_import_without_controller_shows_status(self) -> None:
        window = _FakeWindow(controller=None)
        coordinator = LocalImportCoordinator(window, job_runner=_ImmediateJobRunner())
        coordinator.import_folder()
        self.assertEqual("Import unavailable: controller not configured", window.status_messages[-1])

    def test_slow_import_does_not_block_the_caller(self) -> None:
        from PySide6.QtWidgets import QApplication

        from image_engine_app.ui.common.background_jobs import BackgroundJobRunner

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication.instance() or QApplication([])
        summary = _result(_asset("asset-slow"))
        controller = _FakeController(summary)
        original_import = controller.import_local_sources

        def slow_import(sources: list[str], **kwargs: object) -> ImportResult:
            time.sleep(0.15)
            return original_import(sources, **kwargs)

        controller.import_local_sources = slow_import  # type: ignore[method-assign]
        window = _FakeWindow(controller=controller)
        runner = BackgroundJobRunner(max_threads=1)
        coordinator = LocalImportCoordinator(window, job_runner=runner)

        started = time.monotonic()
        coordinator._import_sources(
            ["C:/images/asset-slow.png"],
            recursive=False,
            preserve_structure=False,
            source_label="Added files",
        )
        elapsed = time.monotonic() - started

        self.assertLess(elapsed, 0.1)
        deadline = time.monotonic() + 3.0
        while not window.registered_assets and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        self.assertEqual(1, len(window.registered_assets))
        coordinator.shutdown(wait=True)


if __name__ == "__main__":
    unittest.main()



