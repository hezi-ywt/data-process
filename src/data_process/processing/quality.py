'''Deterministic technical image-quality assessment.'''

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageFilter, ImageStat

from ..errors import ImageDecodeError, SourceFileReadError
from .base import ImageQualityEvaluator
from ..models import (
    ImageQualityAssessment,
    ImageQualityIssue,
    ImageQualityMetrics,
    QualityDecision,
    QualityIssueSeverity,
)
from .imaging import ImageCodec, PillowImageCodec, image_has_alpha


@dataclass(frozen=True, slots=True)
class ImageQualityPolicy:
    '''Versioned thresholds for technical quality filtering.'''

    policy_id: str
    analysis_max_edge: int = 512
    min_short_edge: int = 256
    max_dark_fraction: float = 0.995
    max_light_fraction: float = 0.995
    max_transparent_fraction: float = 0.995
    reject_entropy_below: float = 0.5
    reject_luminance_stddev_below: float = 1.0
    review_entropy_below: float = 2.0
    review_edge_variance_below: float = 200.0
    review_dark_fraction_above: float = 0.9
    review_light_fraction_above: float = 0.9
    max_aspect_ratio: float = 4.0

    def __post_init__(self) -> None:
        if not self.policy_id or not self.policy_id.strip():
            raise ValueError('policy_id must not be blank')
        if self.analysis_max_edge <= 2:
            raise ValueError('analysis_max_edge must be greater than 2')
        if self.min_short_edge <= 0:
            raise ValueError('min_short_edge must be positive')
        if not 0.0 <= self.max_dark_fraction <= 1.0:
            raise ValueError('max_dark_fraction must be between 0 and 1')
        if not 0.0 <= self.max_light_fraction <= 1.0:
            raise ValueError('max_light_fraction must be between 0 and 1')
        if not 0.0 <= self.max_transparent_fraction <= 1.0:
            raise ValueError(
                'max_transparent_fraction must be between 0 and 1'
            )
        if self.reject_entropy_below < 0.0:
            raise ValueError('reject_entropy_below must not be negative')
        if self.reject_luminance_stddev_below < 0.0:
            raise ValueError(
                'reject_luminance_stddev_below must not be negative'
            )
        if self.review_entropy_below < self.reject_entropy_below:
            raise ValueError(
                'review entropy threshold cannot be below reject threshold'
            )
        if self.review_edge_variance_below < 0.0:
            raise ValueError(
                'review_edge_variance_below must not be negative'
            )
        for name, value in (
            ('review_dark_fraction_above', self.review_dark_fraction_above),
            ('review_light_fraction_above', self.review_light_fraction_above),
        ):
            if not 0.0 <= value <= 1.0:
                raise ValueError(f'{name} must be between 0 and 1')
        if self.max_aspect_ratio < 1.0:
            raise ValueError('max_aspect_ratio must be at least 1')


