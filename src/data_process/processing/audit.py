'''Append-only processing audit, with source identity preserved across staging.

One file per writer avoids interleaved writes between worker processes. Keep
the audit directory outside temporary staging if the caller removes staging.
'''
from __future__ import annotations

import argparse
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict
from datetime import UTC, datetime
import json
import os
from pathlib import Path
from threading import Lock
from uuid import uuid4

from ..errors import ImageDecodeError, ImageEncodeError, SourceFileReadError
from ..models.image import ProcessingIssue

_source: ContextVar[dict | None] = ContextVar('processing_source', default=None)
_issues: ContextVar[list | None] = ContextVar('processing_issues', default=None)


@contextmanager
def processing_source(**identity):
    '''Attach stable source IDs/storage keys, never credentials or full metadata.'''
    token = _source.set({**(_source.get() or {}), **identity})
    try:
        yield
    finally:
        _source.reset(token)


@contextmanager
def collect_issues():
    issues = []
    token = _issues.set(issues)
    try:
        yield issues
    finally:
        _issues.reset(token)


def observe(code: str, action: str, *, review: bool = False, **details) -> None:
    issues = _issues.get()
    if issues is not None:
        issues.append(ProcessingIssue(code, action, review, details))


def describe_error(error: Exception) -> dict:
    chain = []
    seen = set()
    current = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append({'type': type(current).__name__, 'message': str(current)[:2000]})
        current = current.__cause__ or current.__context__
    text = ' '.join(item['type'] + ' ' + item['message'] for item in chain).lower()
    if 'load_truncated_images=false' in text:
        code, action = 'unsafe_decoder_configuration', 'restore_strict_decoder_configuration'
    elif 'nan or infinite pixels' in text:
        code, action = 'nonfinite_pixels', 'inspect_or_rebuild_original'
    elif 'truncated' in text or 'broken data stream' in text:
        code, action = 'decode_truncated', 're_download_or_restore_original'
    elif 'decompressionbomb' in text:
        code, action = 'image_pixel_limit', 'review_dimensions_before_reprocessing'
    elif isinstance(error, SourceFileReadError):
        code, action = 'source_read_failed', 'check_source_location_and_permissions'
    elif isinstance(error, ImageDecodeError):
        code, action = 'image_decode_failed', 'inspect_or_re_download_original'
    elif isinstance(error, ImageEncodeError):
        code, action = 'image_encode_failed', 'inspect_error_and_retry_with_explicit_profile'
    else:
        code, action = 'processing_failed', 'inspect_error_before_retry'
    return {'code': code, 'suggested_action': action, 'chain': chain}


class ProcessingAudit:
    def __init__(self, directory: Path):
        self.run_id = uuid4().hex
        self.directory = Path(directory)
        self._lock = Lock()

    @property
    def path(self) -> Path:
        # Forked workers must not inherit the same append destination.
        return self.directory / f'processing-{self.run_id}-{os.getpid()}.jsonl'

    def record(self, source_path: Path, profile, issues, *, result=None, error=None) -> str:
        from PIL import __version__, features

        attempt_id = uuid4().hex
        source = {'local_path': str(source_path.resolve()), **(_source.get() or {})}
        try:
            stat = source_path.stat()
            source.update(size_bytes=stat.st_size, mtime_ns=stat.st_mtime_ns)
        except OSError:
            pass
        needs_review = error is not None or any(issue.requires_review for issue in issues)
        record = {
            'schema_version': 1, 'timestamp': datetime.now(UTC).isoformat(),
            'run_id': self.run_id, 'attempt_id': attempt_id,
            'process_id': os.getpid(),
            'source': source, 'profile': asdict(profile),
            'encoder': {'pillow': __version__, 'libwebp': features.version('webp')},
            'status': 'failed' if error else ('review' if needs_review else 'succeeded'),
            'requires_review': needs_review,
            'issues': [asdict(issue) for issue in issues],
            'error': describe_error(error) if error else None,
            'output': None if result is None else {
                'sha256': result.sha256, 'size_bytes': result.file.size_bytes,
                'width': result.image.width, 'height': result.image.height,
                'has_alpha': result.image.has_alpha,
            },
        }
        # Audit I/O failure propagates: do not return an unaudited success.
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + '\n')
        return attempt_id


def main():
    parser = argparse.ArgumentParser(description='Export processing attempts for manual review; never reruns them.')
    parser.add_argument('directory', type=Path)
    parser.add_argument('--all', action='store_true', help='Include successful attempts without review flags')
    args = parser.parse_args()
    paths = sorted(args.directory.glob('processing-*.jsonl'))
    if not paths:
        parser.error('no processing audit logs found')
    for path in paths:
        with path.open(encoding='utf-8') as stream:
            for number, line in enumerate(stream, 1):
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as error:
                    raise ValueError(f'{path}:{number}: invalid audit record') from error
                if args.all or record['requires_review']:
                    print(json.dumps(record, ensure_ascii=False))


if __name__ == '__main__':
    main()
