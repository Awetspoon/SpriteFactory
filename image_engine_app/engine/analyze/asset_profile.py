"""One shared source-analysis pipeline for workspace and batch assets."""

from __future__ import annotations

from dataclasses import dataclass

from image_engine_app.engine.analyze.gif_scan import (
    GifScanInput,
    estimate_gif_palette_stress_for_source,
)
from image_engine_app.engine.analyze.quality_scan import scan_quality
from image_engine_app.engine.analyze.recommend import RecommendationInput, build_recommendations
from image_engine_app.engine.analyze.source_metrics import (
    SourcePixelMetrics,
    build_quality_input_for_asset,
    measure_asset_source,
)
from image_engine_app.engine.classify.classifier import classify_asset
from image_engine_app.engine.models import (
    AnalysisSummary,
    AssetFormat,
    AssetRecord,
    RecommendationsSummary,
)


@dataclass(frozen=True)
class AssetProfileResult:
    """Measured profile values applied to an asset."""

    classification_tags: tuple[str, ...]
    analysis: AnalysisSummary
    recommendations: RecommendationsSummary
    metrics: SourcePixelMetrics


def profile_asset_source(asset: AssetRecord) -> AssetProfileResult:
    """Measure, classify, analyse, and recommend through one consistent path."""

    metrics = measure_asset_source(asset)
    frame_count = max(
        1,
        int(metrics.frame_count or 1),
        int(asset.source_metadata.frame_count or 1),
    )
    classification = classify_asset(
        asset,
        color_count_estimate=metrics.color_count_estimate,
        frame_count=frame_count,
    )
    merged_tags = _merge_tags(classification.tags, asset.classification_tags)
    asset.classification_tags = list(merged_tags)

    analysis = scan_quality(build_quality_input_for_asset(asset, metrics))
    if asset.format is AssetFormat.GIF and asset.capabilities.is_animated:
        analysis.gif_palette_stress = estimate_gif_palette_stress_for_source(
            source_path=asset.cache_path or asset.source_uri or asset.derived_final_path,
            fallback_scan=GifScanInput(
                frame_count=frame_count,
                palette_size=asset.edit_state.settings.gif.palette_size,
                duplicate_frame_ratio=0.1,
                motion_change_ratio=0.5,
            ),
        )

    recommendations = build_recommendations(
        RecommendationInput(
            file_format=asset.format,
            classification_tags=list(merged_tags),
            analysis=analysis,
            has_alpha=asset.capabilities.has_alpha,
            is_animated=asset.capabilities.is_animated,
        )
    )
    asset.analysis = analysis
    asset.recommendations = recommendations
    return AssetProfileResult(
        classification_tags=merged_tags,
        analysis=analysis,
        recommendations=recommendations,
        metrics=metrics,
    )


def _merge_tags(primary: list[str], existing: list[str]) -> tuple[str, ...]:
    merged: list[str] = []
    for tag in [*primary, *existing]:
        normalized = str(tag).strip()
        if normalized and normalized not in merged:
            merged.append(normalized)
    return tuple(merged)