class PillowImageQualityEvaluator(ImageQualityEvaluator):
    '''Measure one image and return an explainable quality decision.'''

    def __init__(
        self,
        policy: ImageQualityPolicy,
        codec: ImageCodec | None = None,
    ) -> None:
        self.policy = policy
        self.codec = codec if codec is not None else PillowImageCodec()

    def evaluate(self, image_path: Path) -> ImageQualityAssessment:
        try:
            with self.codec.open(image_path) as decoded:
                metrics = self._measure(decoded.image)
        except (SourceFileReadError, ImageDecodeError) as error:
            cause = error.__cause__ if error.__cause__ is not None else error
            return ImageQualityAssessment(
                policy_id=self.policy.policy_id,
                decision=QualityDecision.REJECT,
                metrics=None,
                issues=(
                    ImageQualityIssue(
                        code='decode_error',
                        severity=QualityIssueSeverity.REJECT,
                        message='image cannot be decoded for quality analysis',
                        value=type(cause).__name__,
                    ),
                ),
            )
        issues: list[ImageQualityIssue] = []
        if metrics.short_edge < self.policy.min_short_edge:
            issues.append(
                ImageQualityIssue(
                    code='too_small',
                    severity=QualityIssueSeverity.REJECT,
                    message='short edge is below the technical minimum',
                    value=metrics.short_edge,
                    threshold=self.policy.min_short_edge,
                )
            )
        if metrics.dark_fraction >= self.policy.max_dark_fraction:
            issues.append(
                ImageQualityIssue(
                    code='nearly_black',
                    severity=QualityIssueSeverity.REJECT,
                    message='almost all pixels are near black',
                    value=metrics.dark_fraction,
                    threshold=self.policy.max_dark_fraction,
                )
            )
        if metrics.light_fraction >= self.policy.max_light_fraction:
            issues.append(
                ImageQualityIssue(
                    code='nearly_white',
                    severity=QualityIssueSeverity.REJECT,
                    message='almost all pixels are near white',
                    value=metrics.light_fraction,
                    threshold=self.policy.max_light_fraction,
                )
            )
        if (
            metrics.transparent_fraction
            >= self.policy.max_transparent_fraction
        ):
            issues.append(
                ImageQualityIssue(
                    code='mostly_transparent',
                    severity=QualityIssueSeverity.REJECT,
                    message='almost all pixels are transparent',
                    value=metrics.transparent_fraction,
                    threshold=self.policy.max_transparent_fraction,
                )
            )
        if (
            metrics.grayscale_entropy < self.policy.reject_entropy_below
            and metrics.luminance_stddev
            < self.policy.reject_luminance_stddev_below
        ):
            issues.append(
                ImageQualityIssue(
                    code='low_information',
                    severity=QualityIssueSeverity.REJECT,
                    message='image has almost no tonal information',
                    value=metrics.grayscale_entropy,
                    threshold=self.policy.reject_entropy_below,
                )
            )
        if metrics.grayscale_entropy < self.policy.review_entropy_below:
            issues.append(
                ImageQualityIssue(
                    code='low_entropy',
                    severity=QualityIssueSeverity.REVIEW,
                    message='image has unusually low tonal diversity',
                    value=metrics.grayscale_entropy,
                    threshold=self.policy.review_entropy_below,
                )
            )
        if metrics.dark_fraction > self.policy.review_dark_fraction_above:
            issues.append(
                ImageQualityIssue(
                    code='high_dark_fraction',
                    severity=QualityIssueSeverity.REVIEW,
                    message='most pixels are near black',
                    value=metrics.dark_fraction,
                    threshold=self.policy.review_dark_fraction_above,
                )
            )
        if metrics.light_fraction > self.policy.review_light_fraction_above:
            issues.append(
                ImageQualityIssue(
                    code='high_light_fraction',
                    severity=QualityIssueSeverity.REVIEW,
                    message='most pixels are near white',
                    value=metrics.light_fraction,
                    threshold=self.policy.review_light_fraction_above,
                )
            )
        if metrics.edge_variance < self.policy.review_edge_variance_below:
            issues.append(
                ImageQualityIssue(
                    code='low_edge_detail',
                    severity=QualityIssueSeverity.REVIEW,
                    message='image has unusually little edge detail',
                    value=metrics.edge_variance,
                    threshold=self.policy.review_edge_variance_below,
                )
            )
        if metrics.aspect_ratio > self.policy.max_aspect_ratio:
            issues.append(
                ImageQualityIssue(
                    code='extreme_aspect_ratio',
                    severity=QualityIssueSeverity.REVIEW,
                    message='aspect ratio exceeds the review threshold',
                    value=metrics.aspect_ratio,
                    threshold=self.policy.max_aspect_ratio,
                )
            )
        if any(
            issue.severity == QualityIssueSeverity.REJECT
            for issue in issues
        ):
            decision = QualityDecision.REJECT
        elif issues:
            decision = QualityDecision.REVIEW
        else:
            decision = QualityDecision.ACCEPT
        return ImageQualityAssessment(
            policy_id=self.policy.policy_id,
            decision=decision,
            metrics=metrics,
            issues=tuple(issues),
        )

    def _measure(self, image: Image.Image) -> ImageQualityMetrics:
        width, height = image.size
        sample = image.copy()
        try:
            sample.thumbnail(
                (self.policy.analysis_max_edge, self.policy.analysis_max_edge),
                Image.Resampling.LANCZOS,
            )
            grayscale = sample.convert('L')
            try:
                statistics = ImageStat.Stat(grayscale)
                histogram = grayscale.histogram()
                sample_pixels = grayscale.width * grayscale.height
                dark_fraction = sum(histogram[:9]) / sample_pixels
                light_fraction = sum(histogram[247:]) / sample_pixels
                edges = grayscale.filter(ImageFilter.FIND_EDGES)
                try:
                    if edges.width > 2 and edges.height > 2:
                        edge_sample = edges.crop(
                            (1, 1, edges.width - 1, edges.height - 1)
                        )
                    else:
                        edge_sample = edges
                    try:
                        edge_variance = ImageStat.Stat(edge_sample).var[0]
                    finally:
                        if edge_sample is not edges:
                            edge_sample.close()
                finally:
                    edges.close()
                entropy = grayscale.entropy()
            finally:
                grayscale.close()

            transparent_fraction = 0.0
            if image_has_alpha(sample):
                rgba = sample.convert('RGBA')
                try:
                    alpha = rgba.getchannel('A')
                    try:
                        alpha_histogram = alpha.histogram()
                        transparent_fraction = sum(alpha_histogram[:9]) / (
                            alpha.width * alpha.height
                        )
                    finally:
                        alpha.close()
                finally:
                    rgba.close()
        finally:
            sample.close()

        return ImageQualityMetrics(
            width=width,
            height=height,
            short_edge=min(width, height),
            pixel_count=width * height,
            aspect_ratio=max(width, height) / min(width, height),
            grayscale_entropy=entropy,
            luminance_mean=statistics.mean[0],
            luminance_stddev=statistics.stddev[0],
            dark_fraction=dark_fraction,
            light_fraction=light_fraction,
            transparent_fraction=transparent_fraction,
            edge_variance=edge_variance,
        )
