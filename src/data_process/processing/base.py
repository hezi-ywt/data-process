'''Contracts the pipeline and callers depend on for image processing.

Every image operation takes a local file path. Where the bytes came from is
provenance and is attached by the caller, not by these contracts.

``ImageCodec`` is not here on purpose: it is typed with Pillow objects and
lives in ``imaging.py`` next to its default implementation, so this module
stays free of third-party imports.
'''

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from ..models import ImageQualityAssessment, ProcessedImage


class StandardImageProcessor(ABC):
    '''Turn one local source image into the standard WebP.

    One instance is bound to one processing profile; the profile is
    configuration, chosen where the processor is built. The returned
    ``ProcessedImage`` records which profile produced it. Its local file is
    transient and ownership passes to the caller, which removes it after the
    object store and catalog have consumed it.
    '''

    @abstractmethod
    def process(self, source_path: Path) -> ProcessedImage:
        ...


class ImageQualityEvaluator(ABC):
    '''Assess technical quality without changing image identity or bytes.'''

    @abstractmethod
    def evaluate(self, image_path: Path) -> ImageQualityAssessment:
        ...
