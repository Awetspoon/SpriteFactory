"""Imported-asset metadata, analysis, and recommendation helpers."""

from __future__ import annotations

from pathlib import Path

from image_engine_app.engine.analyze.asset_profile import profile_asset_source
from image_engine_app.engine.models import AssetFormat, AssetRecord, SettingsState, SourceImageMetadata


class AssetProfileService:
    """Prepare imported assets without silently applying suggested edits."""

    def hydrate_imported_asset(self, asset: AssetRecord) -> None:
        """Create a source-faithful baseline, then calculate optional advice."""

        self.reset_new_asset_to_source_controls(asset)
        self.probe_image_metadata(asset)
        self.analyze_asset_profile(asset)

    @staticmethod
    def reset_new_asset_to_source_controls(asset: AssetRecord) -> None:
        """Start every new import from neutral, source-preserving controls."""

        asset.edit_state.settings = SettingsState()
        asset.edit_state.queued_heavy_jobs.clear()
        asset.detected_settings = None
        asset.derived_final_path = None

        original = getattr(asset, "dimensions_original", (0, 0))
        if isinstance(original, tuple) and len(original) == 2:
            width = int(original[0] or 0)
            height = int(original[1] or 0)
            if width > 0 and height > 0:
                asset.dimensions_current = (width, height)
                asset.dimensions_final = (width, height)

    def analyze_asset_profile(self, asset: AssetRecord) -> None:
        """Classify the source and build advice without mutating its controls."""
        profile_asset_source(asset)

    @staticmethod
    def probe_image_metadata(asset: AssetRecord) -> None:
        """Copy measurable source facts into capabilities and neutral controls."""

        raw_path = asset.cache_path or asset.source_uri
        if not raw_path:
            return

        try:
            file_path = Path(raw_path)
        except Exception:
            return

        if not file_path.exists() or not file_path.is_file():
            return

        try:
            from PIL import Image  # type: ignore
        except Exception:
            return

        try:
            with Image.open(file_path) as image:
                source_info = dict(getattr(image, "info", {}) or {})
                frame_count = max(1, int(getattr(image, "n_frames", 1) or 1))
                is_animated = bool(getattr(image, "is_animated", False)) or frame_count > 1
                image.seek(0)
                image.load()
                width, height = image.size

                previous_original = tuple(
                    getattr(asset, "dimensions_original", (0, 0)) or (0, 0)
                )
                if width > 0 and height > 0:
                    measured = (int(width), int(height))
                    asset.dimensions_original = measured

                    current_dims = tuple(
                        getattr(asset, "dimensions_current", (0, 0)) or (0, 0)
                    )
                    if current_dims == (0, 0) or current_dims == previous_original:
                        asset.dimensions_current = measured

                    final_dims = tuple(
                        getattr(asset, "dimensions_final", (0, 0)) or (0, 0)
                    )
                    if final_dims == (0, 0) or final_dims == previous_original:
                        asset.dimensions_final = measured

                bands = set(getattr(image, "getbands", lambda: ())())
                mode = str(getattr(image, "mode", ""))
                asset.capabilities.has_alpha = bool(
                    ("A" in bands)
                    or (mode in {"RGBA", "LA", "PA"})
                    or ("transparency" in source_info)
                )
                asset.capabilities.is_animated = bool(is_animated)

                source_dpi = AssetProfileService._normalize_source_dpi(
                    source_info.get("dpi")
                )
                source_loop_count: int | None = None
                if asset.format is AssetFormat.GIF and "loop" in source_info:
                    source_loop_count = AssetProfileService._normalize_source_loop_count(
                        source_info.get("loop")
                    )
                asset.source_metadata = SourceImageMetadata(
                    color_mode=mode,
                    dpi=source_dpi,
                    frame_count=frame_count,
                    loop_count=source_loop_count,
                )
                if source_dpi is not None:
                    asset.edit_state.settings.pixel.dpi = source_dpi

                if asset.format is AssetFormat.GIF:
                    loop_present = "loop" in source_info
                    gif = asset.edit_state.settings.gif
                    gif.frame_delay_ms = 0
                    gif.loop = loop_present
                    gif.loop_count = source_loop_count if loop_present else None
        except Exception:
            return

    @staticmethod
    def _normalize_source_dpi(raw_value: object) -> int | None:
        if isinstance(raw_value, (tuple, list)):
            raw_value = raw_value[0] if raw_value else None
        try:
            dpi = int(round(float(raw_value)))
        except (TypeError, ValueError, OverflowError):
            return None
        return dpi if 1 <= dpi <= 2400 else None

    @staticmethod
    def _normalize_source_loop_count(raw_value: object) -> int:
        try:
            return max(0, int(raw_value))
        except (TypeError, ValueError, OverflowError):
            return 0
