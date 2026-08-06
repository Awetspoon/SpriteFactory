"""Shared cooperative-cancellation contract for image processing."""

from __future__ import annotations

from collections.abc import Callable

from image_engine_app.engine.process.errors import ProcessingCancelled


CancelRequested = Callable[[], bool]


def raise_if_cancelled(cancel_requested: CancelRequested | None) -> None:
    """Stop at a safe processing boundary when cancellation was requested."""

    if cancel_requested is not None and cancel_requested():
        raise ProcessingCancelled("Image processing was cancelled.")
