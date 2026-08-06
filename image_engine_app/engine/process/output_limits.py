"""Shared safety limits for preview, batch, and export image dimensions."""

from __future__ import annotations

import math

from image_engine_app.engine.process.errors import ProcessingError


MIN_OUTPUT_DIMENSION = 1
MAX_OUTPUT_DIMENSION = 16_384
MAX_OUTPUT_PIXELS = 64_000_000
MAX_RESIZE_PERCENT = 3_200.0
MAX_DPI = 2_400


def validate_resize_percent(value: float) -> float:
    """Validate resize input even when settings arrive outside the normal editor."""

    normalized = float(value)
    if not math.isfinite(normalized) or not 1.0 <= normalized <= MAX_RESIZE_PERCENT:
        raise ProcessingError(
            f"Resize percentage must be between 1 and {MAX_RESIZE_PERCENT:g}."
        )
    return normalized


def validate_output_size(width: int, height: int, *, operation: str = "Output") -> tuple[int, int]:
    """Return normalized dimensions or raise before an unsafe image allocation."""

    normalized_width = int(width)
    normalized_height = int(height)
    if normalized_width < MIN_OUTPUT_DIMENSION or normalized_height < MIN_OUTPUT_DIMENSION:
        raise ProcessingError(f"{operation} dimensions must be at least 1 x 1 pixel.")
    if normalized_width > MAX_OUTPUT_DIMENSION or normalized_height > MAX_OUTPUT_DIMENSION:
        raise ProcessingError(
            f"{operation} size {normalized_width} x {normalized_height} exceeds the "
            f"{MAX_OUTPUT_DIMENSION} pixel dimension limit."
        )
    if normalized_width * normalized_height > MAX_OUTPUT_PIXELS:
        raise ProcessingError(
            f"{operation} size {normalized_width} x {normalized_height} exceeds the "
            f"{MAX_OUTPUT_PIXELS:,} pixel safety limit. Reduce the resize percentage or target dimensions."
        )
    return normalized_width, normalized_height
