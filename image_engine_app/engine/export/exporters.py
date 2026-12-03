"""Image export pipeline that only reports success for real encoded output."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from uuid import uuid4

from image_engine_app.engine.export.format_resolver import resolve_export_format
from image_engine_app.engine.models import ExportFormat, ExportSettings, GifSettings, SettingsState
from image_engine_app.engine.process.animation import quantize_gif_frame, save_animated_gif
from image_engine_app.engine.process.frame_pipeline import render_frame
from image_engine_app.engine.process.output_limits import validate_output_size


@dataclass
class ExportRequest:
    """Export request for writing a real image to disk."""

    output_path: str | Path
    width: int
    height: int
    export_settings: ExportSettings
    asset_id: str | None = None
    frame_count: int = 1
    has_alpha: bool = False
    source_path: str | Path | None = None
    processing_settings: SettingsState | None = None
    gif_settings: GifSettings | None = None
    dpi: int = 72


@dataclass
class ExportResult:
    """Export result."""

    success: bool
    output_path: Path
    format: ExportFormat
    bytes_written: int
    message: str


def export_image(request: ExportRequest) -> ExportResult:
    """Export a real image, returning a failure when source pixels are unavailable."""
    fmt = _resolved_request_format(request)
    out_path = Path(request.output_path)

    src = Path(request.source_path) if request.source_path else None

    try:
        from PIL import Image  # type: ignore
    except Exception as exc:
        return ExportResult(
            success=False,
            output_path=out_path,
            format=fmt,
            bytes_written=0,
            message=f"Export unavailable: Pillow could not be loaded ({exc})",
        )

    if src is None or not src.exists() or (not src.is_file()):
        source_label = str(src) if src is not None else "no source path"
        return ExportResult(
            success=False,
            output_path=out_path,
            format=fmt,
            bytes_written=0,
            message=f"Export failed: source image unavailable ({source_label})",
        )

    temporary_path = _temporary_output_path(out_path)

    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        target_w, target_h = validate_output_size(
            int(request.width),
            int(request.height),
            operation="Export",
        )
        with Image.open(src) as im:
            source_metadata = _metadata_save_kwargs(im, fmt, request.export_settings)
            im.load()

            is_animated = bool(getattr(im, "is_animated", False)) and int(getattr(im, "n_frames", 1) or 1) > 1
            if fmt is ExportFormat.GIF and is_animated:
                gif_settings = request.gif_settings or getattr(request.processing_settings, "gif", None) or GifSettings()
                frame_transform = None
                if request.processing_settings is not None:
                    processing_settings = request.processing_settings
                    frame_transform = lambda frame: render_frame(frame, processing_settings)
                save_animated_gif(
                    im,
                    temporary_path,
                    gif_settings=gif_settings,
                    frame_transform=frame_transform,
                    target_size=(None if request.processing_settings is not None else (target_w, target_h)),
                    preserve_canvas_size=False,
                    resize_resample=int(getattr(Image.Resampling, "NEAREST", Image.NEAREST)),
                    default_duration_ms=40,
                )
                bytes_written = _commit_temporary_export(temporary_path, out_path)
                return ExportResult(
                    success=True,
                    output_path=out_path,
                    format=fmt,
                    bytes_written=bytes_written,
                    message=(
                        "Exported animated GIF (frames preserved with edits)"
                        if request.processing_settings is not None
                        else "Exported animated GIF (frames preserved)"
                    ),
                )

            im = _prepare_static_export_image(
                im,
                request=request,
                fmt=fmt,
                target_size=(target_w, target_h),
            )

            if request.export_settings.strip_metadata:
                # Pillow's PNG and TIFF encoders can inherit an ICC profile
                # from image.info even when no metadata arguments are passed.
                # The normalised pixels (including alpha) are already set.
                im.info.clear()

            save_kwargs = _build_save_kwargs(fmt, request.export_settings)
            save_kwargs.update(source_metadata)

            if fmt in (ExportFormat.PNG, ExportFormat.JPG, ExportFormat.TIFF):
                dpi = max(1, int(request.dpi or 72))
                save_kwargs.setdefault("dpi", (dpi, dpi))

            if fmt is ExportFormat.GIF:
                gif = request.gif_settings or GifSettings()
                im = quantize_gif_frame(
                    im.convert("RGBA"),
                    palette_size=int(gif.palette_size),
                    transparency_threshold=24,
                    dither_strength=float(gif.dither_strength),
                )

            _save_image(im, temporary_path, fmt, save_kwargs)

        bytes_written = _commit_temporary_export(temporary_path, out_path)
        return ExportResult(
            success=True,
            output_path=out_path,
            format=fmt,
            bytes_written=int(bytes_written),
            message=f"Exported {fmt.value.upper()}",
        )
    except Exception as exc:
        return ExportResult(
            success=False,
            output_path=out_path,
            format=fmt,
            bytes_written=0,
            message=f"Export failed: {exc}",
        )
    finally:
        _remove_temporary_export(temporary_path)


# ----------------------------
# Helpers
# ----------------------------

def _temporary_output_path(output_path: Path) -> Path:
    suffix = output_path.suffix
    return output_path.with_name(f".{output_path.stem}.{uuid4().hex}.tmp{suffix}")


def _commit_temporary_export(temporary_path: Path, output_path: Path) -> int:
    """Atomically replace the destination only after a complete non-empty encode."""

    bytes_written = int(temporary_path.stat().st_size)
    if bytes_written <= 0:
        raise OSError("encoder produced an empty output file")
    with temporary_path.open("ab") as handle:
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary_path, output_path)
    return bytes_written


def _remove_temporary_export(temporary_path: Path) -> None:
    try:
        temporary_path.unlink(missing_ok=True)
    except OSError:
        pass

def _build_save_kwargs(fmt: ExportFormat, settings: ExportSettings) -> dict:
    kwargs: dict = {}
    if fmt is ExportFormat.JPG:
        kwargs["quality"] = int(settings.quality)
        kwargs["optimize"] = True
        kwargs["progressive"] = True
        kwargs["subsampling"] = {
            "444": 0,
            "422": 1,
            "420": 2,
        }.get(getattr(settings.chroma_subsampling, "value", "auto"), -1)
    elif fmt is ExportFormat.PNG:
        kwargs["compress_level"] = int(settings.compression_level)
        kwargs["optimize"] = True
    elif fmt is ExportFormat.WEBP:
        kwargs["quality"] = int(settings.quality)
        kwargs["method"] = 6
    elif fmt is ExportFormat.GIF:
        kwargs["optimize"] = True
    elif fmt is ExportFormat.TIFF:
        kwargs["compression"] = "tiff_deflate"
    elif fmt is ExportFormat.ICO:
        kwargs["ico_sizes"] = list(getattr(settings, "ico_sizes", [16, 32, 48, 64, 128, 256]))
    return kwargs


def _metadata_save_kwargs(image, fmt: ExportFormat, settings: ExportSettings) -> dict:
    """Preserve supported source metadata only when the user asks to keep it."""

    if bool(settings.strip_metadata):
        return {}

    info = dict(getattr(image, "info", {}) or {})
    kwargs: dict = {}
    icc_profile = info.get("icc_profile")
    if isinstance(icc_profile, (bytes, bytearray)) and icc_profile:
        kwargs["icc_profile"] = bytes(icc_profile)

    exif = info.get("exif")
    if fmt in {ExportFormat.JPG, ExportFormat.WEBP, ExportFormat.PNG, ExportFormat.TIFF}:
        if isinstance(exif, (bytes, bytearray)) and exif:
            kwargs["exif"] = bytes(exif)
    return kwargs


def _map_resample(settings: ExportSettings, fallback):
    # ExportSettings currently doesn't include scale method; use fallback.
    _ = settings
    return fallback


def _prepare_static_export_image(
    im,
    *,
    request: ExportRequest,
    fmt: ExportFormat,
    target_size: tuple[int, int],
):
    """Prepare a still image for export, applying light settings directly when needed."""

    from PIL import Image  # type: ignore

    if request.processing_settings is not None:
        # When exporting directly from the raw source, let the live settings drive the final size.
        # This keeps batch exports accurate even if a derived preview file was never written.
        processed = render_frame(im, request.processing_settings, target_size=None)
        return _normalize_image_for_format(processed, fmt, prefer_alpha=request.has_alpha)

    normalized = _normalize_image_for_format(im, fmt, prefer_alpha=request.has_alpha)
    if fmt is ExportFormat.ICO:
        icon_side = max(1, int(max(target_size)))
        target_size = (icon_side, icon_side)
    if normalized.size != target_size:
        normalized = normalized.resize(
            target_size,
            resample=_map_resample(request.export_settings, fallback=Image.Resampling.LANCZOS),
        )
    return normalized


def _normalize_image_for_format(im, fmt: ExportFormat, *, prefer_alpha: bool):
    from PIL import Image  # type: ignore

    if fmt is ExportFormat.JPG:
        if im.mode != "RGB":
            return im.convert("RGB")
        return im
    if fmt in (ExportFormat.PNG, ExportFormat.WEBP, ExportFormat.TIFF):
        if prefer_alpha and im.mode != "RGBA":
            return im.convert("RGBA")
        if (not prefer_alpha) and im.mode != "RGB":
            return im.convert("RGB")
        return im
    if fmt is ExportFormat.BMP:
        return im.convert("RGB")
    if fmt is ExportFormat.GIF:
        return im.convert("P", palette=getattr(Image, "ADAPTIVE", 1), colors=256)
    if fmt is ExportFormat.ICO:
        icon = im.convert("RGBA")
        side = max(1, int(max(icon.size)))
        if icon.size != (side, side):
            canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            offset = ((side - icon.size[0]) // 2, (side - icon.size[1]) // 2)
            # This is a copy into blank space, not a blend. Using the icon
            # as its own mask applies partial transparency twice.
            canvas.paste(icon, offset)
            icon = canvas
        return icon
    return im


def _format_supports_alpha(fmt: ExportFormat) -> bool:
    return fmt in {ExportFormat.PNG, ExportFormat.WEBP, ExportFormat.TIFF, ExportFormat.GIF, ExportFormat.ICO}


def _resolved_request_format(request: ExportRequest) -> ExportFormat:
    return resolve_export_format(
        request.export_settings,
        has_alpha=request.has_alpha,
        is_animated=int(request.frame_count or 1) > 1,
        frame_count=request.frame_count,
    )


def _save_image(im, out_path: Path, fmt: ExportFormat, kwargs: dict) -> None:
    if fmt is ExportFormat.JPG:
        im.save(out_path, format="JPEG", **kwargs)
        return
    if fmt is ExportFormat.PNG:
        im.save(out_path, format="PNG", **kwargs)
        return
    if fmt is ExportFormat.WEBP:
        im.save(out_path, format="WEBP", **kwargs)
        return
    if fmt is ExportFormat.GIF:
        im.save(out_path, format="GIF", **kwargs)
        return
    if fmt is ExportFormat.TIFF:
        im.save(out_path, format="TIFF", **kwargs)
        return
    if fmt is ExportFormat.BMP:
        im.save(out_path, format="BMP", **kwargs)
        return
    if fmt is ExportFormat.ICO:
        ico_sizes_raw = kwargs.pop("ico_sizes", [16, 32, 48, 64, 128, 256])
        max_side = max(1, int(max(im.size)))
        filtered_sizes = sorted({max(1, int(s)) for s in ico_sizes_raw if int(s) <= max_side})
        if not filtered_sizes:
            filtered_sizes = [max_side]
        ico_sizes = [(size, size) for size in filtered_sizes]
        im.save(out_path, format="ICO", sizes=ico_sizes)
        return
    im.save(out_path, **kwargs)

