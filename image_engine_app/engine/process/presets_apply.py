"""Apply one preset to the application's single editable asset state."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import is_dataclass
from typing import Any

from image_engine_app.engine.models import EditState, PresetModel
from image_engine_app.engine.process.bounds import clamp_edit_state_for_mode, mode_meets_minimum
from image_engine_app.engine.process.settings_validation import (
    SettingsValidationError,
    validate_settings_delta,
)


class PresetApplyError(Exception):
    """Raised when a preset cannot be applied safely."""


def apply_preset_to_edit_state(
    preset: PresetModel,
    edit_state: EditState,
) -> EditState:
    """Apply one preset to an EditState and clamp it to the active mode."""

    if not mode_meets_minimum(edit_state.mode, preset.mode_min):
        raise PresetApplyError(
            f"Preset {preset.name!r} requires mode {preset.mode_min.value}, "
            f"but state mode is {edit_state.mode.value}"
        )

    updated = deepcopy(edit_state)
    _apply_settings_delta(updated.settings, _normalize_legacy_settings_delta(preset.settings_delta))
    return clamp_edit_state_for_mode(updated)


def _apply_settings_delta(settings_obj: Any, delta: dict[str, Any]) -> None:
    try:
        validated_delta = validate_settings_delta(settings_obj, delta)
    except SettingsValidationError as exc:
        raise PresetApplyError(str(exc)) from exc

    _assign_settings_delta(settings_obj, validated_delta)


def _assign_settings_delta(settings_obj: Any, delta: dict[str, Any]) -> None:
    """Assign a delta that has already passed the SettingsState schema."""

    for key, value in delta.items():
        current = getattr(settings_obj, key)
        if isinstance(value, dict) and is_dataclass(current):
            _assign_settings_delta(current, value)
            continue
        setattr(settings_obj, key, value)


def _normalize_legacy_settings_delta(delta: dict[str, Any]) -> dict[str, Any]:
    """Map retired preset fields onto their one active control."""

    normalized = deepcopy(delta)
    export_delta = normalized.get("export")
    if not isinstance(export_delta, dict) or "palette_limit" not in export_delta:
        return normalized

    palette_size = export_delta.pop("palette_limit")
    gif_delta = normalized.setdefault("gif", {})
    if isinstance(gif_delta, dict):
        gif_delta.setdefault("palette_size", palette_size)
    return normalized
