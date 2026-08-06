"""Bounded, source-backed pixel measurements used by quality analysis."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from image_engine_app.engine.analyze.quality_scan import QualityScanInput
from image_engine_app.engine.models import AssetRecord


@dataclass(frozen=True)
class SourcePixelMetrics:
    """Normalized measurements read from one bounded source-image sample."""

    width: int = 0
    height: int = 0
    frame_count: int = 1
    color_count_estimate: int | None = None
    edge_density: float = 0.0
    high_frequency_ratio: float = 0.0
    noise_variance: float = 0.0
    blockiness: float = 0.0
    edge_continuity: float = 0.5
    banding_likelihood: float = 0.0
    measurement_available: bool = False
    warning: str | None = None


def measure_asset_source(
    asset: AssetRecord,
    *,
    max_dimension: int = 256,
) -> SourcePixelMetrics:
    """Measure the best local source available for an asset."""

    return measure_source_pixels(
        asset.cache_path or asset.source_uri or asset.derived_final_path,
        max_dimension=max_dimension,
    )


def measure_source_pixels(
    source_path: str | Path | None,
    *,
    max_dimension: int = 256,
) -> SourcePixelMetrics:
    """Read a source image once and return deterministic, normalized metrics."""

    path = _local_file_path(source_path)
    if path is None:
        return SourcePixelMetrics(warning="Source pixel analysis unavailable: no readable local image.")

    try:
        stat = path.stat()
        resolved_path = str(path.resolve())
    except OSError as exc:
        return SourcePixelMetrics(
            warning=f"Source pixel analysis unavailable: {type(exc).__name__}.",
        )
    return _measure_source_file(
        resolved_path,
        stat.st_mtime_ns,
        stat.st_size,
        max(32, int(max_dimension)),
    )


@lru_cache(maxsize=4096)
def _measure_source_file(
    source_path: str,
    _modified_ns: int,
    _file_size: int,
    bounded_dimension: int,
) -> SourcePixelMetrics:
    """Measure one immutable file revision and cache its reusable result."""

    try:
        from PIL import Image, ImageFilter  # type: ignore
    except Exception:
        return SourcePixelMetrics(warning="Source pixel analysis unavailable: Pillow is not installed.")

    try:
        with Image.open(source_path) as source:
            frame_count = max(1, int(getattr(source, "n_frames", 1) or 1))
            source.seek(0)
            original_width, original_height = source.size
            if max(source.size) > bounded_dimension:
                source.draft("RGB", (bounded_dimension, bounded_dimension))
                resampling = getattr(Image, "Resampling", Image)
                source.thumbnail((bounded_dimension, bounded_dimension), resampling.BOX)
            sample = source.convert("RGBA")
    except Exception as exc:
        return SourcePixelMetrics(
            warning=f"Source pixel analysis unavailable: {type(exc).__name__}.",
        )

    gray = sample.convert("L")
    width, height = gray.size
    pixels = list(_image_data(gray))
    if not pixels or width <= 0 or height <= 0:
        return SourcePixelMetrics(warning="Source pixel analysis unavailable: the image has no pixels.")

    horizontal, vertical = _neighbor_differences(pixels, width, height)
    differences = [*horizontal, *vertical]
    edge_threshold = 20
    edge_density = _mean(1.0 if value >= edge_threshold else 0.0 for value in differences)
    high_frequency = min(1.0, _mean(differences) / 48.0)

    median_pixels = list(_image_data(gray.filter(ImageFilter.MedianFilter(size=3))))
    residuals = (abs(value - median) for value, median in zip(pixels, median_pixels))
    noise_variance = min(1.0, _mean(residuals) / 32.0)

    blockiness = _estimate_blockiness(pixels, width, height)
    continuity = _estimate_edge_continuity(pixels, width, height, threshold=edge_threshold)
    banding = _estimate_banding(pixels)
    colors = _estimate_visible_color_count(sample)

    return SourcePixelMetrics(
        width=int(original_width),
        height=int(original_height),
        frame_count=frame_count,
        color_count_estimate=colors,
        edge_density=edge_density,
        high_frequency_ratio=high_frequency,
        noise_variance=noise_variance,
        blockiness=blockiness,
        edge_continuity=continuity,
        banding_likelihood=banding,
        measurement_available=True,
    )


def build_quality_input_for_asset(
    asset: AssetRecord,
    metrics: SourcePixelMetrics | None = None,
) -> QualityScanInput:
    """Build quality input from measured pixels rather than format guesses."""

    measured = metrics or measure_asset_source(asset)
    fallback_width, fallback_height = (
        asset.dimensions_current or asset.dimensions_original or (0, 0)
    )
    width = measured.width or int(fallback_width or 0)
    height = measured.height or int(fallback_height or 0)
    return QualityScanInput(
        width=max(0, width),
        height=max(0, height),
        file_format=asset.format,
        classification_tags=list(asset.classification_tags),
        edge_density=measured.edge_density,
        high_frequency_ratio=measured.high_frequency_ratio,
        noise_variance=measured.noise_variance,
        blockiness=measured.blockiness,
        edge_continuity=measured.edge_continuity,
        banding_likelihood=measured.banding_likelihood,
        measurement_available=measured.measurement_available,
        measurement_warning=measured.warning,
    )


def _local_file_path(source_path: str | Path | None) -> Path | None:
    if not source_path:
        return None
    try:
        path = Path(source_path)
    except (TypeError, ValueError, OSError):
        return None
    try:
        return path if path.is_file() else None
    except OSError:
        return None


def _neighbor_differences(
    pixels: list[int],
    width: int,
    height: int,
) -> tuple[list[int], list[int]]:
    horizontal = [
        abs(pixels[row * width + column] - pixels[row * width + column - 1])
        for row in range(height)
        for column in range(1, width)
    ]
    vertical = [
        abs(pixels[row * width + column] - pixels[(row - 1) * width + column])
        for row in range(1, height)
        for column in range(width)
    ]
    return horizontal, vertical


def _estimate_blockiness(pixels: list[int], width: int, height: int) -> float:
    boundary: list[int] = []
    interior: list[int] = []
    for row in range(height):
        offset = row * width
        for column in range(1, width):
            difference = abs(pixels[offset + column] - pixels[offset + column - 1])
            (boundary if column % 8 == 0 else interior).append(difference)
    for row in range(1, height):
        for column in range(width):
            difference = abs(pixels[row * width + column] - pixels[(row - 1) * width + column])
            (boundary if row % 8 == 0 else interior).append(difference)

    if not boundary or not interior:
        return 0.0
    boundary_mean = _mean(boundary)
    interior_mean = _mean(interior)
    excess = max(0.0, boundary_mean - interior_mean)
    return min(1.0, excess / max(16.0, boundary_mean + interior_mean))


def _estimate_edge_continuity(
    pixels: list[int],
    width: int,
    height: int,
    *,
    threshold: int,
) -> float:
    if width < 3 or height < 3:
        return 0.5

    edge_pixels: set[tuple[int, int]] = set()
    for row in range(1, height - 1):
        for column in range(1, width - 1):
            index = row * width + column
            gradient = max(
                abs(pixels[index] - pixels[index - 1]),
                abs(pixels[index] - pixels[index + 1]),
                abs(pixels[index] - pixels[index - width]),
                abs(pixels[index] - pixels[index + width]),
            )
            if gradient >= threshold:
                edge_pixels.add((column, row))

    if not edge_pixels:
        return 0.75
    connected = 0
    neighbors = ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1))
    for column, row in edge_pixels:
        if any((column + dx, row + dy) in edge_pixels for dx, dy in neighbors):
            connected += 1
    return connected / len(edge_pixels)


def _estimate_banding(pixels: list[int]) -> float:
    occupied = sorted(set(pixels))
    if len(occupied) <= 1:
        return 0.0
    luminance_span = occupied[-1] - occupied[0]
    if luminance_span < 12:
        return 0.0
    coverage = len(occupied) / (luminance_span + 1)
    return min(1.0, max(0.0, 1.0 - coverage))


def _estimate_visible_color_count(sample: object) -> int:
    visible_colors: set[tuple[int, int, int]] = set()
    for red, green, blue, alpha in _image_data(sample):
        if alpha <= 0:
            continue
        visible_colors.add((red, green, blue))
        if len(visible_colors) >= 65_536:
            break
    return max(1, len(visible_colors))


def _image_data(image: object) -> Iterable[object]:
    flattened = getattr(image, "get_flattened_data", None)
    if callable(flattened):
        return flattened()
    return image.getdata()  # type: ignore[attr-defined,no-any-return]


def _mean(values: Iterable[int | float]) -> float:
    total = 0.0
    count = 0
    for value in values:
        total += float(value)
        count += 1
    return total / count if count else 0.0
