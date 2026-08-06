"""Tests for source-backed image quality measurements."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from image_engine_app.engine.analyze.quality_scan import scan_quality
from image_engine_app.engine.analyze.source_metrics import (
    build_quality_input_for_asset,
    measure_source_pixels,
)
from image_engine_app.engine.models import AssetFormat, AssetRecord, SourceType


def _asset(path: Path) -> AssetRecord:
    return AssetRecord(
        id="measured-asset",
        source_type=SourceType.FILE,
        source_uri=str(path),
        cache_path=str(path),
        original_name=path.name,
        format=AssetFormat.PNG,
        dimensions_original=(64, 64),
        dimensions_current=(64, 64),
    )


class SourceMetricsTests(unittest.TestCase):
    def test_metrics_come_from_source_pixels(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            flat_path = root / "flat.png"
            edge_path = root / "edges.png"
            Image.new("RGB", (64, 64), "white").save(flat_path)

            edged = Image.new("RGB", (64, 64), "white")
            draw = ImageDraw.Draw(edged)
            for coordinate in range(0, 64, 8):
                draw.line((coordinate, 0, coordinate, 63), fill="black", width=2)
                draw.line((0, coordinate, 63, coordinate), fill="black", width=2)
            edged.save(edge_path)

            flat = measure_source_pixels(flat_path)
            edges = measure_source_pixels(edge_path)

        self.assertTrue(flat.measurement_available)
        self.assertTrue(edges.measurement_available)
        self.assertEqual((64, 64), (edges.width, edges.height))
        self.assertEqual(1, edges.frame_count)
        self.assertGreater(edges.color_count_estimate or 0, flat.color_count_estimate or 0)
        self.assertGreater(edges.edge_density, flat.edge_density)
        self.assertGreater(edges.high_frequency_ratio, flat.high_frequency_ratio)

    def test_animated_source_reports_real_frame_count(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "animated.gif"
            frames = [
                Image.new("RGB", (10, 10), color)
                for color in ("red", "green", "blue")
            ]
            frames[0].save(
                path,
                save_all=True,
                append_images=frames[1:],
                format="GIF",
            )
            metrics = measure_source_pixels(path)

        self.assertTrue(metrics.measurement_available)
        self.assertEqual(3, metrics.frame_count)

    def test_unchanged_source_is_measured_only_once(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "cached.png"
            Image.new("RGB", (48, 48), "green").save(path)

            with patch("PIL.Image.open", wraps=Image.open) as open_image:
                first = measure_source_pixels(path)
                second = measure_source_pixels(path)

        self.assertIs(first, second)
        self.assertEqual(1, open_image.call_count)

    def test_unreadable_source_does_not_invent_quality_defects(self) -> None:
        missing = Path("definitely-missing-source.png")
        asset = _asset(missing)

        quality_input = build_quality_input_for_asset(asset)
        summary = scan_quality(quality_input)

        self.assertFalse(quality_input.measurement_available)
        self.assertEqual(0.0, summary.blur_score)
        self.assertEqual(0.0, summary.noise_score)
        self.assertEqual(0.0, summary.compression_score)
        self.assertEqual(0.5, summary.edge_integrity_score)
        self.assertEqual(1, len(summary.warnings))
        self.assertIn("unavailable", summary.warnings[0].lower())


if __name__ == "__main__":
    unittest.main()
