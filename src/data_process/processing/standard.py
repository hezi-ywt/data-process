'''Standard WebP image processing implementation.'''

from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image

from ..errors import ImageEncodeError, SourceFileReadError
from ..models import STANDARD_MIME_TYPE, ImageInfo, LocalFile, ProcessedImage
from .base import StandardImageProcessor
from .imaging import ImageCodec, PillowImageCodec
from .profiles import ProcessingProfile
from .audit import ProcessingAudit, collect_issues, observe
from .normalization import cap_long_edge, normalize_image


def _target_dimensions(
    width: int,
    height: int,
    max_short_edge: int,
) -> tuple[int, int]:
    '''Return dimensions whose short edge is at most the configured limit.'''
    short_edge = min(width, height)
    if short_edge <= max_short_edge:
        return width, height

    if width <= height:
        return max_short_edge, max(1, round(height * max_short_edge / width))
    return max(1, round(width * max_short_edge / height)), max_short_edge


class WebpStandardImageProcessor(StandardImageProcessor):
    def __init__(
        self,
        profile: ProcessingProfile,
        working_directory: Path,
        codec: ImageCodec | None = None,
        *,
        audit_directory: Path | None = None,
    ) -> None:
        self.profile = profile
        self.working_directory = Path(working_directory)
        self.codec = codec if codec is not None else PillowImageCodec()
        self.audit = ProcessingAudit(
            audit_directory if audit_directory is not None else
            Path(os.environ.get('DATA_PROCESS_AUDIT_DIR') or 'logs/processing').resolve(),
        )

    def process(self, source_path: Path) -> ProcessedImage:
        source_path = Path(source_path)
        with collect_issues() as issues:
            try:
                result = self._process(source_path)
            except Exception as error:
                try:
                    self.audit.record(source_path, self.profile, issues, error=error)
                except OSError as audit_error:
                    # Both failures remain visible in the exception chain.
                    raise audit_error from error
                raise
            try:
                audit_id = self.audit.record(source_path, self.profile, issues, result=result)
            except Exception:
                result.file.path.unlink(missing_ok=True)
                raise
            return replace(result, issues=tuple(issues), audit_id=audit_id)

    def _process(self, source_path: Path) -> ProcessedImage:
        profile = self.profile
        source_path = Path(source_path)
        if not source_path.is_file():
            raise SourceFileReadError(f'source image does not exist: {source_path}')

        try:
            self.working_directory.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                prefix='processed-',
                suffix='.webp',
                dir=self.working_directory,
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
        except OSError as error:
            raise ImageEncodeError('cannot create processed-image workspace') from error

        try:
            image, source = self._encode(source_path, temporary_path, profile)
            file = LocalFile.from_path(temporary_path)
        except OSError as error:
            temporary_path.unlink(missing_ok=True)
            raise ImageEncodeError('cannot finalize processed WebP') from error
        except BaseException:
            temporary_path.unlink(missing_ok=True)
            raise

        return ProcessedImage(
            file=file,
            image=image,
            source=source,
            processing_profile_id=profile.profile_id,
        )

    def _encode(
        self,
        source_path: Path,
        temporary_path: Path,
        profile: ProcessingProfile,
    ) -> tuple[ImageInfo, ImageInfo]:
        '''Write the standard WebP; return (processed, source) image properties.'''
        with self.codec.open(source_path) as decoded:
            source = ImageInfo(
                width=decoded.width,
                height=decoded.height,
                mime_type=decoded.mime_type,
                has_alpha=decoded.has_alpha,
            )
            keep_alpha = profile.preserve_alpha and decoded.has_alpha
            normalized_image = normalize_image(decoded.image, keep_alpha)
            if decoded.has_alpha and not keep_alpha:
                observe('alpha_discarded', 'convert_to_rgb', review=True)

        try:
            target_size = _target_dimensions(
                normalized_image.width,
                normalized_image.height,
                profile.max_short_edge,
            )
            if target_size != normalized_image.size:
                observe('short_edge_limited', 'resize_lanczos',
                        original_size=list(normalized_image.size), output_size=list(target_size))
            target_size = cap_long_edge(target_size)
            if target_size == normalized_image.size:
                output_image = normalized_image
            else:
                output_image = normalized_image.resize(
                    target_size,
                    Image.Resampling.LANCZOS,
                )

            try:
                self.codec.save_webp(
                    output_image,
                    temporary_path,
                    quality=profile.quality,
                    method=profile.method,
                    exact=keep_alpha,
                )
                return (
                    ImageInfo(
                        width=output_image.width,
                        height=output_image.height,
                        mime_type=STANDARD_MIME_TYPE,
                        has_alpha=keep_alpha,
                    ),
                    source,
                )
            finally:
                if output_image is not normalized_image:
                    output_image.close()
        finally:
            normalized_image.close()
