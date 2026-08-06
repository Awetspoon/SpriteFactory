"""Atomic JSON storage with opt-in recovery for application-owned files."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
from typing import Any


LOGGER = logging.getLogger("image_engine_app.persistence.json")


@dataclass(frozen=True)
class JsonRecoveryNotice:
    source_path: Path
    quarantined_path: Path | None
    reason: str


_NOTICE_LOCK = threading.Lock()
_RECOVERY_NOTICES: list[JsonRecoveryNotice] = []


def load_json_file(
    path: str | Path,
    *,
    default: Any = None,
    recover_corrupt: bool = False,
) -> Any:
    """Load JSON, optionally quarantining invalid application-owned data."""

    file_path = Path(path)
    if not file_path.exists():
        return default
    try:
        return json.loads(file_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeError) as exc:
        if not recover_corrupt:
            raise
        quarantined = _quarantine_corrupt_file(file_path)
        _record_recovery(file_path, quarantined, f"{type(exc).__name__}: {exc}")
        return default
    except OSError as exc:
        if not recover_corrupt:
            raise
        _record_recovery(file_path, None, f"{type(exc).__name__}: {exc}")
        return default


def save_json_file(path: str | Path, payload: Any) -> Path:
    """Durably write JSON beside its destination, then replace it atomically."""

    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=f".{file_path.name}.",
        suffix=".tmp",
        dir=str(file_path.parent),
        text=True,
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, file_path)
    finally:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
    return file_path


def consume_json_recovery_notices() -> tuple[JsonRecoveryNotice, ...]:
    """Return and clear recovery notices accumulated before the UI was ready."""

    with _NOTICE_LOCK:
        notices = tuple(_RECOVERY_NOTICES)
        _RECOVERY_NOTICES.clear()
    return notices


def _quarantine_corrupt_file(file_path: Path) -> Path | None:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for index in range(100):
        suffix = "" if index == 0 else f"-{index}"
        candidate = file_path.with_name(
            f"{file_path.stem}.corrupt-{timestamp}{suffix}{file_path.suffix}"
        )
        if candidate.exists():
            continue
        try:
            file_path.replace(candidate)
            return candidate
        except OSError as exc:
            LOGGER.warning("Unable to quarantine damaged JSON %s: %s", file_path, exc)
            return None
    LOGGER.warning("Unable to allocate a quarantine name for damaged JSON %s", file_path)
    return None


def _record_recovery(
    source_path: Path,
    quarantined_path: Path | None,
    reason: str,
) -> None:
    notice = JsonRecoveryNotice(
        source_path=source_path,
        quarantined_path=quarantined_path,
        reason=reason,
    )
    with _NOTICE_LOCK:
        _RECOVERY_NOTICES.append(notice)
    LOGGER.warning(
        "Recovered from damaged JSON %s%s: %s",
        source_path,
        f"; quarantined at {quarantined_path}" if quarantined_path is not None else "",
        reason,
    )
