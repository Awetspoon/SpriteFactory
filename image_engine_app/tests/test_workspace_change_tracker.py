"""Tests for persistence-level workspace change detection."""

from __future__ import annotations

from datetime import datetime, timezone
import unittest

from image_engine_app.app.services.workspace_change_tracker import WorkspaceChangeTracker
from image_engine_app.engine.models import AssetRecord, SessionState, SourceType


def _session() -> SessionState:
    return SessionState(
        session_id="session-change-tracker",
        opened_at=datetime.now(timezone.utc),
        active_tab_asset_id="asset-a",
        tab_order=["asset-a"],
        pinned_tabs=set(),
        batch_queue=[],
        macros=[],
        last_export_dir=None,
    )


def _asset() -> AssetRecord:
    return AssetRecord(
        id="asset-a",
        source_type=SourceType.FILE,
        source_uri="C:/images/asset-a.png",
        cache_path="C:/images/asset-a.png",
        original_name="asset-a.png",
    )


class WorkspaceChangeTrackerTests(unittest.TestCase):
    def test_content_without_a_baseline_is_unsaved(self) -> None:
        tracker = WorkspaceChangeTracker()

        self.assertTrue(tracker.has_changes(_session(), [_asset()]))

    def test_clean_baseline_detects_a_control_change(self) -> None:
        tracker = WorkspaceChangeTracker()
        session = _session()
        asset = _asset()
        tracker.mark_clean(session, [asset])

        self.assertFalse(tracker.has_changes(session, [asset]))
        asset.edit_state.settings.color.brightness = 0.2
        self.assertTrue(tracker.has_changes(session, [asset]))

    def test_mark_clean_accepts_the_new_state_after_save(self) -> None:
        tracker = WorkspaceChangeTracker()
        session = _session()
        asset = _asset()
        tracker.mark_clean(session, [asset])
        session.pinned_tabs.add(asset.id)

        self.assertTrue(tracker.has_changes(session, [asset]))
        tracker.mark_clean(session, [asset])
        self.assertFalse(tracker.has_changes(session, [asset]))

    def test_empty_workspace_without_a_baseline_is_clean(self) -> None:
        tracker = WorkspaceChangeTracker()
        empty = SessionState(
            session_id="session-empty",
            opened_at=datetime.now(timezone.utc),
        )

        self.assertFalse(tracker.has_changes(empty, []))


if __name__ == "__main__":
    unittest.main()
