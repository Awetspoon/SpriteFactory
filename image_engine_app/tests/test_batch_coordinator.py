"""Tests for batch coordinator worker option handoff."""

from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

from image_engine_app.app.services.batch_workflow import BatchWorkflowService

try:
    from PySide6.QtWidgets import QApplication
except Exception:  # pragma: no cover - optional dependency in some environments
    QApplication = None  # type: ignore[assignment]

from image_engine_app.engine.models import AssetRecord, BatchEditSource, ExportFormat  # noqa: E402
from image_engine_app.engine.process.heavy_queue import HeavyQueueEngine  # noqa: E402
from image_engine_app.engine.process.presets_apply import PresetApplyError  # noqa: E402
from image_engine_app.ui.main_window.batch_coordinator import BatchCoordinator, _BatchRunWorker  # noqa: E402


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class BatchCoordinatorWorkerTests(unittest.TestCase):
    def test_worker_forwards_export_options_to_controller(self) -> None:
        app = QApplication.instance()
        owns_app = app is None
        if app is None:
            app = QApplication([])

        class FakeController:
            def __init__(self) -> None:
                self.assets = None
                self.kwargs = None

            def run_batch(self, assets, **kwargs):  # noqa: ANN001
                self.assets = list(assets)
                self.kwargs = dict(kwargs)
                return {"ok": True}

        controller = FakeController()
        worker = _BatchRunWorker(
            controller=controller,
            assets=[AssetRecord(id="asset-1", original_name="sprite.png")],
            preview_skip_mode=False,
            auto_export=True,
            auto_preset=False,
            export_name_template="{group}_{index:03d}_{stem}",
            avoid_overwrite=False,
            export_dir="C:/Exports/Batched",
        )

        finished_reports: list[object] = []
        worker.finished_report.connect(finished_reports.append)
        worker.run()

        self.assertEqual([asset.id for asset in controller.assets], ["asset-1"])
        self.assertIsNotNone(controller.kwargs)
        self.assertEqual(controller.kwargs["preview_skip_mode"], False)
        self.assertEqual(controller.kwargs["auto_export"], True)
        self.assertEqual(controller.kwargs["auto_preset"], False)
        self.assertEqual(controller.kwargs["export_name_template"], "{group}_{index:03d}_{stem}")
        self.assertEqual(controller.kwargs["avoid_overwrite"], False)
        self.assertEqual(controller.kwargs["export_dir"], "C:/Exports/Batched")
        self.assertTrue(finished_reports)

        if owns_app and app is not None:
            app.quit()


