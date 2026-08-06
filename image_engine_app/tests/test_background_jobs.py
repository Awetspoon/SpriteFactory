"""Tests for the shared non-blocking Qt background-job runner."""

from __future__ import annotations

import os
import time
import unittest

from PySide6.QtWidgets import QApplication

from image_engine_app.ui.common.background_jobs import BackgroundJobRunner


class BackgroundJobRunnerTests(unittest.TestCase):
    def test_start_returns_before_blocking_task_finishes(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication.instance()
        owns_app = app is None
        if app is None:
            app = QApplication([])

        runner = BackgroundJobRunner(max_threads=1)
        received: list[object] = []
        runner.succeeded.connect(lambda _job_id, result: received.append(result))

        def slow_task(_report_progress, _cancel_requested):  # noqa: ANN001, ANN202
            time.sleep(0.15)
            return "finished"

        started = time.monotonic()
        runner.start("slow", slow_task)
        elapsed = time.monotonic() - started

        self.assertLess(elapsed, 0.1)
        self.assertTrue(runner.is_running("slow"))
        deadline = time.monotonic() + 3.0
        while not received and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)

        self.assertEqual(["finished"], received)
        self.assertFalse(runner.is_running("slow"))
        runner.shutdown(wait=True)
        if owns_app:
            app.quit()


if __name__ == "__main__":
    unittest.main()
