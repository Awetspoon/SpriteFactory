"""Cancellation and latest-request-wins tests for Final previews."""

from __future__ import annotations

from types import SimpleNamespace
import threading
import time
import unittest

try:
    from PySide6.QtWidgets import QApplication
except Exception:  # pragma: no cover - optional dependency in some environments
    QApplication = None  # type: ignore[assignment]

from image_engine_app.ui.main_window.final_preview_scheduler import FinalPreviewScheduler


def _wait_until(app, predicate, *, timeout_seconds: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    app.processEvents()
    return bool(predicate())


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class FinalPreviewSchedulerTests(unittest.TestCase):
    def test_new_request_cancels_active_render_and_only_publishes_latest(self) -> None:
        app = QApplication.instance()
        owns_app = app is None
        if app is None:
            app = QApplication([])

        first_started = threading.Event()
        first_cancelled = threading.Event()
        rendered_versions: list[int] = []
        ready_versions: list[int] = []
        failures: list[str] = []
        active_asset = SimpleNamespace(
            id="asset-1",
            version=1,
            capabilities=SimpleNamespace(is_animated=True),
            derived_final_path=None,
        )

        def render(snapshot, _generation, cancel_requested):
            rendered_versions.append(int(snapshot.version))
            if int(snapshot.version) == 1:
                first_started.set()
                while not cancel_requested():
                    time.sleep(0.005)
                first_cancelled.set()
                return 1
            return int(snapshot.version)

        scheduler = FinalPreviewScheduler(
            renderer=render,
            active_asset_provider=lambda: active_asset,
        )
        scheduler.preview_ready.connect(
            lambda _reason, snapshot, _result: ready_versions.append(int(snapshot.version))
        )
        scheduler.preview_failed.connect(lambda _reason, error: failures.append(error))

        try:
            scheduler.request(active_asset, immediate=True)
            self.assertTrue(_wait_until(app, first_started.is_set))

            active_asset.version = 2
            scheduler.request(active_asset, immediate=True)

            self.assertTrue(_wait_until(app, first_cancelled.is_set))
            self.assertTrue(_wait_until(app, lambda: not scheduler.is_busy))
            self.assertEqual([1, 2], rendered_versions)
            self.assertEqual([2], ready_versions)
            self.assertEqual([], failures)
        finally:
            scheduler.shutdown(wait=True)
            app.processEvents()

        if owns_app:
            app.quit()

    def test_shutdown_cancels_active_render(self) -> None:
        app = QApplication.instance()
        owns_app = app is None
        if app is None:
            app = QApplication([])

        started = threading.Event()
        cancelled = threading.Event()
        active_asset = SimpleNamespace(
            id="asset-2",
            capabilities=SimpleNamespace(is_animated=True),
            derived_final_path=None,
        )

        def render(_snapshot, _generation, cancel_requested):
            started.set()
            while not cancel_requested():
                time.sleep(0.005)
            cancelled.set()
            return None

        scheduler = FinalPreviewScheduler(
            renderer=render,
            active_asset_provider=lambda: active_asset,
        )
        scheduler.request(active_asset, immediate=True)
        self.assertTrue(_wait_until(app, started.is_set))
        scheduler.shutdown(wait=True)
        self.assertTrue(cancelled.is_set())
        app.processEvents()

        if owns_app:
            app.quit()


if __name__ == "__main__":
    unittest.main()