class BatchCoordinatorSelectionTests(unittest.TestCase):
    class _FakeController:
        def __init__(self) -> None:
            self.applied_presets: list[tuple[str, str]] = []
            self._batch_workflow = BatchWorkflowService(
                app_paths=None,
                preset_library=object(),  # type: ignore[arg-type]
                preset_workflow=self,  # type: ignore[arg-type]
                heavy_queue_factory=lambda: HeavyQueueEngine(),
            )

        def apply_named_preset(
            self,
            asset,
            preset_name: str,
            *,
            refresh_final: bool = True,
        ):  # noqa: ANN001
            _ = refresh_final
            self.applied_presets.append((str(getattr(asset, "id", "")), str(preset_name)))
            return SimpleNamespace(preset_name=preset_name, requires_apply=False, queued_heavy_jobs=0)

        def apply_named(
            self,
            asset,
            preset_name: str,
            *,
            refresh_final: bool = True,
        ):  # noqa: ANN001
            return self.apply_named_preset(
                asset,
                preset_name,
                refresh_final=refresh_final,
            )

        def prepare_batch_assets(self, **kwargs):  # noqa: ANN003
            return self._batch_workflow.prepare_assets(**kwargs)

    class _FakeExportBar:
        def __init__(self, value: str | None) -> None:
            self._value = value

        def export_directory(self) -> str | None:
            return self._value

    class _FakeExportCoordinator:
        def __init__(self) -> None:
            self.remembered: list[str] = []

        def remember_export_directory(self, path: str) -> None:
            self.remembered.append(path)

    class _FakeUIState:
        def __init__(self, active_asset: AssetRecord | None) -> None:
            self.active_asset = active_asset

    class _FakeDialog:
        def __init__(self) -> None:
            self.running_states: list[bool] = []

        def set_running(self, is_running: bool) -> None:
            self.running_states.append(bool(is_running))

        def update_from_event(self, _event: object) -> None:
            return

        def update_from_report(self, _report: object) -> None:
            return

    class _FakeWindow:
        def __init__(self) -> None:
            self.controller = BatchCoordinatorSelectionTests._FakeController()
            self._workspace_assets = [
                AssetRecord(id="asset-a", original_name="a.png"),
                AssetRecord(id="asset-b", original_name="b.png"),
            ]
            self._batch_thread = None
            self.batch_manager_dialog = BatchCoordinatorSelectionTests._FakeDialog()
            self.export_bar = BatchCoordinatorSelectionTests._FakeExportBar("C:/Exports/FromExportBar")
            self._export_coordinator = BatchCoordinatorSelectionTests._FakeExportCoordinator()
            self.ui_state = BatchCoordinatorSelectionTests._FakeUIState(active_asset=self._workspace_assets[0])
            self.status_messages: list[str] = []

        def _status(self, text: str) -> None:
            self.status_messages.append(text)

        def _refresh_export_prediction(self) -> None:
            return

        def _show_error(self, _title: str, _message: str) -> None:
            return

    def test_on_run_requested_uses_selected_asset_ids_and_export_dir(self) -> None:
        window = self._FakeWindow()
        window.ui_state.active_asset.edit_state.settings.export.format = ExportFormat.PNG
        window._workspace_assets[1].edit_state.settings.export.format = ExportFormat.JPG

        coordinator = BatchCoordinator(window)
        captured: dict[str, object] = {}

        def _capture_start_worker(**kwargs):  # noqa: ANN003
            captured.update(kwargs)

        coordinator.start_worker = _capture_start_worker  # type: ignore[method-assign]

        coordinator.on_run_requested(
            SimpleNamespace(
                edit_source=BatchEditSource.KEEP_EACH,
                auto_export=True,
                preview_skip_mode=True,
                export_name_template="{stem}",
                avoid_overwrite=True,
                export_directory="C:/Exports/ChosenInBatch",
                selected_asset_ids=("asset-b",),
            )
        )

        self.assertIn("assets", captured)
        selected_assets = captured["assets"]
        self.assertEqual([asset.id for asset in selected_assets], ["asset-b"])
        self.assertIsNot(selected_assets[0], window._workspace_assets[1])
        self.assertEqual(captured["export_dir"], "C:/Exports/ChosenInBatch")
        self.assertEqual(selected_assets[0].edit_state.settings.export.format, ExportFormat.JPG)
        self.assertEqual(window._workspace_assets[1].edit_state.settings.export.format, ExportFormat.JPG)
        self.assertEqual(window._export_coordinator.remembered[-1], "C:/Exports/ChosenInBatch")
        self.assertTrue(window.batch_manager_dialog.running_states)
        self.assertIn("Batch run started", window.status_messages[-1])

    def test_on_run_requested_can_copy_active_controls(self) -> None:
        window = self._FakeWindow()
        active = window._workspace_assets[0]
        target = window._workspace_assets[1]

        active.edit_state.settings.cleanup.denoise = 0.37
        target.edit_state.settings.cleanup.denoise = 0.0

        coordinator = BatchCoordinator(window)
        captured: dict[str, object] = {}

        def _capture_start_worker(**kwargs):  # noqa: ANN003
            captured.update(kwargs)

        coordinator.start_worker = _capture_start_worker  # type: ignore[method-assign]
        coordinator.on_run_requested(
            SimpleNamespace(
                edit_source=BatchEditSource.COPY_ACTIVE,
                auto_export=False,
                preview_skip_mode=True,
                export_name_template="{stem}",
                avoid_overwrite=True,
                export_directory=None,
                selected_asset_ids=("asset-b",),
                selected_preset_name="",
            )
        )

        self.assertIn("assets", captured)
        batch_assets = captured["assets"]
        self.assertEqual([asset.id for asset in batch_assets], ["asset-b"])
        self.assertIsNot(batch_assets[0], target)
        self.assertAlmostEqual(batch_assets[0].edit_state.settings.cleanup.denoise, 0.37, places=3)
        self.assertAlmostEqual(target.edit_state.settings.cleanup.denoise, 0.0, places=3)
        self.assertEqual(window.controller.applied_presets, [])

    def test_on_run_requested_skips_incompatible_selected_preset_items(self) -> None:
        window = self._FakeWindow()

        class MixedController(self._FakeController):
            def apply_named_preset(
                self,
                asset,
                preset_name: str,
                *,
                refresh_final: bool = True,
            ):  # noqa: ANN001
                if str(getattr(asset, "id", "")) == "asset-b":
                    raise PresetApplyError("not compatible")
                return super().apply_named_preset(
                    asset,
                    preset_name,
                    refresh_final=refresh_final,
                )

        window.controller = MixedController()
        coordinator = BatchCoordinator(window)
        captured: dict[str, object] = {}

        def _capture_start_worker(**kwargs):  # noqa: ANN003
            captured.update(kwargs)

        coordinator.start_worker = _capture_start_worker  # type: ignore[method-assign]
        coordinator.on_run_requested(
            SimpleNamespace(
                edit_source=BatchEditSource.CHOSEN_PRESET,
                auto_export=False,
                preview_skip_mode=True,
                export_name_template="{stem}",
                avoid_overwrite=True,
                export_directory=None,
                selected_asset_ids=("asset-a", "asset-b"),
                selected_preset_name="Photo Recover",
            )
        )

        self.assertIn("assets", captured)
        self.assertEqual([asset.id for asset in captured["assets"]], ["asset-a", "asset-b"])
        self.assertIn(("asset-a", "Photo Recover"), window.controller.applied_presets)
        self.assertTrue(any("skipped 1 incompatible" in message for message in window.status_messages))

    def test_on_run_requested_can_apply_background_override(self) -> None:
        window = self._FakeWindow()
        target = window._workspace_assets[1]
        target.edit_state.settings.alpha.background_removal_mode = "off"
        target.edit_state.settings.alpha.remove_white_bg = False

        coordinator = BatchCoordinator(window)
        captured: dict[str, object] = {}

        def _capture_start_worker(**kwargs):  # noqa: ANN003
            captured.update(kwargs)

        coordinator.start_worker = _capture_start_worker  # type: ignore[method-assign]
        coordinator.on_run_requested(
            SimpleNamespace(
                edit_source=BatchEditSource.KEEP_EACH,
                auto_export=False,
                preview_skip_mode=True,
                export_name_template="{stem}",
                avoid_overwrite=True,
                export_directory=None,
                selected_asset_ids=("asset-b",),
                selected_preset_name="",
                background_removal_override="black",
            )
        )

        self.assertIn("assets", captured)
        batch_assets = captured["assets"]
        self.assertEqual([asset.id for asset in batch_assets], ["asset-b"])
        self.assertIsNot(batch_assets[0], target)
        self.assertEqual("black", batch_assets[0].edit_state.settings.alpha.background_removal_mode)
        self.assertEqual("off", target.edit_state.settings.alpha.background_removal_mode)
        self.assertFalse(target.edit_state.settings.alpha.remove_white_bg)

    def test_on_run_requested_skips_when_preset_apply_enabled_without_choice(self) -> None:
        window = self._FakeWindow()
        coordinator = BatchCoordinator(window)
        was_called = {"value": False}

        def _capture_start_worker(**_kwargs):  # noqa: ANN003
            was_called["value"] = True

        coordinator.start_worker = _capture_start_worker  # type: ignore[method-assign]
        coordinator.on_run_requested(
            SimpleNamespace(
                edit_source=BatchEditSource.CHOSEN_PRESET,
                auto_export=False,
                preview_skip_mode=True,
                export_name_template="{stem}",
                avoid_overwrite=True,
                export_directory=None,
                selected_asset_ids=("asset-b",),
                selected_preset_name="",
            )
        )

        self.assertFalse(was_called["value"])
        self.assertIn("choose a preset", window.status_messages[-1].lower())

    def test_on_run_requested_uses_export_bar_folder_when_batch_folder_blank(self) -> None:
        window = self._FakeWindow()
        coordinator = BatchCoordinator(window)
        captured: dict[str, object] = {}

        def _capture_start_worker(**kwargs):  # noqa: ANN003
            captured.update(kwargs)

        coordinator.start_worker = _capture_start_worker  # type: ignore[method-assign]
        coordinator.on_run_requested(
            SimpleNamespace(
                edit_source=BatchEditSource.SMART_MATCH,
                auto_export=True,
                preview_skip_mode=True,
                export_name_template="{stem}",
                avoid_overwrite=True,
                export_directory="",
                selected_asset_ids=("asset-a",),
            )
        )

        self.assertEqual(captured["export_dir"], "C:/Exports/FromExportBar")

    def test_on_run_requested_skips_when_no_items_selected(self) -> None:
        window = self._FakeWindow()
        coordinator = BatchCoordinator(window)
        was_called = {"value": False}

        def _capture_start_worker(**_kwargs):  # noqa: ANN003
            was_called["value"] = True

        coordinator.start_worker = _capture_start_worker  # type: ignore[method-assign]
        coordinator.on_run_requested(
            SimpleNamespace(
                edit_source=BatchEditSource.KEEP_EACH,
                auto_export=False,
                preview_skip_mode=True,
                export_name_template="{stem}",
                avoid_overwrite=True,
                export_directory=None,
                selected_asset_ids=(),
            )
        )

        self.assertFalse(was_called["value"])
        self.assertIn("select at least one", window.status_messages[-1].lower())


