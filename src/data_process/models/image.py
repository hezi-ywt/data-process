'''Image properties, standard processing results, and quality assessments.'''

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from ._validation import require_text
from .storage import LocalFile

STANDARD_MIME_TYPE = 'image/webp'


class QualityDecision(StrEnum):
    ACCEPT = 'accept'
    REVIEW = 'review'
    REJECT = 'reject'


class QualityIssueSeverity(StrEnum):
    REVIEW = 'review'
    REJECT = 'reject'


@dataclass(frozen=True, slots=True)
class ImageInfo:
    '''Properties of one decoded image, after EXIF orientation is applied.'''

    width: int
    height: int
    mime_type: str | None = None
    has_alpha: bool = False

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError('image dimensions must be positive')
        if self.mime_type is not None:
            require_text(self.mime_type, 'mime_type')

    @property
    def short_edge(self) -> int:
        return min(self.width, self.height)


@dataclass(frozen=True, slots=True)
class ProcessingIssue:
    '''An observed condition and the action taken during one processing attempt.'''

    code: str
    action: str
    requires_review: bool = False
    details: dict = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ProcessedImage:
    '''One standard WebP produced from one source image by one profile.

    ``file.sha256`` is the authoritative exact-deduplication identity of the
    result. Provenance is not part of this object; the caller that knows
    where the source came from attaches it.
    '''

    file: LocalFile
    image: ImageInfo
    source: ImageInfo
    processing_profile_id: str
    issues: tuple[ProcessingIssue, ...] = ()
    audit_id: str | None = None

    def __post_init__(self) -> None:
        require_text(self.processing_profile_id, 'processing_profile_id')
        if self.image.mime_type != STANDARD_MIME_TYPE:
            raise ValueError(f'standard output must be {STANDARD_MIME_TYPE}')

    @property
    def sha256(self) -> str:
        return self.file.sha256

    @property
    def requires_review(self) -> bool:
        return any(issue.requires_review for issue in self.issues)


@dataclass(frozen=True, slots=True)
class ImageQualityMetrics:
    width: int
    height: int
    short_edge: int
    pixel_count: int
    aspect_ratio: float
    grayscale_entropy: float
    luminance_mean: float
    luminance_stddev: float
    dark_fraction: float
    light_fraction: float
    transparent_fraction: float
    edge_variance: float


@dataclass(frozen=True, slots=True)
class ImageQualityIssue:
    code: str
    severity: QualityIssueSeverity
    message: str
    value: float | int | str | None = None
    threshold: float | int | None = None

    def __post_init__(self) -> None:
        require_text(self.code, 'code')
        require_text(self.message, 'message')


@dataclass(frozen=True, slots=True)
class ImageQualityAssessment:
    policy_id: str
    decision: QualityDecision
    metrics: ImageQualityMetrics | None
    issues: tuple[ImageQualityIssue, ...] = ()

    def __post_init__(self) -> None:
        require_text(self.policy_id, 'policy_id')
