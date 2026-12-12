'''Content identity helpers shared by every package.

Hashes are lowercase hexadecimal strings at the Python seam.
'''

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from struct import pack
from typing import BinaryIO


COPY_BUFFER_SIZE = 1024 * 1024


def copy_and_sha256(source: BinaryIO, destination: BinaryIO) -> tuple[str, int]:
    '''Copy a byte stream while calculating its SHA256 in the same pass.

    This is the primitive used when a mounted NAS object is staged locally:
    the remote source is read exactly once, regardless of whether the local
    copy is later decoded, inspected, or uploaded.
    '''
    digest = sha256()
    size_bytes = 0
    for chunk in iter(lambda: source.read(COPY_BUFFER_SIZE), b''):
        destination.write(chunk)
        digest.update(chunk)
        size_bytes += len(chunk)
    return digest.hexdigest(), size_bytes


def sha256_file(path: Path) -> str:
    '''Return the SHA256 of a file's exact bytes, streaming 1 MiB at a time.'''
    digest = sha256()
    with Path(path).open('rb') as source:
        for chunk in iter(lambda: source.read(COPY_BUFFER_SIZE), b''):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_pixel_sha256(width: int, height: int, rgba_bytes: bytes) -> str:
    '''Hash a canonical width, height, and RGBA8 pixel representation.

    Two files that encode the same pixels differently share this hash. The
    dimensions are part of the hashed content so equal byte strings of
    different shapes never collide.
    '''
    if width <= 0 or height <= 0:
        raise ValueError('pixel dimensions must be positive')
    if len(rgba_bytes) != width * height * 4:
        raise ValueError('rgba_bytes length does not match dimensions')
    digest = sha256(b'anime-data-process:canonical-rgba-v1\0')
    digest.update(pack('>II', width, height))
    digest.update(rgba_bytes)
    return digest.hexdigest()