class BatchCoordinatorUiSafetyTests(unittest.TestCase):
    class _ExplodingDialog:
        def set_running(self, _is_running: bool) -> None:
            return

        def update_from_event(self, _event: object) -> None:
            raise RuntimeError("bad event payload")

        def update_from_report(self, _report: object) -> None:
            raise RuntimeError("bad report payload")

    class _Window:
        def __init__(self) -> None:
            self.batch_manager_dialog = BatchCoordinatorUiSafetyTests._ExplodingDialog()
            self.status_messages: list[str] = []
            self._batch_thread = None
            self._batch_worker = None

        def _status(self, text: str) -> None:
            self.status_messages.append(str(text))

        def _refresh_export_prediction(self) -> None:
            return

    def test_ui_update_errors_are_caught_and_reported(self) -> None:
        window = self._Window()
        coordinator = BatchCoordinator(window)

        with self.assertLogs("image_engine_app.batch.coordinator", level="WARNING") as logs:
            coordinator.on_progress_event(SimpleNamespace(event_type="item_progress"))
            coordinator.on_run_finished(SimpleNamespace(cancelled=False, processed_count=0, failed_count=0))

        joined = "\n".join(window.status_messages)
        self.assertIn("Batch progress UI warning", joined)
        self.assertIn("Batch report UI warning", joined)
        self.assertIn("Batch progress UI update failed", "\n".join(logs.output))
        self.assertIn("Batch report UI update failed", "\n".join(logs.output))


