"""Qt coordinator for the application-owned Web Sources workflow."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QProgressDialog, QWidget

from image_engine_app.app.web_sources_models import (
    SmartOptions,
    WebDiagnosticsRequest,
    WebDownloadRequest,
    WebLinkDiscoveryRequest,
    WebRemoveSavedPageRequest,
    WebRemoveSavedWebsiteRequest,
    WebSavePagesRequest,
    WebScanRequest,
    WebSourcesMutation,
    WebSourcesState,
)
from image_engine_app.engine.ingest.url_ingest import DownloadCancelledError, DownloadGuards
from image_engine_app.engine.ingest.webpage_scan import WebpageScanCancelledError
from image_engine_app.engine.models import AssetRecord
from image_engine_app.ui.common.background_jobs import BackgroundJobRunner, BackgroundTask


class _ProgressSession:
    """Cancelable progress dialog shared by scan, discovery, and download work."""

    def __init__(
        self,
        *,
        window: Any,
        panel: Any,
        label_text: str,
        title: str,
        minimum: int,
        maximum: int,
        cancel_label_text: str,
        cancel_status_text: str,
        cancel_callback: Callable[[], None],
    ) -> None:
        self._panel = panel
        self._cancel_label_text = cancel_label_text
        self._cancel_status_text = cancel_status_text
        self._cancel_callback = cancel_callback
        self._cancel_requested = False
        self._ignore_cancel_signal = False

        parent = window if isinstance(window, QWidget) else None
        self.dialog = QProgressDialog(label_text, "Cancel", minimum, maximum, parent)
        self.dialog.setWindowTitle(title)
        self.dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.dialog.setMinimumDuration(0)
        self.dialog.setAutoClose(False)
        self.dialog.setAutoReset(False)
        self.dialog.canceled.connect(self._on_cancel_requested)
        self.dialog.show()

    def _on_cancel_requested(self) -> None:
        if self._ignore_cancel_signal or self._cancel_requested:
            return
        self._cancel_requested = True
        self.dialog.setLabelText(self._cancel_label_text)
        self._panel.set_status(self._cancel_status_text)
        self._cancel_callback()

    def update(
        self,
        *,
        done_count: int,
        total_count: int,
        label_text: str,
        status_text: str,
    ) -> None:
        total = max(1, int(total_count or 1))
        done = max(0, min(int(done_count or 0), total))
        self.dialog.setMaximum(total)
        self.dialog.setValue(done)
        self.dialog.setLabelText(str(label_text))
        self._panel.set_status(str(status_text))

    def close(self, *, complete: bool = False) -> None:
        self._ignore_cancel_signal = True
        try:
            self.dialog.canceled.disconnect(self._on_cancel_requested)
        except Exception:
            pass
        if complete and not self._cancel_requested:
            self.dialog.setValue(self.dialog.maximum())
        try:
            self.dialog.hide()
        finally:
            self.dialog.deleteLater()


class WebSourcesCoordinator:
    """Translate panel requests into application workflow calls."""

    JOB_ID = "web-sources-operation"

    def __init__(self, window: Any, *, job_runner: object | None = None) -> None:
        self._window = window
        parent = window if isinstance(window, QObject) else None
        self._job_runner = job_runner or BackgroundJobRunner(parent=parent, max_threads=1)
        self._job_runner.progress.connect(self._on_job_progress)
        self._job_runner.succeeded.connect(self._on_job_succeeded)
        self._job_runner.failed.connect(self._on_job_failed)
        self._active_operation: str | None = None
        self._active_context: object | None = None
        self._progress: _ProgressSession | None = None

    def init_panel(self) -> None:
        controller = self._window.controller
        state = controller.web_sources_state() if controller is not None else WebSourcesState()
        self._window.web_sources_panel.set_state(state)

    def on_save_pages_requested(self, payload: object) -> None:
        if not isinstance(payload, WebSavePagesRequest):
            self._window.web_sources_panel.set_status("The save-pages request was invalid.")
            return
        self._run_mutation(lambda controller: controller.save_web_sources_pages(payload))

    def on_remove_page_requested(self, payload: object) -> None:
        if not isinstance(payload, WebRemoveSavedPageRequest):
            self._window.web_sources_panel.set_status("The remove-page request was invalid.")
            return
        self._run_mutation(lambda controller: controller.remove_web_sources_page(payload))

    def on_remove_website_requested(self, payload: object) -> None:
        if not isinstance(payload, WebRemoveSavedWebsiteRequest):
            self._window.web_sources_panel.set_status("The remove-website request was invalid.")
            return
        self._run_mutation(lambda controller: controller.remove_web_sources_website(payload))

    def on_clear_links_requested(self) -> None:
        self._run_mutation(lambda controller: controller.clear_web_sources_links())

    def on_clear_found_files_requested(self) -> None:
        self._run_mutation(lambda controller: controller.clear_web_sources_found_files())

    def on_preferences_changed(self, payload: object) -> None:
        controller = self._window.controller
        if controller is None or not isinstance(payload, SmartOptions):
            return
        try:
            state = controller.update_web_sources_preferences(payload)
        except Exception as exc:
            self._window.web_sources_panel.set_status(
                f"Could not update Web Sources options: {controller.friendly_web_sources_error(exc)}"
            )
            return
        self._window.web_sources_panel.set_state(state)

    def on_scan_requested(self, payload: object) -> None:
        controller = self._window.controller
        panel = self._window.web_sources_panel
        if controller is None:
            panel.set_status("Web Sources scanning is unavailable because the controller is not configured.")
            return
        if not isinstance(payload, WebScanRequest):
            panel.set_status("The page scan request was invalid.")
            return

        try:
            plan = controller.plan_web_sources_scan(payload)
        except Exception as exc:
            panel.set_status(controller.friendly_web_sources_error(exc))
            return

        if plan.requires_confirmation and not panel.confirm_large_page_scan(
            plan.requested_count,
            cap=plan.page_limit,
        ):
            panel.set_status("Page scan cancelled before starting.")
            return
        if self._reject_when_busy(panel):
            return

        progress = _ProgressSession(
            window=self._window,
            panel=panel,
            label_text=f"Scanning {len(plan.urls)} page(s)...",
            title="Web Sources Scan",
            minimum=0,
            maximum=max(1, len(plan.urls)),
            cancel_label_text="Cancelling page scan...",
            cancel_status_text="Cancelling page scan...",
            cancel_callback=self._cancel_active_operation,
        )
        self._start_operation(
            operation="scan",
            context=plan,
            progress=progress,
            task=lambda report_progress, cancel_requested: controller.run_web_sources_scan(
                plan,
                progress_callback=lambda done, total, message: report_progress(
                    (done, total, message)
                ),
                cancel_requested=cancel_requested,
            ),
        )

    def on_discover_links_requested(self, payload: object) -> None:
        controller = self._window.controller
        panel = self._window.web_sources_panel
        if controller is None:
            panel.set_status("Linked-page discovery is unavailable because the controller is not configured.")
            return
        if not isinstance(payload, WebLinkDiscoveryRequest):
            panel.set_status("Choose a valid page before finding linked pages.")
            return
        if self._reject_when_busy(panel):
            return

        progress = _ProgressSession(
            window=self._window,
            panel=panel,
            label_text="Finding linked pages...",
            title="Find Linked Pages",
            minimum=0,
            maximum=0,
            cancel_label_text="Cancelling page discovery...",
            cancel_status_text="Cancelling page discovery...",
            cancel_callback=self._cancel_active_operation,
        )
        self._start_operation(
            operation="discover",
            context=payload,
            progress=progress,
            task=lambda _report_progress, cancel_requested: controller.discover_web_sources_links(
                payload,
                cancel_requested=cancel_requested,
            ),
        )

    def on_download_requested(self, payload: object) -> None:
        controller = self._window.controller
        panel = self._window.web_sources_panel
        if controller is None:
            panel.set_status("Web Sources downloading is unavailable because the controller is not configured.")
            return
        if not isinstance(payload, WebDownloadRequest) or not payload.items:
            panel.set_status("Select at least one found file to download.")
            return
        if self._reject_when_busy(panel):
            return

        progress = _ProgressSession(
            window=self._window,
            panel=panel,
            label_text="Preparing downloads...",
            title="Web Sources Download",
            minimum=0,
            maximum=max(1, len(payload.items)),
            cancel_label_text="Cancelling downloads...",
            cancel_status_text="Cancelling downloads...",
            cancel_callback=self._cancel_active_operation,
        )
        progress.update(
            done_count=0,
            total_count=len(payload.items),
            label_text="Preparing downloads...",
            status_text="Preparing downloads...",
        )

        self._start_operation(
            operation="download",
            context=payload,
            progress=progress,
            task=lambda report_progress, cancel_requested: controller.download_web_sources(
                payload,
                guards=DownloadGuards(max_bytes=25 * 1024 * 1024, max_pixels=64_000_000),
                progress_callback=lambda done, total, message: report_progress(
                    (done, total, message)
                ),
                cancel_requested=cancel_requested,
            ),
        )

    def shutdown(self, *, wait: bool = False) -> None:
        self._cancel_active_operation()
        self._job_runner.shutdown(wait=wait)
        self._close_progress(complete=False)

    def _start_operation(
        self,
        *,
        operation: str,
        context: object,
        progress: _ProgressSession | None,
        task: BackgroundTask,
    ) -> None:
        self._active_operation = operation
        self._active_context = context
        self._progress = progress
        try:
            self._job_runner.start(self.JOB_ID, task)
        except Exception as exc:
            self._close_progress(complete=False)
            self._active_operation = None
            self._active_context = None
            self._window.web_sources_panel.set_status(f"Web Sources could not start: {exc}")

    def _reject_when_busy(self, panel: object) -> bool:
        if not self._job_runner.is_running():
            return False
        panel.set_status("Finish or cancel the current Web Sources operation first.")
        return True

    def _cancel_active_operation(self) -> None:
        self._job_runner.cancel(self.JOB_ID)

    def _close_progress(self, *, complete: bool) -> None:
        progress = self._progress
        self._progress = None
        if progress is not None:
            progress.close(complete=complete)

    def _on_job_progress(self, job_id: str, payload: object) -> None:
        if job_id != self.JOB_ID or self._progress is None:
            return
        try:
            done, total, message = payload
        except (TypeError, ValueError):
            return
        self._progress.update(
            done_count=int(done),
            total_count=int(total),
            label_text=str(message),
            status_text=str(message),
        )

    def _on_job_succeeded(self, job_id: str, result: object) -> None:
        if job_id != self.JOB_ID:
            return
        operation = self._active_operation
        context = self._active_context
        self._active_operation = None
        self._active_context = None
        was_cancelled = bool(getattr(result, "cancelled", False))
        self._close_progress(complete=not was_cancelled)

        if operation == "scan":
            self._finish_scan(result, context)
        elif operation == "discover":
            self._finish_discovery(result)
        elif operation == "download":
            self._finish_download(result)
        elif operation == "diagnose":
            message = str(result)
            self._window.web_sources_panel.set_status(message)
            self._window._status(message)

    def _on_job_failed(self, job_id: str, error: object) -> None:
        if job_id != self.JOB_ID:
            return
        operation = self._active_operation
        self._active_operation = None
        self._active_context = None
        self._close_progress(complete=False)

        panel = self._window.web_sources_panel
        if isinstance(error, (WebpageScanCancelledError, DownloadCancelledError)):
            if operation == "scan":
                panel.set_status("Page scan cancelled. Existing Found Files were kept.")
                self._window._status("Web Sources scan cancelled")
            elif operation == "discover":
                panel.set_status("Linked-page discovery cancelled.")
                self._window._status("Web Sources page discovery cancelled")
            elif operation == "download":
                panel.set_status("Web Sources download cancelled.")
                self._window._status("Web Sources download cancelled")
            else:
                panel.set_status("Connection check cancelled.")
                self._window._status("Web Sources connection check cancelled")
            return

        controller = self._window.controller
        friendly = (
            controller.friendly_web_sources_error(error)
            if controller is not None
            else str(error)
        )
        if operation == "scan":
            panel.set_status(f"Page scan failed: {friendly}")
        elif operation == "discover":
            panel.set_status(f"Could not find linked pages: {friendly}")
        elif operation == "download":
            panel.set_status(f"Download failed: {friendly}")
        else:
            panel.set_status(f"Connection check failed: {friendly}")

    def _finish_scan(self, outcome: object, plan: object) -> None:
        panel = self._window.web_sources_panel
        panel.show_scan_outcome(outcome)
        failed_count = len(outcome.latest.failed_pages)
        status = (
            f"Web Sources scan complete: {outcome.merge.added_count} new, "
            f"{len(outcome.state.found_files)} total"
        )
        if outcome.merge.duplicate_count:
            status += f", {outcome.merge.duplicate_count} duplicate(s) ignored"
        if failed_count:
            status += f", {failed_count} page(s) failed"
        if bool(getattr(plan, "was_capped", False)):
            status += f", first {getattr(plan, 'page_limit', 0)} pages scanned"
        self._window._status(status)

    def _finish_discovery(self, outcome: object) -> None:
        panel = self._window.web_sources_panel
        panel.set_state(outcome.state)
        if outcome.links:
            panel.set_status(
                f"Found {len(outcome.links)} linked page(s). Select the pages you want, then scan them."
            )
        else:
            panel.set_status(
                "No linked pages were found. Try scanning this page directly or choose a broader index page."
            )
        self._window._status(f"Web Sources found {len(outcome.links)} linked page(s)")

    def _finish_download(self, report: object) -> None:
        panel = self._window.web_sources_panel
        workspace_assets = [
            asset
            for asset in tuple(getattr(report, "assets", ()) or ())
            if isinstance(asset, AssetRecord)
        ]
        if workspace_assets:
            try:
                self._window._register_assets(workspace_assets, set_active=True)
            except Exception as exc:
                detail = str(exc).strip() or exc.__class__.__name__
                panel.set_status(f"Download completed but workspace loading failed: {detail}")
                self._window._status("Web Sources download completed, but workspace load failed")
                return

        controller = self._window.controller
        message = (
            controller.format_web_sources_download_status(report)
            if controller is not None
            else "Web Sources download complete"
        )
        panel.set_status(message)
        self._window._status(message)

    def on_diagnostics_requested(self, payload: object) -> None:
        controller = self._window.controller
        panel = self._window.web_sources_panel
        if controller is None:
            panel.set_status("Connection checking is unavailable because the controller is not configured.")
            return
        if not isinstance(payload, WebDiagnosticsRequest):
            panel.set_status("Choose a valid page URL before running a connection check.")
            return
        if self._reject_when_busy(panel):
            return

        panel.set_status("Checking website connection...")
        self._start_operation(
            operation="diagnose",
            context=payload,
            progress=None,
            task=lambda _report_progress, cancel_requested: self._run_diagnostics(
                controller,
                payload,
                cancel_requested,
            ),
        )

    @staticmethod
    def _run_diagnostics(controller: object, payload: object, cancel_requested: Callable[[], bool]) -> str:
        if cancel_requested():
            raise DownloadCancelledError("Connection check cancelled by user")
        result = controller.diagnose_web_source(payload)
        if cancel_requested():
            raise DownloadCancelledError("Connection check cancelled by user")
        return str(result)

    def _run_mutation(self, operation) -> None:  # noqa: ANN001
        controller = self._window.controller
        panel = self._window.web_sources_panel
        if controller is None:
            panel.set_status("Web Sources is unavailable because the controller is not configured.")
            return
        try:
            mutation = operation(controller)
        except Exception as exc:
            panel.set_status(f"Web Sources update failed: {controller.friendly_web_sources_error(exc)}")
            return
        if not isinstance(mutation, WebSourcesMutation):
            panel.set_status("Web Sources returned an invalid state update.")
            return
        panel.set_state(mutation.state)
        panel.set_status(mutation.message)
