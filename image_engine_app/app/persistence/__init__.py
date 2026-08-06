"""File-backed persistence primitives shared by application repositories."""

from .json_repository import (
    JsonRecoveryNotice,
    consume_json_recovery_notices,
    load_json_file,
    save_json_file,
)

__all__ = [
    "JsonRecoveryNotice",
    "consume_json_recovery_notices",
    "load_json_file",
    "save_json_file",
]