class BatchCoordinatorShutdownTests(unittest.TestCase):
    class _Worker:
        def __init__(self) -> None:
            self.cancel_requested = False

        def request_cancel(self) -> None:
            self.cancel_requested = True

    class _Thread:
        def __init__(self, *, wait_result: bool) -> None:
            self.wait_result = wait_result
            self.wait_calls: list[int] = []

        def isRunning(self) -> bool:  # noqa: N802 - Qt-compatible fake
            return True

        def wait(self, timeout_ms: int) -> bool:
            self.wait_calls.append(int(timeout_ms))
            return self.wait_result

    class _Window:
        def __init__(self, thread, worker) -> None:  # noqa: ANN001
            self._batch_thread = thread
            self._batch_worker = worker
            self.batch_manager_dialog = SimpleNamespace()

    def test_shutdown_requests_cancel_without_blocking(self) -> None:
        worker = self._Worker()
        thread = self._Thread(wait_result=True)
        coordinator = BatchCoordinator(self._Window(thread, worker))

        stopped = coordinator.shutdown(wait=False)

        self.assertFalse(stopped)
        self.assertTrue(worker.cancel_requested)
        self.assertEqual([], thread.wait_calls)

    def test_shutdown_waits_for_batch_thread(self) -> None:
        worker = self._Worker()
        thread = self._Thread(wait_result=True)
        coordinator = BatchCoordinator(self._Window(thread, worker))

        stopped = coordinator.shutdown(wait=True)

        self.assertTrue(stopped)
        self.assertTrue(worker.cancel_requested)
        self.assertEqual([BatchCoordinator.SHUTDOWN_WAIT_MS], thread.wait_calls)

    def test_shutdown_reports_a_thread_timeout(self) -> None:
        worker = self._Worker()
        thread = self._Thread(wait_result=False)
        coordinator = BatchCoordinator(self._Window(thread, worker))

        with self.assertLogs("image_engine_app.batch.coordinator", level="WARNING"):
            stopped = coordinator.shutdown(wait=True)

        self.assertFalse(stopped)


if __name__ == "__main__":
    unittest.main()





