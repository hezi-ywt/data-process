'''The single standard image-processing specification.'''

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True, slots=True)
class ProcessingProfile:
    profile_id: str = 'standard-webp-4k'
    max_short_edge: int = 4096
    output_format: str = 'webp'
    quality: int = 90
    method: int = 6
    preserve_alpha: bool = True
    strip_metadata: bool = True

    def __post_init__(self) -> None:
        if (self.profile_id, self.max_short_edge, self.output_format, self.quality,
                self.method, self.preserve_alpha, self.strip_metadata) != (
                'standard-webp-4k', 4096, 'webp', 90, 6, True, True):
            raise ValueError('only the fixed standard-webp-4k specification is supported; use ProcessingProfile()')


class ProcessingProfileRegistry:
    def __init__(self, profiles: Mapping[str, ProcessingProfile]) -> None:
        self.profiles = dict(profiles)
        for profile_id, profile in self.profiles.items():
            if profile_id != profile.profile_id:
                raise ValueError(
                    'profile mapping key must match profile.profile_id'
                )

    def get(self, profile_id: str) -> ProcessingProfile:
        try:
            return self.profiles[profile_id]
        except KeyError as error:
            raise KeyError(f'unknown processing profile: {profile_id}') from error
