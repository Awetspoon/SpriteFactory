"""Persistence-level change tracking for workspace close protection."""

from __future__ import annotations

import json
from typing import Iterable

from image_engine_app.engine.models import AssetRecord, SessionState


class WorkspaceChangeTracker:
    """Compare the live workspace with its most recently saved or loaded state."""

    def __init__(self) -> None:
        self._clean_fingerprint: str | None = None

    def mark_clean(
        self,
        session: SessionState | None,
        assets: Iterable[AssetRecord],
    ) -> None:
        self._clean_fingerprint = self._fingerprint(session, assets)

    def has_changes(
        self,
        session: SessionState | None,
        assets: Iterable[AssetRecord],
    ) -> bool:
        asset_list = list(assets)
        if self._clean_fingerprint is None:
            return self.has_content(session, asset_list)
        return self._fingerprint(session, asset_list) != self._clean_fingerprint

    @staticmethod
    def has_content(
        session: SessionState | None,
        assets: Iterable[AssetRecord],
    ) -> bool:
        if any(True for _asset in assets):
            return True
        if session is None:
            return False
        return bool(
            session.active_tab_asset_id
            or session.tab_order
            or session.pinned_tabs
            or session.batch_queue
            or session.macros
        )

    @staticmethod
    def _fingerprint(
        session: SessionState | None,
        assets: Iterable[AssetRecord],
    ) -> str:
        payload = {
            "session": session.to_dict() if session is not None else None,
            "assets": [asset.to_dict() for asset in assets],
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
