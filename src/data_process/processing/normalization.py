'''Unified high-bit-depth, color and dimension normalization.'''
from __future__ import annotations

import io

from PIL import Image, ImageCms

from ..errors import ImagePolicyError
from .audit import observe

WEBP_MAX_SIDE = 16383


def is_high_depth(image: Image.Image) -> bool:
    return image.mode.startswith('I;16') or image.mode in ('I', 'F')


def _to_8bit(image: Image.Image) -> Image.Image:
    if not is_high_depth(image):
        return image
    import numpy as np

    mode = image.mode
    if mode.startswith('I;16'):
        values = np.asarray(image.convert('I'), dtype=np.uint32)
        maximum = int(values.max())
        mapping = 'shift_right_8' if maximum > 255 else 'preserve_0_255'
        if maximum > 255:
            values = values >> 8
    elif mode == 'I':
        values = np.asarray(image, dtype=np.int64)
        maximum = int(values.max())
        mapping = 'scale_by_image_maximum' if maximum > 255 else 'clip_0_255'
        if maximum > 255:
            values = values * 255 // maximum
        values = np.clip(values, 0, 255)
    else:
        values = np.asarray(image, dtype=np.float64)
        if not np.isfinite(values).all():
            observe('nonfinite_pixels', 'reject_image', review=True, mode=mode)
            raise ImagePolicyError('floating-point image contains NaN or infinite pixels')
        maximum = float(values.max())
        mapping = 'scale_by_image_maximum' if maximum > 1 else 'scale_unit_interval'
        values = np.clip(values * (255.0 / maximum if maximum > 1 else 255.0), 0, 255)
    observe('high_bit_depth_converted', 'convert_to_8bit', review=True,
            mode=mode, maximum=maximum, mapping=mapping)
    return Image.fromarray(values.astype(np.uint8))


def normalize_image(image: Image.Image, keep_alpha: bool) -> Image.Image:
    icc = image.info.get('icc_profile')
    normalized = _to_8bit(image)
    try:
        # Alpha is independent of ICC color conversion.
        alpha = normalized.convert('RGBA').getchannel('A') if keep_alpha else None
        try:
            if icc:
                try:
                    source_profile = ImageCms.ImageCmsProfile(io.BytesIO(icc))
                    with normalized.convert('CMYK' if normalized.mode == 'CMYK' else 'RGB') as base:
                        rgb = ImageCms.profileToProfile(
                            base, source_profile, ImageCms.createProfile('sRGB'), outputMode='RGB',
                        )
                    observe('icc_converted', 'convert_to_srgb', source_mode=normalized.mode)
                except (OSError, ValueError, TypeError, ImageCms.PyCMSError) as error:
                    observe('icc_conversion_failed', 'fallback_rgb_without_color_management', review=True,
                            error_type=type(error).__name__, error=str(error)[:1000],
                            suggested_action='inspect_colors_or_reprocess_with_valid_icc')
                    rgb = normalized.convert('RGB')
            else:
                rgb = normalized.convert('RGB')
                if normalized.mode == 'CMYK':
                    observe('cmyk_without_icc', 'fallback_rgb_without_color_management', review=True,
                            suggested_action='verify_colors_or_supply_source_icc')
            if alpha is None:
                return rgb
            try:
                output = rgb.convert('RGBA')
                output.putalpha(alpha)
                return output
            finally:
                rgb.close()
        finally:
            if alpha is not None:
                alpha.close()
    finally:
        if normalized is not image:
            normalized.close()


def cap_long_edge(size: tuple[int, int]) -> tuple[int, int]:
    if max(size) <= WEBP_MAX_SIDE:
        return size
    scale = WEBP_MAX_SIDE / max(size)
    target = tuple(max(1, min(WEBP_MAX_SIDE, round(side * scale))) for side in size)
    observe('webp_long_edge_limited', 'resize_to_webp_limit', review=True,
            original_size=list(size), output_size=list(target), limit=WEBP_MAX_SIDE)
    return target
