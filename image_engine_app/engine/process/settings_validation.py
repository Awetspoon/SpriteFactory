"""Typed validation and coercion for persisted settings deltas."""

from __future__ import annotations

from dataclasses import is_dataclass
from enum import Enum
import math
from types import UnionType
from typing import Any, Union, get_args, get_origin, get_type_hints


class SettingsValidationError(ValueError):
    """Raised when external settings data does not match the SettingsState schema."""


def validate_settings_delta(settings_obj: Any, delta: dict[str, Any]) -> dict[str, Any]:
    """Validate a nested delta against the dataclass type of `settings_obj`."""

    if not isinstance(delta, dict):
        raise SettingsValidationError("settings delta must be a JSON object")
    return _validate_object_delta(settings_obj, delta, path="")


def _validate_object_delta(
    settings_obj: Any,
    delta: dict[str, Any],
    *,
    path: str,
) -> dict[str, Any]:
    hints = get_type_hints(type(settings_obj))
    validated: dict[str, Any] = {}
    for key, value in delta.items():
        field_path = f"{path}.{key}" if path else key
        if key not in hints or not hasattr(settings_obj, key):
            raise SettingsValidationError(f"unknown settings field: {field_path}")

        current = getattr(settings_obj, key)
        if is_dataclass(current):
            if not isinstance(value, dict):
                raise SettingsValidationError(f"{field_path} must be a JSON object")
            validated[key] = _validate_object_delta(current, value, path=field_path)
            continue

        validated[key] = _coerce_value(hints[key], value, path=field_path)
    return validated


def _coerce_value(expected_type: Any, value: Any, *, path: str) -> Any:
    origin = get_origin(expected_type)
    args = get_args(expected_type)

    if expected_type is Any or expected_type is object:
        return value

    if origin in (Union, UnionType):
        if value is None and type(None) in args:
            return None
        for candidate in (item for item in args if item is not type(None)):
            try:
                return _coerce_value(candidate, value, path=path)
            except SettingsValidationError:
                continue
        raise SettingsValidationError(f"{path} has the wrong type")

    if origin is list:
        if not isinstance(value, list):
            raise SettingsValidationError(f"{path} must be a list")
        item_type = args[0] if args else Any
        return [
            _coerce_value(item_type, item, path=f"{path}[{index}]")
            for index, item in enumerate(value)
        ]

    if origin is dict:
        if not isinstance(value, dict):
            raise SettingsValidationError(f"{path} must be a JSON object")
        return value

    if isinstance(expected_type, type) and issubclass(expected_type, Enum):
        if isinstance(value, expected_type):
            return value
        try:
            return expected_type(value)
        except (TypeError, ValueError) as exc:
            allowed = ", ".join(str(item.value) for item in expected_type)
            raise SettingsValidationError(f"{path} must be one of: {allowed}") from exc

    if expected_type is bool:
        if not isinstance(value, bool):
            raise SettingsValidationError(f"{path} must be true or false")
        return value

    if expected_type is int:
        if not isinstance(value, int) or isinstance(value, bool):
            raise SettingsValidationError(f"{path} must be a whole number")
        return value

    if expected_type is float:
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise SettingsValidationError(f"{path} must be a number")
        resolved = float(value)
        if not math.isfinite(resolved):
            raise SettingsValidationError(f"{path} must be a finite number")
        return resolved

    if expected_type is str:
        if not isinstance(value, str):
            raise SettingsValidationError(f"{path} must be text")
        if path == "alpha.background_removal_mode":
            aliases = {
                "off": "off",
                "keep": "off",
                "none": "off",
                "white": "white",
                "remove_white": "white",
                "remove_white_bg": "white",
                "black": "black",
                "remove_black": "black",
                "remove_black_bg": "black",
            }
            normalized = value.strip().lower()
            if normalized not in aliases:
                raise SettingsValidationError(f"{path} must be off, white, or black")
            return aliases[normalized]
        return value

    if not isinstance(value, expected_type):
        raise SettingsValidationError(f"{path} has the wrong type")
    return value
