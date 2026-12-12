'''Image processing: contracts, profiles, and the Pillow-based adapters.

Only the driver-free modules load eagerly. Everything that imports Pillow
resolves lazily on first access.
'''

from typing import TYPE_CHECKING

from .._lazy import lazy_exports
from .base import ImageQualityEvaluator, StandardImageProcessor
from .profiles import ProcessingProfile, ProcessingProfileRegistry

if TYPE_CHECKING:
    from .imaging import DecodedImage, ImageCodec, PillowImageCodec, image_has_alpha
    from .quality import ImageQualityPolicy, PillowImageQualityEvaluator
    from .standard import WebpStandardImageProcessor

__all__ = [
    'DecodedImage',
    'ImageCodec',
    'ImageQualityEvaluator',
    'ImageQualityPolicy',
    'PillowImageCodec',
    'PillowImageQualityEvaluator',
    'ProcessingProfile',
    'ProcessingProfileRegistry',
    'StandardImageProcessor',
    'WebpStandardImageProcessor',
    'image_has_alpha',
]

__getattr__ = lazy_exports(
    __name__,
    {
        'DecodedImage': '.imaging',
        'ImageCodec': '.imaging',
        'PillowImageCodec': '.imaging',
        'image_has_alpha': '.imaging',
        'ImageQualityPolicy': '.quality',
        'PillowImageQualityEvaluator': '.quality',
        'WebpStandardImageProcessor': '.standard',
    },
)
