'''Field validators shared by every data object.'''

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from re import fullmatch
from typing import Any, Mapping

JsonObject = Mapping[str, Any]


def require_text(value: str, name: str) -> None:
    if not value or not value.strip():
        raise ValueError(f'{name} must not be blank')


def require_sha256(value: str | None, name: str) -> None:
    if value is None:
        return
    if fullmatch(r'[0-9a-f]{64}', value) is None:
        raise ValueError(f'{name} must be 64 lowercase hexadecimal characters')


def require_hash(value: str, algorithm: str, name: str) -> None:
    lengths = {'md5': 32, 'sha1': 40, 'sha256': 64}
    expected_length = lengths.get(algorithm)
    pattern = (
        rf'[0-9a-f]{{{expected_length}}}'
        if expected_length is not None
        else r'[0-9a-f]+'
    )
    if fullmatch(pattern, value) is None:
        expected = (
            f'{expected_length} lowercase hexadecimal characters'
            if expected_length is not None
            else 'a non-empty lowercase hexadecimal string'
        )
        raise ValueError(f'{name} must be {expected}')


def require_utc(value: datetime | None, name: str) -> None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise ValueError(f'{name} must be timezone-aware')


def require_absolute(path: Path, name: str) -> None:
    if not path.is_absolute():
        raise ValueError(f'{name} must be an absolute path')
