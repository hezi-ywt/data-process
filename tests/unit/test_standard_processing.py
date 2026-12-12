from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from PIL import Image

from data_process.errors import SourceFileReadError
from data_process.hashing import sha256_file
from data_process.processing.profiles import ProcessingProfile
from data_process.processing.standard import (
    WebpStandardImageProcessor,
    _target_dimensions,
)


class StandardProcessingTests(TestCase):
    def setUp(self) -> None:
        self.temporary_directory = TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)

    def _processor(self, profile: ProcessingProfile) -> WebpStandardImageProcessor:
        return WebpStandardImageProcessor(profile, self.root / 'processed', audit_directory=self.root / 'audit')

    def test_default_profile_uses_webp_quality_90(self) -> None:
        profile = ProcessingProfile()
        self.assertEqual(profile.max_short_edge, 4096)
        self.assertEqual(profile.output_format, 'webp')
        self.assertEqual(profile.quality, 90)

    def test_4k_limit_keeps_aspect_ratio(self) -> None:
        self.assertEqual(_target_dimensions(5000, 7000, 4096), (4096, 5734))

    def test_small_image_is_not_upscaled(self) -> None:
        source_path = self.root / 'small.png'
        Image.new('RGB', (80, 60), 'navy').save(source_path)

        processed = self._processor(ProcessingProfile()).process(source_path)

        self.assertEqual((processed.image.width, processed.image.height), (80, 60))
        self.assertEqual((processed.source.width, processed.source.height), (80, 60))
        self.assertEqual(processed.source.mime_type, 'image/png')
        self.assertEqual(processed.image.mime_type, 'image/webp')
        self.assertEqual(processed.sha256, sha256_file(processed.file.path))
        self.assertEqual(processed.file.size_bytes, processed.file.path.stat().st_size)
        self.assertTrue(processed.file.path.is_relative_to(self.root / 'processed'))
        with Image.open(processed.file.path) as image:
            self.assertEqual(image.format, 'WEBP')

    def test_image_is_resized_when_short_edge_exceeds_limit(self) -> None:
        source_path = self.root / 'large.png'
        Image.new('RGB', (4100, 4200), 'purple').save(source_path)
        profile = ProcessingProfile()

        processed = self._processor(profile).process(source_path)

        self.assertEqual((processed.image.width, processed.image.height), (4096, 4196))
        self.assertEqual((processed.source.width, processed.source.height), (4100, 4200))

    def test_transparent_image_preserves_alpha(self) -> None:
        source_path = self.root / 'transparent.png'
        Image.new('RGBA', (64, 64), (255, 0, 0, 80)).save(source_path)
        profile = ProcessingProfile()

        processed = self._processor(profile).process(source_path)

        self.assertTrue(processed.image.has_alpha)
        self.assertTrue(processed.source.has_alpha)
        with Image.open(processed.file.path) as image:
            self.assertIn('A', image.getbands())

    def test_missing_source_is_a_read_error_and_leaves_no_temporary_file(self) -> None:
        processor = self._processor(ProcessingProfile())

        with self.assertRaises(SourceFileReadError):
            processor.process(self.root / 'missing.png')

        self.assertEqual(list((self.root / 'processed').glob('*.webp')), [])
        self.assertEqual(len(list((self.root / 'audit').glob('*.jsonl'))), 1)
