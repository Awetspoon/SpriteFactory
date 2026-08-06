"""Regression tests for shared preview, batch, and export size limits."""

from __future__ import annotations

import unittest

from image_engine_app.engine.models import SettingsState
from image_engine_app.engine.process.errors import ProcessingError
from image_engine_app.engine.process.frame_pipeline import (
    calculate_output_size,
    calculate_rendered_size,
)


class OutputLimitTests(unittest.TestCase):
    def test_maximum_resize_percentage_remains_available_for_small_sprites(self) -> None:
        self.assertEqual(
            (2_048, 1_024),
            calculate_output_size(
                (64, 32),
                resize_percent=3_200.0,
                width=None,
                height=None,
            ),
        )

    def test_standard_1080_height_preserves_aspect_ratio(self) -> None:
        self.assertEqual(
            (1_920, 1_080),
            calculate_output_size(
                (16, 9),
                resize_percent=100.0,
                width=None,
                height=1_080,
            ),
        )

    def test_oversized_pixel_count_is_rejected_before_rendering(self) -> None:
        with self.assertRaisesRegex(ProcessingError, "64,000,000 pixel safety limit"):
            calculate_output_size(
                (9_000, 8_000),
                resize_percent=100.0,
                width=None,
                height=None,
            )

    def test_combined_resize_and_enhancement_are_validated(self) -> None:
        settings = SettingsState()
        settings.pixel.width = 6_000
        settings.pixel.height = 6_000
        settings.ai.upscale_factor = 2.0

        with self.assertRaisesRegex(ProcessingError, "Enhanced output"):
            calculate_rendered_size((64, 64), settings)

    def test_out_of_policy_resize_is_rejected_when_editor_is_bypassed(self) -> None:
        with self.assertRaisesRegex(ProcessingError, "Resize percentage"):
            calculate_output_size(
                (1, 1),
                resize_percent=3_201.0,
                width=None,
                height=None,
            )


if __name__ == "__main__":
    unittest.main()
