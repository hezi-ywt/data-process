'''Image decode and encode policy shared by every Pillow-based step.

Everything that opens or writes image bytes goes through ``ImageCodec`` so
the rules live in one place: decode the first frame only, load it fully,
apply EXIF orientation, and translate Pillow and OS failures into the
pipeline's error types. Processors and evaluators then only contain the
transformation or measurement they are responsible for.
'''

from __future__ import annotations

from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import ContextManager, Iterator

from PIL import Image, ImageFile, ImageOps, UnidentifiedImageError

from ..errors import ImageDecodeError, ImageEncodeError, ImagePolicyError, SourceFileReadError
from .audit import observe


def image_has_alpha(image: Image.Image) -> bool:
    '''True when the image carries an alpha band or palette transparency.'''
    return 'A' in image.getbands() or 'transparency' in image.info


@dataclass(frozen=True, slots=True)
class DecodedImage:
    '''The first frame of one image file, fully loaded and EXIF-oriented.

    ``image`` is only valid inside the ``ImageCodec.open`` block that
    produced it. Derive independent images with ``convert`` or ``copy``
    before the block ends if they must outlive it.
    '''

    image: Image.Image
    source_format: str | None

    @property
    def width(self) -> int:
        return self.image.width

    @property
    def height(self) -> int:
        return self.image.height

    @property
    def mime_type(self) -> str | None:
        '''MIME type of the source container, e.g. ``image/png``.'''
        if self.source_format is None:
            return None
        return Image.MIME.get(self.source_format)

    @property
    def has_alpha(self) -> bool:
        return image_has_alpha(self.image)


class ImageCodec(ABC):
    '''Read and write image files on behalf of processors and evaluators.'''

    @abstractmethod
    def open(self, path: Path) -> ContextManager[DecodedImage]:
        '''Decode ``path``; the image is released when the block exits.

        Raises ``SourceFileReadError`` when the file cannot be read and
        ``ImageDecodeError`` when its bytes are not a decodable image.
        '''
        ...

    @abstractmethod
    def save_webp(
        self,
        image: Image.Image,
        path: Path,
        *,
        quality: int,
        method: int,
        exact: bool = False,
    ) -> None:
        '''Write one lossy WebP without metadata; raises ``ImageEncodeError``.'''
        ...


class PillowImageCodec(ImageCodec):
    '''Default ``ImageCodec`` built on Pillow.'''

    @contextmanager
    def open(self, path: Path) -> Iterator[DecodedImage]:
        if ImageFile.LOAD_TRUNCATED_IMAGES:
            raise ImagePolicyError('strict decoding requires LOAD_TRUNCATED_IMAGES=False')
        try:
            with Image.open(path) as source:
                source_format = source.format
                source.seek(0)
                observe('source_decoded', 'decode_first_frame', format=source_format,
                        mode=source.mode, width=source.width, height=source.height,
                        has_icc=bool(source.info.get('icc_profile')))
                frames = getattr(source, 'n_frames', 1)
                if frames > 1:
                    observe('animation_first_frame', 'discard_remaining_frames', review=True, frames=frames)
                limit = Image.MAX_IMAGE_PIXELS
                if limit is None:
                    observe('pixel_limit_disabled', 'retain_external_configuration', review=True)
                elif source.width * source.height > limit:
                    observe('image_pixel_warning', 'decode_with_pillow_warning', review=True,
                            pixels=source.width * source.height, warning_limit=limit)
                orientation = source.getexif().get(0x0112, 1)
                if orientation not in range(1, 9):
                    observe('invalid_exif_orientation', 'leave_orientation_unchanged', review=True,
                            orientation=str(orientation))
                elif orientation != 1:
                    observe('exif_orientation', 'apply_orientation', orientation=orientation)
                source.load()
                oriented = ImageOps.exif_transpose(source)
                if oriented is None or oriented is source:
                    oriented = source.copy()
        except (FileNotFoundError, PermissionError, IsADirectoryError) as error:
            raise SourceFileReadError(
                f'cannot read source image: {path}'
            ) from error
        except (
            UnidentifiedImageError,
            Image.DecompressionBombError,
            OSError,
        ) as error:
            raise ImageDecodeError(
                f'cannot decode source image: {path}'
            ) from error

        try:
            yield DecodedImage(image=oriented, source_format=source_format)
        finally:
            oriented.close()

    def save_webp(
        self,
        image: Image.Image,
        path: Path,
        *,
        quality: int,
        method: int,
        exact: bool = False,
    ) -> None:
        try:
            image.save(
                path,
                format='WEBP',
                quality=quality,
                method=method,
                lossless=False,
                exact=exact,
            )
        except (OSError, ValueError) as error:
            raise ImageEncodeError(f'cannot encode WebP: {path}') from error
