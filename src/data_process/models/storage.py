'''Where objects live, and files that are present on this worker.'''

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..hashing import sha256_file
from ._validation import require_absolute, require_sha256, require_text, require_utc


class ObjectKey(str):
    '''Name of one object inside a store: ``'objects/aa/bb/<hash>.webp'``.

    Not a filesystem path. It is the same string in a local directory, a
    NAS share or an S3 bucket: ``/``-separated, relative, never escaping
    the store. Validated once here, so every store can trust it.
    '''

    __slots__ = ()

    def __new__(cls, value: str) -> ObjectKey:
        if not value or value.startswith('/') or '\\' in value:
            raise ValueError(f'object key must be a relative POSIX path: {value!r}')
        if any(segment in ('', '.', '..') for segment in value.split('/')):
            raise ValueError(f'object key must not contain empty, "." or ".." segments: {value!r}')
        return super().__new__(cls, value)


@dataclass(frozen=True, slots=True)
class ObjectRef:
    '''Where one object lives: a storage id plus a key inside that storage.

    ``storage_id`` names a configured store (an R2 bucket, an OSS bucket, a
    local directory, a mounted NAS share); ``key`` names the object inside it.
    '''

    storage_id: str
    key: ObjectKey

    def __post_init__(self) -> None:
        require_text(self.storage_id, 'storage_id')
        object.__setattr__(self, 'key', ObjectKey(self.key))


@dataclass(frozen=True, slots=True)
class StoredObject:
    '''What a store reports about one existing object.'''

    ref: ObjectRef
    size_bytes: int
    content_type: str | None = None
    modified_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.size_bytes < 0:
            raise ValueError('size_bytes must not be negative')
        if self.content_type is not None:
            require_text(self.content_type, 'content_type')
        require_utc(self.modified_at, 'modified_at')


@dataclass(frozen=True, slots=True)
class LocalFile:
    '''A file on this worker's disk together with its exact content identity.

    Processing, quality and tagging operate on local files; where the bytes
    came from is provenance and lives elsewhere. ``path`` is only meaningful
    on the worker that produced it and is never persisted.
    '''

    path: Path
    sha256: str
    size_bytes: int

    def __post_init__(self) -> None:
        require_absolute(self.path, 'path')
        require_sha256(self.sha256, 'sha256')
        if self.size_bytes <= 0:
            raise ValueError('size_bytes must be positive')

    @classmethod
    def from_path(cls, path: Path) -> LocalFile:
        '''Hash and stat an existing file.'''
        resolved = Path(path).resolve()
        return cls(
            path=resolved,
            sha256=sha256_file(resolved),
            size_bytes=resolved.stat().st_size,
        )
